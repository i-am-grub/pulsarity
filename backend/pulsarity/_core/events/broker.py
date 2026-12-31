"""System event broker."""

import asyncio
import inspect
import logging
import math
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, final

from pulsarity._core import ctx

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
    from collections.abc import Set as AbstractSet

    from pulsarity._core._protobuf.websocket_pb2 import EventID
    from pulsarity._core.events._base import ServerEventData

    type EventCallback = Callable[..., Awaitable[None]]

logger = logging.getLogger(__name__)

_DEFAULT_SUBSCRIBER_QUEUE_SIZE = 1000
_DEFAULT_MAX_CONSECUTIVE_DROPS = 100
_DEFAULT_TRIGGER_TIMEOUT_SEC = 5.0


class SlowSubscriberError(Exception):
    """Raised when a subscriber falls too far behind and is disconnected."""


@dataclass(frozen=True, slots=True)
class _EvtCallbackData:
    """Registered event callback and its bound default payload."""

    func: EventCallback
    default_data: dict[str, Any]


@dataclass(slots=True, eq=False)
class _Subscriber:
    """Per-subscriber queue and stall tracking state."""

    queue: asyncio.PriorityQueue[ServerEventData]
    scopes: AbstractSet[str] | None = None
    consecutive_drops: int = 0
    stalled: bool = False


def _validate_positive_int(value: int, name: str) -> int:
    """Validate that `value` is a positive integer (excluding booleans)."""
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{name} must be an integer"
        raise TypeError(msg)

    if value < 1:
        msg = f"{name} must be >= 1"
        raise ValueError(msg)

    return value


def _validate_timeout(timeout: float | None) -> None:
    """Validate an optional positive finite timeout duration in seconds."""
    if timeout is None:
        return

    if isinstance(timeout, bool) or not isinstance(timeout, int | float):
        msg = "timeout must be a positive number or None"
        raise TypeError(msg)

    if math.isnan(timeout) or math.isinf(timeout) or timeout <= 0:
        msg = "timeout must be a positive finite number or None"
        raise ValueError(msg)


