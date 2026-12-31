"""Tests for EventBroker pub/sub, priority ordering, and callback dispatch."""

import asyncio
import functools
import logging
from typing import TYPE_CHECKING, Any, TypedDict

import pytest
from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.events.broker import EventBroker
from pulsarity._core.events.server import (
    EvtPriority,
    ServerEventData,
    ServerStartup,
    SystemHeartBeat,
    SystemPermissionUpdate,
)

if TYPE_CHECKING:
    from collections.abc import Iterable


async def _collect_events(count: int) -> list[ServerEventData]:
    """Subscribe to ctx.event_broker and collect a fixed number of events."""
    received: list[ServerEventData] = []
    async for message in ctx.event_broker.subscribe():
        received.append(message)
        if len(received) == count:
            break
    return received


async def _publish_and_collect(
    events: Iterable[ServerEventData],
    expected_count: int,
    *,
    use_trigger: bool = False,
) -> list[ServerEventData]:
    """Start a subscriber eagerly, publish/trigger events, and return received order."""
    task = asyncio.create_task(_collect_events(expected_count), eager_start=True)
    try:
        for evt in events:
            if use_trigger:
                await ctx.event_broker.trigger(evt)
            else:
                ctx.event_broker.publish(evt)

        return await asyncio.wait_for(task, timeout=2.0)
    finally:
        if not task.done():
            task.cancel()


async def test_single_event_handling() -> None:
    """Publishing a single event delivers it to an active subscriber."""
    evt = SystemHeartBeat()

    received = await _publish_and_collect((evt,), 1)

    assert received == [evt]


async def test_multi_event_priority() -> None:
    """Subscribers receive higher-priority queued events before lower-priority ones."""
    low_events = [SystemHeartBeat() for _ in range(3)]
    high_evt = SystemPermissionUpdate()

    received = await _publish_and_collect([*low_events, high_evt], 4)

    assert received == [high_evt, *low_events]


class _CallbackData(TypedDict):
    flag: asyncio.Event


async def test_event_async_callback() -> None:
    """Async callbacks execute with default_kwargs on trigger."""
    evt = ServerStartup()
    flag = asyncio.Event()

    async def test_cb(data: _CallbackData) -> None:
        data["flag"].set()

    ctx.event_broker.register_event_callback(
        test_cb, EventID.EVENT_STARTUP, default_kwargs={"flag": flag}
    )
    assert not flag.is_set()

    received = await _publish_and_collect((evt,), 1, use_trigger=True)

    assert received == [evt]
    assert flag.is_set()


async def test_event_callbacks_follow_priority_and_fifo_order() -> None:
    """Async callbacks run in priority order with FIFO tie-breaking."""
    order: list[str] = []

    async def low_cb(_data: dict[str, Any]) -> None:
        order.append("low")

    async def high_first(_data: dict[str, Any]) -> None:
        order.append("high-1")

    async def high_second(tag: str, _data: dict[str, Any]) -> None:
        order.append(tag)

    ctx.event_broker.register_event_callback(
        low_cb, EventID.EVENT_STARTUP, priority=EvtPriority.LOW
    )
    ctx.event_broker.register_event_callback(
        high_first, EventID.EVENT_STARTUP, priority=EvtPriority.HIGH
    )
    ctx.event_broker.register_event_callback(
        functools.partial(high_second, "high-2"),
        EventID.EVENT_STARTUP,
        priority=EvtPriority.HIGH,
    )

    await ctx.event_broker.trigger(ServerStartup())

    assert order == ["high-1", "high-2", "low"]


def test_register_event_callback_rejects_sync_callable() -> None:
    """register_event_callback raises TypeError for synchronous functions."""

    def sync_cb(_data: dict[str, Any]) -> None:
        pass

    with pytest.raises(TypeError, match="async coroutine functions"):
        ctx.event_broker.register_event_callback(sync_cb, EventID.EVENT_STARTUP)  # ty: ignore[invalid-argument-type]


async def test_trigger_background_runs_callbacks() -> None:
    """trigger_background dispatches registered callbacks asynchronously."""
    done = asyncio.Event()

    async def on_startup(_data: dict[str, Any]) -> None:
        done.set()

    ctx.event_broker.register_event_callback(on_startup, EventID.EVENT_STARTUP)
    ctx.event_broker.trigger_background(ServerStartup())

    await asyncio.wait_for(done.wait(), timeout=2.0)
    assert done.is_set()


async def test_callback_exception_does_not_block_subsequent_callbacks() -> None:
    """An exception in one callback does not prevent later callbacks from running."""
    second_ran = False

    async def failing_cb(_data: dict[str, Any]) -> None:
        msg = "boom"
        raise ValueError(msg)

    async def second_cb(_data: dict[str, Any]) -> None:
        nonlocal second_ran
        second_ran = True

    ctx.event_broker.register_event_callback(
        failing_cb, EventID.EVENT_STARTUP, priority=EvtPriority.HIGH
    )
    ctx.event_broker.register_event_callback(
        second_cb, EventID.EVENT_STARTUP, priority=EvtPriority.LOW
    )

    await ctx.event_broker.trigger(ServerStartup())

    assert second_ran is True


async def test_event_callback_unregister_stops_invocation() -> None:
    """Unregistered callbacks are no longer called when an event triggers."""
    called = False

    async def cb(_data: dict[str, Any]) -> None:
        nonlocal called
        called = True

    ctx.event_broker.register_event_callback(cb, EventID.EVENT_STARTUP)
    ctx.event_broker.unregister_event_callback(cb, EventID.EVENT_STARTUP)

    await ctx.event_broker.trigger(ServerStartup())

    assert called is False


async def test_event_callback_unregister_missing_raises() -> None:
    """Unregistering an unknown callback raises RuntimeError."""

    async def cb(_data: dict[str, Any]) -> None:
        pass

    with pytest.raises(RuntimeError, match="Callback not registered in the system"):
        ctx.event_broker.unregister_event_callback(cb, EventID.EVENT_PILOT_ADD)


async def test_event_broker_instances_isolate_callbacks() -> None:
    """Separate EventBroker instances maintain independent callback registries."""
    broker_a = EventBroker()
    broker_b = EventBroker()
    calls: list[str] = []

    async def cb_a(_data: dict[str, Any]) -> None:
        calls.append("a")

    async def cb_b(_data: dict[str, Any]) -> None:
        calls.append("b")

    broker_a.register_event_callback(cb_a, EventID.EVENT_STARTUP)
    broker_b.register_event_callback(cb_b, EventID.EVENT_STARTUP)

    await broker_a.trigger(ServerStartup())
    assert calls == ["a"]

    await broker_b.trigger(ServerStartup())
    assert calls == ["a", "b"]


async def test_publish_drops_and_logs_when_subscriber_queue_full(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """publish drops overflow events and logs a warning without raising."""
    started = asyncio.Event()
    unblock = asyncio.Event()

    async def idle_subscriber() -> None:
        async for _ in ctx.event_broker.subscribe():
            started.set()
            await unblock.wait()

    task = asyncio.create_task(idle_subscriber(), eager_start=True)
    try:
        # First event wakes subscriber; next 1001 fill and overflow queue (maxsize=1000)
        with caplog.at_level(logging.WARNING):
            ctx.event_broker.publish(SystemHeartBeat())
            await asyncio.wait_for(started.wait(), timeout=1.0)
            for _ in range(1001):
                ctx.event_broker.publish(SystemHeartBeat())

        assert "Websocket client queue full." in caplog.text
    finally:
        unblock.set()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
