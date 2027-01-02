"""System event broker."""

import asyncio
import bisect
import inspect
import itertools
import logging
import math
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass
from enum import Enum, auto, unique
from typing import TYPE_CHECKING, Any, final

from pulsarity._core import ctx

if TYPE_CHECKING:
    from collections.abc import (
        AsyncGenerator,
        AsyncIterator,
        Awaitable,
        Callable,
        Iterable,
        Iterator,
    )
    from collections.abc import Set as AbstractSet

    from pulsarity._core._protobuf.websocket_pb2 import EventID
    from pulsarity._core.events._base import ServerEventData

    type EventCallback = Callable[..., Awaitable[None]]

logger = logging.getLogger(__name__)

_DEFAULT_SUBSCRIBER_QUEUE_SIZE = 1000
_DEFAULT_MAX_CONSECUTIVE_DROPS = 100
_DEFAULT_TRIGGER_TIMEOUT_SEC = 5.0
_DEFAULT_CRITICAL_CALLBACK_TIMEOUT_SEC = 1.0


@unique
class CallbackPriority(Enum):
    """Execution priority tier for registered event callbacks."""

    CRITICAL = auto()
    """Runs first with eager dispatch before normal callbacks start."""
    NORMAL = auto()
    """Default tier; runs concurrently after all critical callbacks finish."""


class SlowSubscriberError(Exception):
    """Raised when a subscriber falls too far behind and is disconnected."""


@dataclass(frozen=True, slots=True)
class _TierDispatchConfig:
    """Timeout and scheduling options for tiered callback execution."""

    critical_timeout: float | None
    """Optional per-callback timeout in seconds for the critical tier."""
    normal_timeout: float | None
    """Optional per-callback timeout in seconds for the normal tier."""
    eager_critical: bool
    """Whether to start critical callbacks eagerly up to their first await."""


@dataclass(frozen=True, slots=True)
class _EvtCallbackData:
    """Registered event callback and its bound default payload."""

    func: EventCallback
    """The async callback function to invoke."""
    default_data: dict[str, Any]
    """Default payload fields merged into each event invocation."""
    priority: CallbackPriority = CallbackPriority.NORMAL
    """Execution priority tier for this callback."""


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


def _validate_timeout(timeout: float | None, name: str = "timeout") -> None:
    """Validate an optional positive finite timeout duration in seconds."""
    if timeout is None:
        return

    if isinstance(timeout, bool) or not isinstance(timeout, int | float):
        msg = f"{name} must be a positive number or None"
        raise TypeError(msg)

    if math.isnan(timeout) or math.isinf(timeout) or timeout <= 0:
        msg = f"{name} must be a positive finite number or None"
        raise ValueError(msg)


def _callback_priority_key(entry: _EvtCallbackData) -> int:
    """Return the sort key for ordering callbacks by priority tier."""
    return entry.priority.value


def validate_event_callback(
    callback: EventCallback,
    priority: CallbackPriority,
) -> None:
    """Validate an async event callback callable and its ``CallbackPriority``."""
    if not inspect.iscoroutinefunction(callback):
        msg = "Event callbacks must be async coroutine functions"
        raise TypeError(msg)

    if not isinstance(priority, CallbackPriority):
        msg = "priority must be a CallbackPriority member"
        raise TypeError(msg)


