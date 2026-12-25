"""Tests for EventBroker pub/sub, priority ordering, and callback dispatch."""

import asyncio
from typing import TYPE_CHECKING, Any, TypedDict

import pytest
from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.events import EventBroker
from pulsarity._core.events.server import (
    EvtPriority,
    ServerEventData,
    ServerStartup,
    SystemHeartBeat,
    SystemPermissionUpdate,
)
from pulsarity._core.utils import background

if TYPE_CHECKING:
    from collections.abc import Iterable


async def _collect_events(broker: EventBroker, count: int) -> list[ServerEventData]:
    """Subscribe to broker and collect a fixed number of published events."""
    received: list[ServerEventData] = []
    async for message in broker.subscribe():
        received.append(message)
        if len(received) == count:
            break
    return received


async def _publish_and_collect(
    broker: EventBroker,
    events: Iterable[ServerEventData],
    expected_count: int,
    *,
    use_trigger: bool = False,
) -> list[ServerEventData]:
    """Start a subscriber, publish/trigger events, and return received order."""
    task = asyncio.create_task(_collect_events(broker, expected_count))
    await asyncio.sleep(0)

    for evt in events:
        if use_trigger:
            await broker.trigger(evt)
        else:
            broker.publish(evt)

    return await task


async def test_single_event_handling() -> None:
    """Publish a single event and verify a subscriber receives it."""
    broker = EventBroker()
    evt = SystemHeartBeat()

    received = await _publish_and_collect(broker, (evt,), 1)

    assert received == [evt]


async def test_multi_event_priority() -> None:
    """Verify subscribers receive higher-priority queued events first."""
    broker = EventBroker()
    low_events = [SystemHeartBeat() for _ in range(3)]
    high_evt = SystemPermissionUpdate()

    received = await _publish_and_collect(broker, [*low_events, high_evt], 4)

    assert received == [high_evt, *low_events]


class _CallbackData(TypedDict):
    flag: asyncio.Event


async def test_event_async_callback() -> None:
    """Verify async callbacks execute with default kwargs on trigger."""
    broker = EventBroker()
    evt = ServerStartup()
    flag = asyncio.Event()

    async def test_cb(data: _CallbackData) -> None:
        data["flag"].set()

    broker.register_event_callback(
        test_cb, EventID.EVENT_STARTUP, default_kwargs={"flag": flag}
    )

    assert not flag.is_set()

    received = await _publish_and_collect(broker, (evt,), 1, use_trigger=True)
    await background.shutdown(5)

    assert received == [evt]
    assert flag.is_set()


async def test_event_sync_callback_and_priority_order() -> None:
    """Verify sync and async callbacks run in priority order on trigger."""
    broker = EventBroker()
    order: list[str] = []

    def low_cb(_data: dict[str, Any]) -> None:
        order.append("low")

    async def high_cb(_data: dict[str, Any]) -> None:
        order.append("high")

    broker.register_event_callback(
        low_cb, EventID.EVENT_STARTUP, priority=EvtPriority.LOW
    )
    broker.register_event_callback(
        high_cb, EventID.EVENT_STARTUP, priority=EvtPriority.HIGH
    )

    await broker.trigger(ServerStartup())

    assert order == ["high", "low"]


async def test_trigger_background_runs_callbacks() -> None:
    """Verify trigger_background dispatches callbacks asynchronously."""
    broker = EventBroker()
    done = asyncio.Event()

    async def on_startup(_data: dict[str, Any]) -> None:
        done.set()

    broker.register_event_callback(on_startup, EventID.EVENT_STARTUP)
    broker.trigger_background(ServerStartup())

    await asyncio.wait_for(done.wait(), timeout=2.0)
    await background.shutdown(5)
    assert done.is_set()


async def test_callback_exception_does_not_block_subsequent_callbacks() -> None:
    """Verify an exception in one callback does not prevent later callbacks."""
    broker = EventBroker()
    second_ran = False

    def failing_cb(_data: dict[str, Any]) -> None:
        msg = "boom"
        raise ValueError(msg)

    def second_cb(_data: dict[str, Any]) -> None:
        nonlocal second_ran
        second_ran = True

    broker.register_event_callback(
        failing_cb, EventID.EVENT_STARTUP, priority=EvtPriority.HIGH
    )
    broker.register_event_callback(
        second_cb, EventID.EVENT_STARTUP, priority=EvtPriority.LOW
    )

    await broker.trigger(ServerStartup())

    assert second_ran is True


async def test_event_callback_unregister_stops_invocation() -> None:
    """Verify unregistered callbacks are no longer called on trigger."""
    broker = EventBroker()
    called = False

    async def cb(_data: dict[str, Any]) -> None:
        nonlocal called
        called = True

    broker.register_event_callback(cb, EventID.EVENT_STARTUP)
    broker.unregister_event_callback(cb, EventID.EVENT_STARTUP)

    await broker.trigger(ServerStartup())

    assert called is False


async def test_event_callback_unregister_missing_raises() -> None:
    """Verify unregistering an unknown callback raises RuntimeError."""
    broker = EventBroker()

    async def cb(_data: dict[str, Any]) -> None:
        pass

    with pytest.raises(RuntimeError, match="Callback not registered in the system"):
        broker.unregister_event_callback(cb, EventID.EVENT_PILOT_ADD)


async def test_publish_drops_when_subscriber_queue_full() -> None:
    """Verify publish logs and does not raise when a subscriber queue is full."""
    broker = EventBroker()
    started = asyncio.Event()

    async def idle_subscriber() -> None:
        async for _ in broker.subscribe():
            started.set()
            await asyncio.sleep(10)

    task = asyncio.create_task(idle_subscriber())
    await asyncio.sleep(0)

    # First event wakes subscriber; next 1001 fill and overflow queue (maxsize=1000)
    for _ in range(1002):
        broker.publish(SystemHeartBeat())

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