@final
class EventBroker:
    """Distributes server-side events to subscribers and runs event callbacks.

    All broker methods are intended to run on the server's asyncio event loop
    thread. Cross-thread callers must marshal calls onto the event loop (for
    example via `run_coroutine_from_thread`).
    """

    __slots__ = (
        "_callbacks",
        "_connections",
        "_max_consecutive_drops",
        "_subscriber_queue_size",
    )

    def __init__(
        self,
        *,
        subscriber_queue_size: int = _DEFAULT_SUBSCRIBER_QUEUE_SIZE,
        max_consecutive_drops: int = _DEFAULT_MAX_CONSECUTIVE_DROPS,
    ) -> None:
        """Initialize empty subscriber connections and event callback stores.

        Args:
            subscriber_queue_size: Maximum queued events per subscriber before
                incoming events begin dropping. Defaults to 1000.
            max_consecutive_drops: Number of consecutive dropped events before a
                stalled subscriber is disconnected. Defaults to 100.

        Raises:
            TypeError: If either limit is not an integer (or is a `bool`).
            ValueError: If either limit is less than 1.
        """
        self._subscriber_queue_size = _validate_positive_int(
            subscriber_queue_size, "subscriber_queue_size"
        )
        self._max_consecutive_drops = _validate_positive_int(
            max_consecutive_drops, "max_consecutive_drops"
        )
        self._connections: set[_Subscriber] = set()
        self._callbacks: dict[EventID, list[_EvtCallbackData]] = {}

    def publish(self, data: ServerEventData) -> None:
        """Push event data to all authorized subscribed clients.

        Subscribers registered with `scopes` only receive events where
        `data.is_authorized(scopes)` is `True`, avoiding queue pressure from
        unauthorized events. Logs once when a subscriber's queue fills, logs a
        recovery summary once space becomes available again, and disconnects
        subscribers that drop `max_consecutive_drops` consecutive events.

        Args:
            data: The server event to broadcast.
        """
        for sub in tuple(self._connections):
            if sub.scopes is not None and not data.is_authorized(sub.scopes):
                continue

            try:
                sub.queue.put_nowait(data)
            except asyncio.QueueFull:
                sub.consecutive_drops += 1

                if sub.consecutive_drops == 1:
                    logger.warning("Websocket client queue full; dropping events.")

                if sub.consecutive_drops >= self._max_consecutive_drops:
                    sub.stalled = True
                    self._connections.discard(sub)
                    sub.queue.shutdown(immediate=True)
                    logger.warning(
                        "Disconnected stalled websocket subscriber after %d drops.",
                        sub.consecutive_drops,
                    )
            else:
                if sub.consecutive_drops > 0:
                    logger.warning(
                        "Websocket client queue recovered after dropping %d event(s).",
                        sub.consecutive_drops,
                    )
                    sub.consecutive_drops = 0

    async def trigger(
        self,
        data: ServerEventData,
        *,
        timeout: float | None = _DEFAULT_TRIGGER_TIMEOUT_SEC,
    ) -> None:
        """Publish an event to subscribers and run callbacks concurrently.

        Args:
            data: The server event to publish and dispatch.
            timeout: Per-callback timeout in seconds, or `None` for no timeout.
                Defaults to 5.0 seconds.

        Raises:
            TypeError: If `timeout` is not a numeric value or `None`.
            ValueError: If `timeout` is not a positive finite number.
        """
        _validate_timeout(timeout)
        self.publish(data)
        callbacks = self._callbacks.get(data.event_id)

        if callbacks is None:
            return

        await self._callback_runner(list(callbacks), data, timeout=timeout)

    def trigger_background(self, data: ServerEventData) -> None:
        """Publish an event to subscribers and schedule callbacks in the background.

        Args:
            data: The server event to publish and dispatch.
        """
        self.publish(data)
        callbacks = self._callbacks.get(data.event_id)

        if callbacks is None:
            return

        ctx.background_tasks.add_background_task(
            self._callback_runner,
            list(callbacks),
            data,
            timeout=None,
        )

    async def _callback_runner(
        self,
        callbacks: list[_EvtCallbackData],
        data: ServerEventData,
        *,
        timeout: float | None,
    ) -> None:
        """Run all provided callbacks concurrently with isolated payload copies.

        Args:
            callbacks: Snapshot of registered callbacks to invoke.
            data: Event payload to pass to each callback.
            timeout: Optional per-callback timeout in seconds.
        """
        event_data = data.to_callback_data()

        async with asyncio.TaskGroup() as tg:
            for callback in callbacks:
                cb_data = callback.default_data | event_data
                tg.create_task(
                    self._run_single_callback(
                        callback.func,
                        cb_data,
                        timeout=timeout,
                    )
                )

    async def _run_single_callback(
        self,
        func: EventCallback,
        cb_data: dict[str, Any],
        *,
        timeout: float | None,
    ) -> None:
        """Invoke a single callback with optional timeout and error isolation.

        Args:
            func: The async callback function to invoke.
            cb_data: Isolated payload dict for this callback invocation.
            timeout: Optional timeout in seconds.
        """
        deadline = asyncio.timeout(timeout)

        try:
            async with deadline:
                await func(cb_data)
        except TimeoutError:
            if deadline.expired():
                logger.warning(
                    "Timed out running %s as an event callback after %s seconds",
                    func,
                    timeout,
                )
            else:
                logger.exception(
                    "Encountered error running %s as an event callback",
                    func,
                )
        except Exception:
            logger.exception(
                "Encountered error running %s as an event callback",
                func,
            )

    def register_event_callback(
        self,
        callback: EventCallback,
        event: EventID,
        *,
        default_kwargs: dict[str, Any] | None = None,
    ) -> None:
        """Register an async callback to run concurrently when an event triggers.

        Args:
            callback: The async coroutine function (or `functools.partial`
                wrapping one) to run.
            event: The id of the event to register the callback against.
            default_kwargs: Default keyword arguments to include in each
                callback's isolated event data dictionary. Defaults to None.

        Raises:
            TypeError: If `callback` is not an async coroutine function.
            ValueError: If `callback` is already registered for `event`.
        """
        if not inspect.iscoroutinefunction(callback):
            msg = "Event callbacks must be async coroutine functions"
            raise TypeError(msg)

        callbacks = self._callbacks.setdefault(event, [])

        if any(callback == entry.func for entry in callbacks):
            msg = "Callback already registered for this event"
            raise ValueError(msg)

        copied_kwargs = {} if default_kwargs is None else dict(default_kwargs)
        callbacks.append(_EvtCallbackData(callback, copied_kwargs))

    def unregister_event_callback(
        self,
        callback: EventCallback,
        event: EventID,
    ) -> None:
        """Unregister an event callback.

        Args:
            callback: The callback to remove.
            event: The identifier of the event to unregister the callback from.

        Raises:
            RuntimeError: Raised when attempting to unregister a non-registered
                callback.
        """
        callbacks = self._callbacks.get(event)

        if callbacks is not None:
            for entry in callbacks:
                if callback == entry.func:
                    callbacks.remove(entry)

                    if not callbacks:
                        del self._callbacks[event]

                    return

        msg = "Callback not registered in the system"
        raise RuntimeError(msg)

    @asynccontextmanager
    async def subscribe(
        self,
        *,
        scopes: AbstractSet[str] | None = None,
    ) -> AsyncGenerator[AsyncIterator[ServerEventData]]:
        """Subscribe to receive prioritized server events.

        Args:
            scopes: Optional permission scopes held by the subscriber. When
                provided, events where `event.is_authorized(scopes)` is `False`
                are skipped before enqueuing.

        Yields:
            An async iterator of queued `ServerEventData` events.

        Raises:
            SlowSubscriberError: Raised during iteration if the subscriber falls
                too far behind and is disconnected by the broker.
        """
        sub = _Subscriber(
            queue=asyncio.PriorityQueue(maxsize=self._subscriber_queue_size),
            scopes=scopes,
        )
        self._connections.add(sub)

        async def _stream() -> AsyncGenerator[ServerEventData]:
            while True:
                try:
                    yield await sub.queue.get()
                except asyncio.QueueShutDown:
                    if sub.stalled:
                        msg = "Subscriber fell too far behind and was disconnected"
                        raise SlowSubscriberError(msg) from None

                    return

        try:
            async with aclosing(_stream()) as stream:
                yield stream
        finally:
            self._connections.discard(sub)
            sub.queue.shutdown(immediate=True)
