"""Event callbacks."""

from typing import TYPE_CHECKING, Any

from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.events import EventBroker

if TYPE_CHECKING:
    from collections.abc import Callable

    from pulsarity._core.events.broker import EventCallback

__all__ = (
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
) -> None:
    """Register an event callback.

    Args:
        callback: The callback to register.
        event: The event to register the callback under.
        default_kwargs: The default keyword args for the callback. Defaults to None.
    """
    ctx.event_broker.register_event_callback(
        callback, event, default_kwargs=default_kwargs
    )


register_event_callback.__doc__ = EventBroker.register_event_callback.__doc__


def unregister_event_callback(
    callback: EventCallback,
    event: EventID,
) -> None:
    """Unregister an event callback.

    Args:
        callback: The callback to un-register.
        event: The event to remove the callback from.
    """
    ctx.event_broker.unregister_event_callback(callback, event)


unregister_event_callback.__doc__ = EventBroker.unregister_event_callback.__doc__


def register_as_callback[T: EventCallback](
    event: EventID,
    *,
    default_kwargs: dict[str, Any] | None = None,
) -> Callable[[T], T]:
    """Decorator for registering an async event callback on module import.

    Args:
        event: The id of the event to register the callback against.
        default_kwargs: Default keyword arguments to include in each
            callback's isolated event data dictionary. Defaults to None.

    Returns:
        The registered function.

    Raises:
        TypeError: If the decorated function is not an async coroutine function.
        ValueError: If the decorated function is already registered for `event`.
    """

    def inner(func: T) -> T:
        ctx.event_broker.register_event_callback(
            func,
            event,
            default_kwargs=default_kwargs,
        )

        return func

    return inner
