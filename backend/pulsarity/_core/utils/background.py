"""Background task manager."""

import asyncio
import inspect
import logging
from typing import TYPE_CHECKING, Any, final

from pulsarity._core.utils.asyncio import wait_task_cancellation

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine

__all__ = ("BackgroundTaskManager",)

logger = logging.getLogger(__name__)


def _log_task_exception(task: asyncio.Task[Any]) -> None:
    """Log any non-cancellation exception raised by a completed task."""
    if not task.cancelled() and (task_ex := task.exception()) is not None:
        logger.error("Error encountered in background task", exc_info=task_ex)


@final
class BackgroundTaskManager:
    """Tracks fire-and-forget asyncio tasks for exception logging and shutdown.

    All methods must be called from the active asyncio event loop thread.
    """

    __slots__ = ("_closed", "_tasks")

    def __init__(self) -> None:
        """Initialize an empty, open background task registry."""
        self._tasks: set[asyncio.Task[Any]] = set()
        self._closed: bool = False

    def _on_task_done(self, task: asyncio.Task[Any]) -> None:
        """Untrack a completed background task and log any unhandled exception."""
        self._tasks.discard(task)
        _log_task_exception(task)

    def _track_task(self, task: asyncio.Task[Any]) -> None:
        """Track an active task for shutdown, or log immediately if already done."""
        if task.done():
            _log_task_exception(task)
            return

        self._tasks.add(task)
        task.add_done_callback(self._on_task_done)

    def add_background_task[T](
        self,
        func: Callable[..., Awaitable[T]],
        *args: Any,
        **kwargs: Any,
    ) -> asyncio.Task[T]:
        """Schedule an async callable as a tracked background task.

        Must be called on the active asyncio event loop thread before
        `shutdown()` is invoked.

        Args:
            func: The async callable to run.
            *args: Positional arguments forwarded to `func`.
            **kwargs: Keyword arguments forwarded to `func`.

        Returns:
            A scheduled asyncio `Task`.

        Raises:
            RuntimeError: If called off the event loop or after `shutdown()`.
        """
        loop = asyncio.get_running_loop()

        if self._closed:
            msg = "BackgroundTaskManager is shutting down"
            raise RuntimeError(msg)

        awaitable = func(*args, **kwargs)

        if inspect.iscoroutine(awaitable):
            coro: Coroutine[Any, Any, T] = awaitable
        else:

            async def _wrapper(target: Awaitable[T]) -> T:
                return await target

            coro = _wrapper(awaitable)

        task = loop.create_task(coro)
        self._track_task(task)

        return task

    def add_pregenerated_task(self, task: asyncio.Task[Any]) -> None:
        """Register an existing asyncio task for tracking and shutdown cleanup.

        Must be called on the active asyncio event loop thread before
        `shutdown()` is invoked. If the manager is already shutting down, any
        pending `task` is cancelled before `RuntimeError` is raised.

        Args:
            task: The task to add to the background manager.

        Raises:
            RuntimeError: If called off the event loop or after `shutdown()`.
        """
        _ = asyncio.get_running_loop()

        if self._closed:
            if not task.done():
                task.cancel()

            msg = "BackgroundTaskManager is shutting down"
            raise RuntimeError(msg)

        self._track_task(task)

    async def shutdown(self, timeout: float) -> None:
        """Close the manager, await tracked tasks, and cancel any that time out.

        Once called, attempting to register new background tasks raises
        `RuntimeError`. Subsequent calls are no-ops once tasks have drained.

        Args:
            timeout: Maximum duration in seconds to wait before cancelling
                remaining background tasks.
        """
        self._closed = True

        if not self._tasks:
            return

        batch = tuple(self._tasks)
        self._tasks.clear()

        for task in batch:
            task.remove_done_callback(self._on_task_done)

        msg = "Error encountered in background task"
        await wait_task_cancellation(batch, msg, timeout=timeout)
