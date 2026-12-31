"""Asyncio and compute pool helpers."""

import asyncio
import contextvars
import inspect
import logging
import os
import sys
from collections.abc import Sized
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, Final

from pulsarity._core import ctx
from pulsarity._core.utils import config

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Iterable
    from concurrent.futures import Future

logger = logging.getLogger(__name__)

_MAX_GIL_COMPUTE_WORKERS: Final[int] = 4
_MAX_HASH_CONCURRENCY: Final[int] = 8


def _validate_max_workers(max_workers: int) -> None:
    """Validate that `max_workers` is `-1` (auto) or a positive integer."""
    if isinstance(max_workers, bool) or not isinstance(max_workers, int):
        msg = "max_workers must be an integer"
        raise TypeError(msg)

    if max_workers == 0 or max_workers < -1:
        msg = "max_workers must be -1 (auto) or >= 1"
        raise ValueError(msg)


def compute_pool_worker_count(
    cpu_count: int | None = None,
    *,
    max_workers: int = -1,
    gil_enabled: bool | None = None,
) -> int:
    """Compute the worker count for the server compute thread pool.

    Reserves at least one CPU core for the main asyncio event loop (critical on
    free-threaded Python builds), caps GIL-enabled builds at 4 workers to avoid
    GIL contention and event-loop jitter, and applies an optional upper cap.

    Args:
        cpu_count: Optional CPU count override; defaults to `os.cpu_count()`.
        max_workers: Upper cap on workers, or `-1` for automatic scaling.
        gil_enabled: Optional GIL state override; defaults to
            `sys._is_gil_enabled()`.

    Returns:
        Positive worker count for `ThreadPoolExecutor`.

    Raises:
        TypeError: If `max_workers` is not an integer (or is a `bool`).
        ValueError: If `max_workers` is `0` or less than `-1`.
    """
    _validate_max_workers(max_workers)

    detected = cpu_count if cpu_count is not None else (os.cpu_count() or 2)
    cores = max(1, detected)
    available = max(1, cores - 1)
    is_gil = sys._is_gil_enabled() if gil_enabled is None else gil_enabled

    if is_gil:
        available = min(available, _MAX_GIL_COMPUTE_WORKERS)

    if max_workers == -1:
        return available

    return min(available, max_workers)


def hash_concurrency_limit(
    cpu_count: int | None = None,
    *,
    max_workers: int = -1,
    gil_enabled: bool | None = None,
) -> int:
    """Compute the max concurrent Argon2 operations allowed in the compute pool.

    Bounds memory usage (~64 MiB per Argon2 hash) and reserves at least one
    compute worker for non-auth work whenever two or more workers are configured.

    Args:
        cpu_count: Optional CPU count override; defaults to `os.cpu_count()`.
        max_workers: Upper cap on compute pool workers, or `-1` for auto.
        gil_enabled: Optional GIL state override; defaults to
            `sys._is_gil_enabled()`.

    Returns:
        Positive semaphore limit for concurrent password hashes.
    """
    workers = compute_pool_worker_count(
        cpu_count,
        max_workers=max_workers,
        gil_enabled=gil_enabled,
    )
    detected = cpu_count if cpu_count is not None else (os.cpu_count() or 2)
    cores = max(1, detected)

    return max(1, min(_MAX_HASH_CONCURRENCY, workers - 1, max(1, cores // 2)))


def create_compute_executor(max_workers: int | None = None) -> ThreadPoolExecutor:
    """Create the bounded `ThreadPoolExecutor` for CPU-bound/immutable work.

    Args:
        max_workers: Optional worker cap override; defaults to the configured
            `general.max_compute_workers` setting.

    Returns:
        A configured `ThreadPoolExecutor` named `pulsarity-compute`.
    """
    configured_max = (
        config.config_manager.general.max_compute_workers
        if max_workers is None
        else max_workers
    )
    workers = compute_pool_worker_count(max_workers=configured_max)

    return ThreadPoolExecutor(
        max_workers=workers,
        thread_name_prefix="pulsarity-compute",
    )


async def run_in_compute_pool[**P, T](
    func: Callable[P, T],
    *args: P.args,
    **kwargs: P.kwargs,
) -> T:
    """Execute a synchronous callable on the server compute thread pool.

    Intended for CPU-bound or immutable synchronous work (such as hashing or
    heavy scoring). Preserves the caller's `contextvars.Context` and supports
    keyword arguments.

    Args:
        func: Synchronous callable to execute off the event loop.
        *args: Positional arguments forwarded to `func`.
        **kwargs: Keyword arguments forwarded to `func`.

    Returns:
        The return value of `func(*args, **kwargs)`.

    Raises:
        TypeError: If `func` is a coroutine function.
    """
    if inspect.iscoroutinefunction(func):
        msg = "run_in_compute_pool() requires a synchronous callable, not a coroutine"
        raise TypeError(msg)

    loop = asyncio.get_running_loop()
    caller_ctx = contextvars.copy_context()

    def _run_with_context() -> T:
        return caller_ctx.run(func, *args, **kwargs)

    return await loop.run_in_executor(ctx.compute_executor, _run_with_context)


def run_coroutine_from_thread[T](coro: Coroutine[None, None, T]) -> Future[T]:
    """Schedules a coroutine to run in the set event loop.

    Threadsafe when scheduling coroutines from other threads. Never call
    `.result()` on the returned future from the event loop thread itself, as
    doing so will deadlock.

    Args:
        coro: The coroutine to run

    Returns:
        A `concurrent.futures` Future
    """
    return asyncio.run_coroutine_threadsafe(coro, ctx.evt_loop)


async def wait_task_cancellation(
    tasks: Iterable[asyncio.Task[Any]],
    exc_message: str,
    *,
    timeout: float | None = None,  # noqa: ASYNC109
) -> None:
    """Wait for all background tasks to complete.

    If not completed within the timeout duration, cancel the pending tasks.

    As this function uses `asyncio.wait` internally, the tasks iterable can
    not be empty when passed to the internal function. A check is performed
    to see if the iterable subclasses the `Sized` ABC before passing to the
    `asyncio.wait`. While this will catch most cases, an issue may arise if
    a class that doesn't inherit from it (such as a Generator) doesn't have
    items to iterate over.

    Args:
        tasks: The tasks to wait for
        exc_message: The exception to log as an error
        timeout: The timeout duration. Defaults to None.
    """
    if isinstance(tasks, Sized) and not len(tasks):
        return

    _, pending = await asyncio.wait(tasks, timeout=timeout)

    for task in pending:
        task.cancel()

    await asyncio.gather(*pending, return_exceptions=True)

    for task in pending:
        if not task.cancelled() and (task_ex := task.exception()) is not None:
            logger.error(exc_message, exc_info=task_ex)