def _iter_priority_tiers(
    callbacks: tuple[_EvtCallbackData, ...],
) -> Iterator[tuple[CallbackPriority, Iterator[_EvtCallbackData]]]:
    """Yield `(priority, tier_callbacks)` groups from a priority-sorted snapshot."""
    yield from itertools.groupby(callbacks, key=lambda entry: entry.priority)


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
        "_critical_timeout",
        "_max_consecutive_drops",
        "_subscriber_queue_size",
    )

    def __init__(
        self,
        *,
        subscriber_queue_size: int = _DEFAULT_SUBSCRIBER_QUEUE_SIZE,
        max_consecutive_drops: int = _DEFAULT_MAX_CONSECUTIVE_DROPS,
        critical_timeout: float | None = _DEFAULT_CRITICAL_CALLBACK_TIMEOUT_SEC,
    ) -> None:
        """Initialize empty subscriber connections and event callback stores.

        Args:
            subscriber_queue_size: Maximum queued events per subscriber before
                incoming events begin dropping. Defaults to 1000.
            max_consecutive_drops: Number of consecutive dropped events before a
                stalled subscriber is disconnected. Defaults to 100.
            critical_timeout: Safety timeout in seconds applied to each
                `CallbackPriority.CRITICAL` callback during `trigger_background()`,
                or `None` for no timeout. Defaults to 1.0.

        Raises:
            TypeError: If a limit is not an integer (or is a `bool`), or if
                `critical_timeout` is not a numeric value or `None`.
            ValueError: If a limit is less than 1, or if `critical_timeout` is
                not a positive finite number.
        """
        self._subscriber_queue_size = _validate_positive_int(
            subscriber_queue_size, "subscriber_queue_size"
        )
        self._max_consecutive_drops = _validate_positive_int(
            max_consecutive_drops, "max_consecutive_drops"
        )
        _validate_timeout(critical_timeout, "critical_timeout")
        self._critical_timeout = critical_timeout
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
        """Publish an event to subscribers and run callbacks by priority tier.

        All `CallbackPriority.CRITICAL` callbacks run concurrently to completion
        before `CallbackPriority.NORMAL` callbacks begin.

        Args:
            data: The server event to publish and dispatch.
            timeout: Per-callback timeout in seconds applied to both priority
                tiers, or `None` for no timeout. Defaults to 5.0 seconds.

        Raises:
            TypeError: If `timeout` is not a numeric value or `None`.
            ValueError: If `timeout` is not a positive finite number.
        """
        _validate_timeout(timeout)
        self.publish(data)
        callbacks = self._callbacks.get(data.event_id)

        if callbacks is None:
            return

        config = _TierDispatchConfig(
            critical_timeout=timeout,
            normal_timeout=timeout,
            eager_critical=True,
        )
        await self._callback_runner(tuple(callbacks), data, config)

    def trigger_background(self, data: ServerEventData) -> None:
        """Publish an event to subscribers and schedule callbacks in the background.

        When `CallbackPriority.CRITICAL` callbacks are registered, they start
        eagerly up to their first `await` before `trigger_background()` returns
        and finish (bounded by `critical_timeout`) before `NORMAL` callbacks
        are scheduled.

        Args:
            data: The server event to publish and dispatch.
        """
        self.publish(data)
        callbacks = self._callbacks.get(data.event_id)

        if callbacks is None:
            return

        snapshot = tuple(callbacks)
        has_critical = snapshot[0].priority is CallbackPriority.CRITICAL

        if has_critical:
            loop = asyncio.get_running_loop()
            config = _TierDispatchConfig(
                critical_timeout=self._critical_timeout,
                normal_timeout=None,
                eager_critical=True,
            )
            task = loop.create_task(
                self._callback_runner(snapshot, data, config),
                eager_start=True,
            )
            ctx.background_tasks.add_pregenerated_task(task)
        else:
            config = _TierDispatchConfig(
                critical_timeout=self._critical_timeout,
                normal_timeout=None,
                eager_critical=False,
            )
            ctx.background_tasks.add_background_task(
                self._callback_runner,
                snapshot,
                data,
                config,
            )

    async def _callback_runner(
        self,
        callbacks: tuple[_EvtCallbackData, ...],
        data: ServerEventData,
        config: _TierDispatchConfig,
    ) -> None:
        """Run callbacks tier by tier in priority order.

        Args:
            callbacks: Priority-sorted snapshot of registered callbacks.
            data: Event payload to pass to each callback.
            config: Timeout and eager-start options for each tier.
        """
        event_data = data.to_callback_data()

        for priority, tier_callbacks in _iter_priority_tiers(callbacks):
            is_critical = priority is CallbackPriority.CRITICAL
            await self._run_tier(
                tier_callbacks,
                event_data,
                timeout=config.critical_timeout
                if is_critical
                else config.normal_timeout,
                eager_start=config.eager_critical if is_critical else False,
            )

    async def _run_tier(
        self,
        callbacks: Iterable[_EvtCallbackData],
        event_data: dict[str, Any],
        *,
        timeout: float | None,
        eager_start: bool,
    ) -> None:
        """Run all callbacks in a single priority tier concurrently.

        Args:
            callbacks: Callbacks belonging to this priority tier.
            event_data: Base public event payload dict.
            timeout: Optional per-callback timeout in seconds.
            eager_start: Whether to start tasks eagerly up to their first await.
        """
        async with asyncio.TaskGroup() as tg:
            for callback in callbacks:
                cb_data = callback.default_data | event_data
                tg.create_task(
                    self._run_single_callback(
                        callback.func,
                        cb_data,
                        timeout=timeout,
                    ),
                    eager_start=eager_start,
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
        priority: CallbackPriority = CallbackPriority.NORMAL,
    ) -> None:
        """Register an async callback to run when an event triggers.

        `CallbackPriority.CRITICAL` callbacks run concurrently to completion
        before `CallbackPriority.NORMAL` callbacks are started. In background
        triggers, `CRITICAL` callbacks also start eagerly up to their first
        `await`.

        Args:
            callback: The async coroutine function (or `functools.partial`
                wrapping one) to run.
            event: The id of the event to register the callback against.
            default_kwargs: Default keyword arguments to include in each
                callback's isolated event data dictionary. Defaults to None.
            priority: Execution priority tier for this callback. Defaults to
                `CallbackPriority.NORMAL`.

        Raises:
            TypeError: If `callback` is not an async coroutine function or
                `priority` is not a `CallbackPriority` member.
            ValueError: If `callback` is already registered for `event`.
        """
        validate_event_callback(callback, priority)

        callbacks = self._callbacks.setdefault(event, [])

        if any(callback == entry.func for entry in callbacks):
            msg = "Callback already registered for this event"
            raise ValueError(msg)

        copied_kwargs = {} if default_kwargs is None else dict(default_kwargs)
        bisect.insort_right(
            callbacks,
            _EvtCallbackData(callback, copied_kwargs, priority),
            key=_callback_priority_key,
        )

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

    def has_registered_callbacks(self) -> bool:
        """Return whether any event callbacks are currently registered."""
        return any(self._callbacks.values())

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
