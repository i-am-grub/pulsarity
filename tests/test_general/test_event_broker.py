"""Tests for EventBroker pub/sub, concurrency, hardening, and slow subscribers."""

import asyncio
import functools
import logging
from typing import TYPE_CHECKING, Any, TypedDict

import pytest
from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.events.broker import (
    CallbackPriority,
    EventBroker,
    SlowSubscriberError,
)
from pulsarity._core.events.server import (
    PilotAdd,
    RaceStop,
    ServerEventData,
    ServerShutdown,
    ServerStartup,
    SystemHeartBeat,
    SystemPermissionUpdate,
    UIElementUpdate,
)
from pulsarity._core.permission import SystemPerms
from pulsarity._core.user_interface.elements import UIButtonField

if TYPE_CHECKING:
    from collections.abc import Iterable


async def _collect_events(count: int) -> list[ServerEventData]:
    """Subscribe to ctx.event_broker and collect a fixed number of events."""
    received: list[ServerEventData] = []
    async with ctx.event_broker.subscribe() as stream:
        async for message in stream:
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


async def test_event_callbacks_run_concurrently() -> None:
    """Registered callbacks for an event execute concurrently."""
    cb1_entered = asyncio.Event()
    cb2_entered = asyncio.Event()

    async def first_cb(_data: dict[str, Any]) -> None:
        cb1_entered.set()
        await cb2_entered.wait()

    async def second_cb(_data: dict[str, Any]) -> None:
        cb2_entered.set()
        await cb1_entered.wait()

    ctx.event_broker.register_event_callback(first_cb, EventID.EVENT_STARTUP)
    ctx.event_broker.register_event_callback(second_cb, EventID.EVENT_STARTUP)

    await ctx.event_broker.trigger(ServerStartup(), timeout=1.0)

    assert cb1_entered.is_set()
    assert cb2_entered.is_set()


async def test_event_callback_data_is_isolated_per_task() -> None:
    """Each callback gets an isolated dict unaffected by siblings or caller edits."""
    caller_kwargs: dict[str, Any] = {"tag": "initial"}
    observed_by_second: dict[str, Any] = {}
    first_done = asyncio.Event()

    async def mutating_cb(data: dict[str, Any]) -> None:
        data["tag"] = "mutated-by-first"
        data["extra"] = 123
        data["uuid"] = "tampered"
        first_done.set()

    async def observing_cb(data: dict[str, Any]) -> None:
        await first_done.wait()
        observed_by_second.update(data)

    ctx.event_broker.register_event_callback(
        mutating_cb, EventID.EVENT_STARTUP, default_kwargs=caller_kwargs
    )
    ctx.event_broker.register_event_callback(
        observing_cb, EventID.EVENT_STARTUP, default_kwargs=caller_kwargs
    )

    caller_kwargs["tag"] = "mutated-by-caller"
    evt = ServerStartup()
    await ctx.event_broker.trigger(evt)

    assert observed_by_second == {"tag": "initial", "uuid": evt.uuid}


async def test_event_callback_data_excludes_internal_fields_and_avoids_deepcopy() -> (
    None
):
    """Callback payloads exclude internals and pass rich objects without deepcopy."""
    received: list[dict[str, Any]] = []
    button = UIButtonField(text="Go", callback=lambda: None)
    evt = UIElementUpdate(ui_element=button, removed=True)

    async def inspect_cb(data: dict[str, Any]) -> None:
        received.append(data)

    ctx.event_broker.register_event_callback(
        inspect_cb, EventID.EVENT_UI_ELEMENT_UPDATE
    )
    await ctx.event_broker.trigger(evt)

    assert len(received) == 1
    assert received[0]["ui_element"] is button
    assert received[0]["removed"] is True
    assert received[0]["uuid"] == evt.uuid
    assert "_id" not in received[0]
    assert "_cached_message" not in received[0]


