"""Public utility helpers for Pulsarity plugins."""

from typing import TYPE_CHECKING

from pulsarity._core.utils.asyncio import (
    run_coroutine_from_thread as _run_coroutine_from_thread,
)
from pulsarity._core.utils.asyncio import run_in_compute_pool as _run_in_compute_pool
from pulsarity._core.utils.collections import ValueSortedDict

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from concurrent.futures import Future

__all__ = (
    "ValueSortedDict",
    "run_coroutine_from_thread",
    "run_in_compute_pool",
)


async def run_in_compute_pool[**P, T](
    func: Callable[P, T],
    *args: P.args,
    **kwargs: P.kwargs,
) -> T:
    """Execute a synchronous callable on the server compute thread pool.

    Use this helper for CPU-bound or immutable synchronous computations (such as
    heavy scoring, cryptography, or data transformations) so the main asyncio
    event loop stays responsive during live race timing. For blocking I/O (such
    as serial ports or synchronous HTTP clients), prefer ``asyncio.to_thread``.

    Args:
        func: Synchronous callable to execute off the event loop.
        *args: Positional arguments forwarded to ``func``.
        **kwargs: Keyword arguments forwarded to ``func``.

    Returns:
        The return value of ``func(*args, **kwargs)``.

    Raises:
        TypeError: If ``func`` is a coroutine function.
    """
    return await _run_in_compute_pool(func, *args, **kwargs)


def run_coroutine_from_thread[T](coro: Coroutine[None, None, T]) -> Future[T]:
    """Schedule a coroutine on Pulsarity's main asyncio event loop from another thread.

    .. warning::
        Never call ``.result()`` on the returned ``Future`` from the event loop
        thread itself, and avoid blocking compute-pool workers waiting on
        coroutines that submit work back into the compute pool.

    Args:
        coro: Coroutine to schedule on the application event loop.

    Returns:
        A ``concurrent.futures.Future`` resolving to the coroutine's result.
    """
    return _run_coroutine_from_thread(coro)
