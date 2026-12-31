"""System event broker."""

import asyncio
import bisect
import copy
import functools
import inspect
import itertools
import logging
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Self, final

from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.events.server import EvtPriority
from pulsarity._core.utils import background

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Awaitable, Callable

    from pulsarity._core._protobuf.websocket_pb2 import EventID
    from pulsarity._core.events._base import ServerEventData

    type EventCallback = Callable[..., Awaitable[None]]

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _EvtCallbackData:
    """Dataclass used for containing event callback data."""

    priority: EvtPriority
    func: EventCallback
    default_data: dict[str, Any]

    _counter: ClassVar[itertools.count[int]] = itertools.count()
    _id: int = field(default_factory=functools.partial(next, _counter))

    def __lt__(self, other: Self):
        """Less than comparsion. Enables the use of builtin sorting algorithms."""
        return (self.priority, self._id) < (other.priority, other._id)


@final
class EventBroker:
    """Distributes server side events to clients and triggers event callbacks."""

    __slots__ = ("_callbacks", "_connections")

    def __init__(self) -> None:
        """Initialize empty subscriber connections and event callback stores."""
        self._connections: set[asyncio.PriorityQueue[ServerEventData]] = set()
        self._callbacks: dict[EventID, list[_EvtCallbackData]] = defaultdict(list)

    def publish(self, data: ServerEventData) -> None:
        """Push the event data to all subscribed clients.

        Args:
            data: The data to publish
        """
        for connection in self._connections:
            try:
                connection.put_nowait(data)
            except asyncio.QueueFull:
                logger.warning("Websocket client queue full.")

    async def trigger(self, data: ServerEventData) -> None:
        """Publishes data to all subscribed clients and triggers registered callbacks.

        Args:
            data: The data to publish
        """
        self.publish(data)
        callbacks = copy.copy(self._callbacks[data.event_id])
        await self._callback_runner(callbacks, data)

    def trigger_background(self, data: ServerEventData) -> None:
        """Publishes data to all clients and runs callbacks in the background.

        Args:
            data: The event data to pulish and run in the background
        """
        self.publish(data)
        callbacks = copy.copy(self._callbacks[data.event_id])
        background.add_background_task(self._callback_runner, callbacks, data)

    async def _callback_runner(
        self,
        callbacks: list[_EvtCallbackData],
        data: ServerEventData,
    ) -> None:
        """Run all procided callbacks sequentially.

        Args:
            callbacks: The callbacks to run
            data: The event data
        """
        data_ = asdict(data)

        for callback in callbacks:
            cb_data = callback.default_data | data_
            try:
                await callback.func(cb_data)
            except asyncio.CancelledError:
                raise
            except BaseException:
                logger.exception(
                    "Encountered error running %s as an event callback",
                    callback.func,
                )
                continue

    def register_event_callback(
        self,
        callback: EventCallback,
        event: EventID,
        *,
        priority: EvtPriority = EvtPriority.LOWEST,
        default_kwargs: dict[str, Any] | None = None,
    ) -> None:
        """Register an async callback to run when an event is published.

        Args:
            callback: The async coroutine function (or `functools.partial`
                wrapping one) to run.
            event: The id of the event to register the callback against.
            priority: The priority associated with scheduling the callback.
            default_kwargs: Default keyword arguments to use and/or include.

        Raises:
            TypeError: If `callback` is not an async coroutine function.
        """
        if not inspect.iscoroutinefunction(callback):
            msg = "Event callbacks must be async coroutine functions"
            raise TypeError(msg)

        if default_kwargs is None:
            default_kwargs = {}

        evt_cb = _EvtCallbackData(priority, callback, default_kwargs)
        bisect.insort_right(self._callbacks[event], evt_cb)

    def unregister_event_callback(
        self,
        callback: EventCallback,
        event: EventID,
    ) -> None:
        """Unregister an event callback.

        Args:
            callback: The callback to remove
            event: The identifier of the event to register the callback against

        Raises:
            RuntimeError: Raised when attempting to unregister a non-registerd callback.
        """
        callbacks = self._callbacks[event]
        for callback_ in callbacks:
            if callback is callback_.func:
                callbacks.remove(callback_)
                break
        else:
            msg = "Callback not registered in the system"
            raise RuntimeError(msg)

    async def subscribe(
        self,
    ) -> AsyncGenerator[ServerEventData]:
        """Subscribe to recieve server events. Typically used for client connections.

        Yields:
            System event data
        """
        connection: asyncio.PriorityQueue[ServerEventData] = asyncio.PriorityQueue(
            maxsize=1000
        )
        self._connections.add(connection)
        try:
            while True:
                yield await connection.get()
        finally:
            self._connections.remove(connection)
