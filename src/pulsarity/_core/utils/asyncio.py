"""Asyncio helpers."""

import asyncio
import inspect
import logging
from collections.abc import Sized
from typing import TYPE_CHECKING, Any

from pulsarity._core import ctx

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine, Iterable
    from concurrent.futures import Future

logger = logging.getLogger(__name__)


def ensure_async[**P, T](
    func: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> Awaitable[T]:
    """Ensures that the provided function is ran asynchronously.

    Args:
        func: The function to run
        args: The positional arguments
        kwargs: The keyword arguments

    Returns:
        A generated coroutine
    """
    if inspect.iscoroutinefunction(func):
        return func(*args, **kwargs)

    return ctx.evt_loop.run_in_executor(None, func, *args, **kwargs)


def run_coroutine_from_thread[T](coro: Coroutine[None, None, T]) -> Future[T]:
    """Schedules a coroutine to run in the set event loop.

    Threadsafe when scheduling coroutines from other threads.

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
