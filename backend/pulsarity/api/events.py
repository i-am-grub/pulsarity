"""Async event callbacks and priority tiers for Pulsarity plugins.

Subscribe to server lifecycle and race events using ``@register_as_callback`` or
``register_event_callback``, and remove subscriptions with
``unregister_event_callback``.

Invariants:
    - All callbacks must be ``async def`` coroutine functions (or
      ``functools.partial`` wrapping one); synchronous functions raise
      ``TypeError``.
    - ``CallbackPriority.CRITICAL`` callbacks run concurrently to completion
      before ``CallbackPriority.NORMAL`` callbacks start. In background
      triggers, ``CRITICAL`` callbacks start eagerly up to their first
      ``await`` and enforce a 1.0-second safety timeout.
    - Callbacks execute on the main ``asyncio`` event loop; never block them
      with synchronous I/O or heavy CPU work.

Example:
    ```python
    from pulsarity.api.events import (
        CallbackPriority,
        EventID,
        register_as_callback,
    )


    @register_as_callback(
        EventID.EVENT_RACE_START,
        priority=CallbackPriority.NORMAL,
    )
    async def on_race_start(data: dict[str, object]) -> None:
        print("Race started:", data)
    ```

Documentation:
    Run ``pulsarity docs events`` for the full guide.
"""

from typing import TYPE_CHECKING, Any

from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.events import CallbackPriority

if TYPE_CHECKING:
    from collections.abc import Callable

    from pulsarity._core.events.broker import EventCallback

__all__ = (
    "CallbackPriority",
    "EventID",
    "register_as_callback",
    "register_event_callback",
    "unregister_event_callback",
)


def register_event_callback(
    callback: EventCallback,
    event: EventID,
    *,
    default_kwargs: dict[str, Any] | None = None,
    priority: CallbackPriority = CallbackPriority.NORMAL,
) -> None:
    """Register an async callback to run when an event triggers.

    ``CallbackPriority.CRITICAL`` callbacks run concurrently to completion
    before ``CallbackPriority.NORMAL`` callbacks are started. In background
    triggers, ``CRITICAL`` callbacks also start eagerly up to their first
    ``await`` with a 1.0-second safety timeout.

    Args:
        callback: The async coroutine function (or ``functools.partial``
            wrapping one) to run.
        event: The id of the event to register the callback against.
        default_kwargs: Default keyword arguments to include in each
            callback's isolated event data dictionary. Defaults to ``None``.
        priority: Execution priority tier for this callback. Defaults to
            ``CallbackPriority.NORMAL``.

    Raises:
        TypeError: If ``callback`` is not an async coroutine function or
            ``priority`` is not a ``CallbackPriority`` member.
        ValueError: If ``callback`` is already registered for ``event``.
    """
    ctx.event_broker.register_event_callback(
        callback,
        event,
        default_kwargs=default_kwargs,
        priority=priority,
    )


def unregister_event_callback(
    callback: EventCallback,
    event: EventID,
) -> None:
    """Unregister an event callback.

    Args:
        callback: The callback to remove.
        event: The identifier of the event to unregister the callback from.

    Raises:
        RuntimeError: If ``callback`` is not registered for ``event``.
    """
    ctx.event_broker.unregister_event_callback(callback, event)


def register_as_callback[T: EventCallback](
    event: EventID,
    *,
    default_kwargs: dict[str, Any] | None = None,
    priority: CallbackPriority = CallbackPriority.NORMAL,
) -> Callable[[T], T]:
    """Decorator for registering an async event callback on module import.

    Args:
        event: The id of the event to register the callback against.
        default_kwargs: Default keyword arguments to include in each
            callback's isolated event data dictionary. Defaults to None.
        priority: Execution priority tier for this callback. Defaults to
            `CallbackPriority.NORMAL`.

    Returns:
        The registered function.

    Raises:
        TypeError: If the decorated function is not an async coroutine function
            or `priority` is not a `CallbackPriority` member.
        ValueError: If the decorated function is already registered for `event`.
    """

    def inner(func: T) -> T:
        ctx.event_broker.register_event_callback(
            func,
            event,
            default_kwargs=default_kwargs,
            priority=priority,
        )

        return func

    return inner