async def test_trigger_timeout_cancels_slow_callback_without_blocking_siblings(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """trigger cancels timed-out callbacks without blocking sibling callbacks."""
    never = asyncio.Event()
    fast_ran = False
    slow_cancelled = False

    async def hung_cb(_data: dict[str, Any]) -> None:
        nonlocal slow_cancelled
        try:
            await never.wait()
        except asyncio.CancelledError:
            slow_cancelled = True
            raise

    async def fast_cb(_data: dict[str, Any]) -> None:
        nonlocal fast_ran
        fast_ran = True

    ctx.event_broker.register_event_callback(hung_cb, EventID.EVENT_STARTUP)
    ctx.event_broker.register_event_callback(fast_cb, EventID.EVENT_STARTUP)

    with caplog.at_level(logging.WARNING):
        await ctx.event_broker.trigger(ServerStartup(), timeout=0.05)

    assert fast_ran is True
    assert slow_cancelled is True
    assert "Timed out running" in caplog.text


@pytest.mark.parametrize(
    ("bad_timeout", "exc_type"),
    [
        pytest.param(0, ValueError, id="zero"),
        pytest.param(-1.0, ValueError, id="negative"),
        pytest.param(float("nan"), ValueError, id="nan"),
        pytest.param(float("inf"), ValueError, id="inf"),
        pytest.param(True, TypeError, id="bool"),
        pytest.param("5", TypeError, id="str"),
    ],
)
async def test_trigger_rejects_invalid_timeout(
    bad_timeout: Any, exc_type: type[Exception]
) -> None:
    """trigger validates timeout as a positive finite number or None."""
    with pytest.raises(exc_type):
        await ctx.event_broker.trigger(ServerStartup(), timeout=bad_timeout)


async def test_trigger_and_trigger_background_with_no_callbacks() -> None:
    """trigger and trigger_background short-circuit cleanly when no callbacks exist."""
    evt = ServerStartup()
    async with ctx.event_broker.subscribe() as stream:
        await ctx.event_broker.trigger(evt)
        ctx.event_broker.trigger_background(evt)

        first = await asyncio.wait_for(anext(stream), timeout=1.0)
        second = await asyncio.wait_for(anext(stream), timeout=1.0)

    assert first is evt
    assert second is evt


async def test_trigger_background_runs_callbacks() -> None:
    """trigger_background dispatches registered callbacks asynchronously."""
    done = asyncio.Event()

    async def on_startup(_data: dict[str, Any]) -> None:
        done.set()

    ctx.event_broker.register_event_callback(on_startup, EventID.EVENT_STARTUP)
    ctx.event_broker.trigger_background(ServerStartup())

    await asyncio.wait_for(done.wait(), timeout=2.0)
    assert done.is_set()


async def test_callback_exceptions_and_internal_timeouts_do_not_block_siblings(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Exceptions and internal TimeoutErrors are logged without blocking siblings."""
    second_ran = False
    third_ran = False
    bg_done = asyncio.Event()

    async def failing_cb(_data: dict[str, Any]) -> None:
        msg = "boom"
        raise ValueError(msg)

    async def inner_timeout_cb(_data: dict[str, Any]) -> None:
        msg = "inner timeout"
        raise TimeoutError(msg)

    async def healthy_cb(_data: dict[str, Any]) -> None:
        nonlocal second_ran
        second_ran = True

    ctx.event_broker.register_event_callback(failing_cb, EventID.EVENT_STARTUP)
    ctx.event_broker.register_event_callback(inner_timeout_cb, EventID.EVENT_STARTUP)
    ctx.event_broker.register_event_callback(healthy_cb, EventID.EVENT_STARTUP)

    with caplog.at_level(logging.ERROR):
        await ctx.event_broker.trigger(ServerStartup())

    assert second_ran is True
    assert "Encountered error running" in caplog.text
    assert "Timed out running" not in caplog.text

    async def no_timeout_healthy_cb(_data: dict[str, Any]) -> None:
        nonlocal third_ran
        third_ran = True

    ctx.event_broker.register_event_callback(inner_timeout_cb, EventID.EVENT_SHUTDOWN)
    ctx.event_broker.register_event_callback(
        no_timeout_healthy_cb, EventID.EVENT_SHUTDOWN
    )

    caplog.clear()
    with caplog.at_level(logging.ERROR):
        await ctx.event_broker.trigger(ServerShutdown(), timeout=None)

    assert third_ran is True
    assert "Encountered error running" in caplog.text

    async def bg_signal(_data: dict[str, Any]) -> None:
        bg_done.set()

    ctx.event_broker.register_event_callback(inner_timeout_cb, EventID.EVENT_RACE_STOP)
    ctx.event_broker.register_event_callback(bg_signal, EventID.EVENT_RACE_STOP)
    ctx.event_broker.trigger_background(RaceStop())
    await asyncio.wait_for(bg_done.wait(), timeout=2.0)


async def test_trigger_propagates_external_cancellation() -> None:
    """Cancelling a trigger call propagates CancelledError instead of swallowing it."""
    entered = asyncio.Event()
    release = asyncio.Event()

    async def blocking_cb(_data: dict[str, Any]) -> None:
        entered.set()
        await release.wait()

    ctx.event_broker.register_event_callback(blocking_cb, EventID.EVENT_STARTUP)
    task = asyncio.create_task(ctx.event_broker.trigger(ServerStartup()))
    await asyncio.wait_for(entered.wait(), timeout=1.0)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


def test_register_event_callback_rejects_sync_callable() -> None:
    """register_event_callback raises TypeError for synchronous functions."""

    def sync_cb(_data: dict[str, Any]) -> None:
        pass

    with pytest.raises(TypeError, match="async coroutine functions"):
        ctx.event_broker.register_event_callback(sync_cb, EventID.EVENT_STARTUP)  # ty: ignore[invalid-argument-type]


def test_register_event_callback_rejects_duplicate() -> None:
    """Registering the same callback twice for the same event raises ValueError."""

    async def cb(_data: dict[str, Any]) -> None:
        pass

    ctx.event_broker.register_event_callback(cb, EventID.EVENT_STARTUP)

    with pytest.raises(ValueError, match="already registered"):
        ctx.event_broker.register_event_callback(cb, EventID.EVENT_STARTUP)

    # Same callback for a different event is allowed
    ctx.event_broker.register_event_callback(cb, EventID.EVENT_SHUTDOWN)


async def test_bound_method_and_partial_registration_and_unregistration() -> None:
    """Bound methods and partials can be registered and unregistered cleanly."""
    calls: list[str] = []

    class _Listener:
        async def on_event(self, _data: dict[str, Any]) -> None:
            calls.append("method")

    async def extra(tag: str, _data: dict[str, Any]) -> None:
        calls.append(tag)

    listener = _Listener()
    partial_cb = functools.partial(extra, "partial")

    ctx.event_broker.register_event_callback(listener.on_event, EventID.EVENT_STARTUP)
    ctx.event_broker.register_event_callback(partial_cb, EventID.EVENT_STARTUP)

    await ctx.event_broker.trigger(ServerStartup())
    assert sorted(calls) == ["method", "partial"]

    # Unregister bound method via a fresh attribute lookup
    ctx.event_broker.unregister_event_callback(listener.on_event, EventID.EVENT_STARTUP)
    calls.clear()
    await ctx.event_broker.trigger(ServerStartup())
    assert calls == ["partial"]

    # Unregister final remaining callback
    ctx.event_broker.unregister_event_callback(partial_cb, EventID.EVENT_STARTUP)
    calls.clear()
    await ctx.event_broker.trigger(ServerStartup())
    assert calls == []


def test_event_callback_unregister_missing_raises() -> None:
    """Unregistering an unknown callback raises RuntimeError."""

    async def cb(_data: dict[str, Any]) -> None:
        pass

    with pytest.raises(RuntimeError, match="Callback not registered in the system"):
        ctx.event_broker.unregister_event_callback(cb, EventID.EVENT_PILOT_ADD)

    async def registered(_data: dict[str, Any]) -> None:
        pass

    ctx.event_broker.register_event_callback(registered, EventID.EVENT_STARTUP)
    with pytest.raises(RuntimeError, match="Callback not registered in the system"):
        ctx.event_broker.unregister_event_callback(cb, EventID.EVENT_STARTUP)


@pytest.mark.parametrize(
    ("kwargs", "exc_type"),
    [
        pytest.param({"subscriber_queue_size": 0}, ValueError, id="queue-zero"),
        pytest.param({"subscriber_queue_size": -5}, ValueError, id="queue-negative"),
        pytest.param({"subscriber_queue_size": True}, TypeError, id="queue-bool"),
        pytest.param({"subscriber_queue_size": "10"}, TypeError, id="queue-str"),
        pytest.param({"max_consecutive_drops": 0}, ValueError, id="drops-zero"),
        pytest.param({"max_consecutive_drops": -1}, ValueError, id="drops-negative"),
        pytest.param({"max_consecutive_drops": False}, TypeError, id="drops-bool"),
    ],
)
def test_event_broker_validates_init_limits(
    kwargs: dict[str, Any], exc_type: type[Exception]
) -> None:
    """EventBroker validates positive integer limits on initialization."""
    with pytest.raises(exc_type):
        EventBroker(**kwargs)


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


async def test_publish_rate_limits_warning_and_logs_recovery(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """publish logs once on queue full, suppresses repeats, and logs recovery."""
    broker = EventBroker(subscriber_queue_size=2, max_consecutive_drops=5)

    async with broker.subscribe() as stream:
        with caplog.at_level(logging.WARNING):
            # Fill queue (2 items), then drop 3 events
            for _ in range(5):
                broker.publish(SystemHeartBeat())

            assert (
                caplog.text.count("Websocket client queue full; dropping events.") == 1
            )

            # Drain one item and publish again to trigger recovery
            await anext(stream)
            broker.publish(SystemHeartBeat())

        assert (
            "Websocket client queue recovered after dropping 3 event(s)." in caplog.text
        )


async def test_publish_disconnects_stalled_subscriber(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """publish disconnects a stalled subscriber after max_consecutive_drops."""
    broker = EventBroker(subscriber_queue_size=1, max_consecutive_drops=3)

    async with broker.subscribe() as stream:
        with caplog.at_level(logging.WARNING):
            # 1 queued + 3 consecutive drops triggers stall disconnection
            for _ in range(4):
                broker.publish(SystemHeartBeat())

        assert "Disconnected stalled websocket subscriber after 3 drops." in caplog.text

        with pytest.raises(SlowSubscriberError, match="fell too far behind"):
            await anext(stream)


async def test_subscribe_cleanup_on_early_exit() -> None:
    """Exiting the subscribe context manager removes the subscriber immediately."""
    broker = EventBroker(subscriber_queue_size=1, max_consecutive_drops=1)

    async with broker.subscribe() as stream:
        broker.publish(SystemHeartBeat())
        async for _ in stream:
            break

    # Subsequent publishes should not see the closed subscriber or raise/warn
    broker.publish(SystemHeartBeat())
    broker.publish(SystemHeartBeat())


async def test_subscribe_scopes_filters_unauthorized_events() -> None:
    """Subscribers with scopes only receive events authorized for those scopes."""
    broker = EventBroker()
    allowed_evt = SystemHeartBeat()
    pilot_evt = PilotAdd(pilot_id=1)
    restricted_btn = UIButtonField(
        text="Secret",
        callback=lambda: None,
        permission="custom.restricted",
    )
    restricted_ui_evt = UIElementUpdate(ui_element=restricted_btn)

    async with (
        broker.subscribe(scopes={SystemPerms.EVENTS_READ}) as filtered,
        broker.subscribe() as unfiltered,
    ):
        broker.publish(pilot_evt)
        broker.publish(restricted_ui_evt)
        broker.publish(allowed_evt)

        assert await asyncio.wait_for(anext(filtered), timeout=1.0) is allowed_evt

        received_all = [
            await asyncio.wait_for(anext(unfiltered), timeout=1.0) for _ in range(3)
        ]

    assert set(received_all) == {pilot_evt, restricted_ui_evt, allowed_evt}


async def test_unauthorized_events_do_not_fill_queue_or_disconnect_subscriber(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unauthorized events are skipped before enqueuing and do not stall subscribers."""
    broker = EventBroker(subscriber_queue_size=1, max_consecutive_drops=2)
    allowed_evt = SystemHeartBeat()

    async with broker.subscribe(scopes={SystemPerms.EVENTS_READ}) as stream:
        with caplog.at_level(logging.WARNING):
            for pilot_id in range(5):
                broker.publish(PilotAdd(pilot_id=pilot_id))

            broker.publish(allowed_evt)

        assert caplog.text == ""
        assert await asyncio.wait_for(anext(stream), timeout=1.0) is allowed_evt


async def test_critical_callbacks_complete_before_normal_callbacks_start() -> None:
    """CRITICAL callbacks finish completely before any NORMAL callback starts."""
    order: list[str] = []
    critical_gate = asyncio.Event()
    normal_done = asyncio.Event()

    async def normal_cb(_data: dict[str, Any]) -> None:
        order.append("normal")
        normal_done.set()

    async def critical_cb(_data: dict[str, Any]) -> None:
        order.append("critical-start")
        await critical_gate.wait()
        order.append("critical-end")

    # Register normal first to prove priority overrides registration order.
    ctx.event_broker.register_event_callback(
        normal_cb,
        EventID.EVENT_STARTUP,
        priority=CallbackPriority.NORMAL,
    )
    ctx.event_broker.register_event_callback(
        critical_cb,
        EventID.EVENT_STARTUP,
        priority=CallbackPriority.CRITICAL,
    )

    trigger_task = asyncio.create_task(ctx.event_broker.trigger(ServerStartup()))
    await asyncio.sleep(0)
    assert order == ["critical-start"]
    assert not normal_done.is_set()

    critical_gate.set()
    await asyncio.wait_for(trigger_task, timeout=1.0)
    assert order == ["critical-start", "critical-end", "normal"]

    # Verify the same strict barrier in trigger_background().
    order.clear()
    critical_gate.clear()
    normal_done.clear()

    ctx.event_broker.trigger_background(ServerStartup())
    assert order == ["critical-start"]
    await asyncio.sleep(0)
    assert order == ["critical-start"]
    assert not normal_done.is_set()

    critical_gate.set()
    await asyncio.wait_for(normal_done.wait(), timeout=1.0)
    assert order == ["critical-start", "critical-end", "normal"]


async def test_critical_and_normal_tiers_run_concurrently_within_tier() -> None:
    """Callbacks within the same priority tier execute concurrently."""
    crit_a = asyncio.Event()
    crit_b = asyncio.Event()
    norm_a = asyncio.Event()
    norm_b = asyncio.Event()

    async def critical_first(_data: dict[str, Any]) -> None:
        crit_a.set()
        await crit_b.wait()

    async def critical_second(_data: dict[str, Any]) -> None:
        crit_b.set()
        await crit_a.wait()

    async def normal_first(_data: dict[str, Any]) -> None:
        assert crit_a.is_set()
        assert crit_b.is_set()
        norm_a.set()
        await norm_b.wait()

    async def normal_second(_data: dict[str, Any]) -> None:
        assert crit_a.is_set()
        assert crit_b.is_set()
        norm_b.set()
        await norm_a.wait()

    ctx.event_broker.register_event_callback(
        critical_first, EventID.EVENT_STARTUP, priority=CallbackPriority.CRITICAL
    )
    ctx.event_broker.register_event_callback(
        critical_second, EventID.EVENT_STARTUP, priority=CallbackPriority.CRITICAL
    )
    ctx.event_broker.register_event_callback(
        normal_first, EventID.EVENT_STARTUP, priority=CallbackPriority.NORMAL
    )
    ctx.event_broker.register_event_callback(
        normal_second, EventID.EVENT_STARTUP, priority=CallbackPriority.NORMAL
    )

    await asyncio.wait_for(ctx.event_broker.trigger(ServerStartup()), timeout=1.0)

    assert crit_a.is_set()
    assert crit_b.is_set()
    assert norm_a.is_set()
    assert norm_b.is_set()


async def test_trigger_background_runs_critical_eagerly_and_defers_normal() -> None:
    """Non-suspending CRITICAL callbacks run immediately; NORMAL stays deferred."""
    ran: list[str] = []
    normal_done = asyncio.Event()

    async def critical_cb(_data: dict[str, Any]) -> None:
        ran.append("critical")

    async def normal_cb(_data: dict[str, Any]) -> None:
        ran.append("normal")
        normal_done.set()

    ctx.event_broker.register_event_callback(
        normal_cb, EventID.EVENT_STARTUP, priority=CallbackPriority.NORMAL
    )
    ctx.event_broker.register_event_callback(
        critical_cb, EventID.EVENT_STARTUP, priority=CallbackPriority.CRITICAL
    )

    ctx.event_broker.trigger_background(ServerStartup())

    # Eager dispatch runs CRITICAL synchronously before trigger_background returns,
    # while NORMAL remains deferred until the event loop ticks.
    assert ran == ["critical"]
    await asyncio.wait_for(normal_done.wait(), timeout=1.0)
    assert ran == ["critical", "normal"]


async def test_critical_callback_errors_do_not_block_siblings_or_normal(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Exceptions and internal TimeoutErrors in CRITICAL do not block NORMAL."""
    critical_sibling_ran = False
    normal_done = asyncio.Event()

    async def failing_critical(_data: dict[str, Any]) -> None:
        msg = "critical boom"
        raise ValueError(msg)

    async def timeout_critical(_data: dict[str, Any]) -> None:
        msg = "inner timeout"
        raise TimeoutError(msg)

    async def healthy_critical(_data: dict[str, Any]) -> None:
        nonlocal critical_sibling_ran
        critical_sibling_ran = True

    async def healthy_normal(_data: dict[str, Any]) -> None:
        normal_done.set()

    ctx.event_broker.register_event_callback(
        failing_critical, EventID.EVENT_STARTUP, priority=CallbackPriority.CRITICAL
    )
    ctx.event_broker.register_event_callback(
        timeout_critical, EventID.EVENT_STARTUP, priority=CallbackPriority.CRITICAL
    )
    ctx.event_broker.register_event_callback(
        healthy_critical, EventID.EVENT_STARTUP, priority=CallbackPriority.CRITICAL
    )
    ctx.event_broker.register_event_callback(
        healthy_normal, EventID.EVENT_STARTUP, priority=CallbackPriority.NORMAL
    )

    with caplog.at_level(logging.ERROR):
        ctx.event_broker.trigger_background(ServerStartup())
        await asyncio.wait_for(normal_done.wait(), timeout=1.0)

    assert critical_sibling_ran is True
    assert normal_done.is_set()
    assert "Encountered error running" in caplog.text
    assert "Timed out running" not in caplog.text


async def test_trigger_background_critical_timeout_unblocks_normal(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A hung CRITICAL callback times out in trigger_background and unblocks NORMAL."""
    broker = EventBroker(critical_timeout=0.05)
    never = asyncio.Event()
    critical_cancelled = False
    normal_done = asyncio.Event()

    async def hung_critical(_data: dict[str, Any]) -> None:
        nonlocal critical_cancelled
        try:
            await never.wait()
        except asyncio.CancelledError:
            critical_cancelled = True
            raise

    async def normal_cb(_data: dict[str, Any]) -> None:
        normal_done.set()

    broker.register_event_callback(
        hung_critical, EventID.EVENT_STARTUP, priority=CallbackPriority.CRITICAL
    )
    broker.register_event_callback(
        normal_cb, EventID.EVENT_STARTUP, priority=CallbackPriority.NORMAL
    )

    with caplog.at_level(logging.WARNING):
        broker.trigger_background(ServerStartup())
        await asyncio.wait_for(normal_done.wait(), timeout=1.0)

    assert critical_cancelled is True
    assert normal_done.is_set()
    assert "Timed out running" in caplog.text


async def test_trigger_respects_explicit_timeout_for_critical_tier() -> None:
    """trigger() uses its own timeout (including None) for CRITICAL callbacks."""
    broker = EventBroker(critical_timeout=0.01)
    release = asyncio.Event()
    critical_done = False

    async def slow_critical(_data: dict[str, Any]) -> None:
        nonlocal critical_done
        await release.wait()
        critical_done = True

    broker.register_event_callback(
        slow_critical, EventID.EVENT_STARTUP, priority=CallbackPriority.CRITICAL
    )

    task = asyncio.create_task(broker.trigger(ServerStartup(), timeout=None))
    # Yield long enough to exceed broker._critical_timeout (0.01s) without cancelling.
    await asyncio.sleep(0.03)
    assert not task.done()

    release.set()
    await asyncio.wait_for(task, timeout=1.0)
    assert critical_done is True


def test_register_priority_validation_and_duplicate_rejection() -> None:
    """register_event_callback validates priority and rejects cross-tier dupes."""

    async def cb(_data: dict[str, Any]) -> None:
        pass

    with pytest.raises(TypeError, match="CallbackPriority"):
        ctx.event_broker.register_event_callback(
            cb,
            EventID.EVENT_STARTUP,
            priority="critical",  # ty: ignore[invalid-argument-type]
        )

    ctx.event_broker.register_event_callback(
        cb, EventID.EVENT_STARTUP, priority=CallbackPriority.CRITICAL
    )

    with pytest.raises(ValueError, match="already registered"):
        ctx.event_broker.register_event_callback(
            cb, EventID.EVENT_STARTUP, priority=CallbackPriority.NORMAL
        )


async def test_unregister_critical_callback() -> None:
    """unregister_event_callback removes CRITICAL callbacks cleanly."""
    called = False

    async def critical_cb(_data: dict[str, Any]) -> None:
        nonlocal called
        called = True

    ctx.event_broker.register_event_callback(
        critical_cb, EventID.EVENT_STARTUP, priority=CallbackPriority.CRITICAL
    )
    ctx.event_broker.unregister_event_callback(critical_cb, EventID.EVENT_STARTUP)

    await ctx.event_broker.trigger(ServerStartup())
    assert called is False


@pytest.mark.parametrize(
    ("bad_timeout", "exc_type"),
    [
        pytest.param(0, ValueError, id="zero"),
        pytest.param(-1.0, ValueError, id="negative"),
        pytest.param(float("nan"), ValueError, id="nan"),
        pytest.param(float("inf"), ValueError, id="inf"),
        pytest.param(True, TypeError, id="bool"),
        pytest.param("1.0", TypeError, id="str"),
    ],
)
def test_event_broker_validates_critical_timeout(
    bad_timeout: Any, exc_type: type[Exception]
) -> None:
    """EventBroker validates critical_timeout as a positive finite number or None."""
    with pytest.raises(exc_type):
        EventBroker(critical_timeout=bad_timeout)
