"""Tests for RaceStateManager state transitions, timing, and event emission."""

import asyncio
import heapq
import itertools
import logging
import time
from typing import TYPE_CHECKING, Any

import pytest
import pytest_asyncio
from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.events import CallbackPriority
from pulsarity._core.race._state import (
    DEFAULT_START_WAKEUP_DRIFT_WARN_MS,
    RaceStateManager,
    RaceStatus,
    calculate_wakeup_drift_ms,
)
from pulsarity._core.race.ruleset import RulesetCustomFields, SafeRaceFormat

if TYPE_CHECKING:
    from collections.abc import Callable, Generator


class _FakeTimerHandle:
    """Minimal asyncio.TimerHandle stand-in for deterministic state tests."""

    def __init__(
        self,
        when: float,
        callback: Callable[..., Any],
        args: tuple[Any, ...],
    ) -> None:
        self._when = when
        self._callback = callback
        self._args = args
        self._cancelled = False

    def cancel(self) -> None:
        """Mark the scheduled callback as cancelled."""
        self._cancelled = True

    def cancelled(self) -> bool:
        """Return whether this timer handle has been cancelled."""
        return self._cancelled


class _FakeEventLoop:
    """Deterministic virtual clock delegating task/executor calls to asyncio."""

    def __init__(
        self, real_loop: asyncio.AbstractEventLoop, start: float = 100.0
    ) -> None:
        self._real_loop = real_loop
        self._now = start
        self._seq = itertools.count()
        self._timers: list[tuple[float, int, _FakeTimerHandle]] = []

    def time(self) -> float:
        """Return the current virtual monotonic time."""
        return self._now

    def call_at(
        self,
        when: float,
        callback: Callable[..., Any],
        *args: Any,
    ) -> _FakeTimerHandle:
        """Schedule ``callback`` to fire at virtual timestamp ``when``."""
        handle = _FakeTimerHandle(when, callback, args)
        heapq.heappush(self._timers, (when, next(self._seq), handle))
        return handle

    def call_later(
        self,
        delay: float,
        callback: Callable[..., Any],
        *args: Any,
    ) -> _FakeTimerHandle:
        """Schedule ``callback`` to fire after ``delay`` virtual seconds."""
        return self.call_at(self._now + delay, callback, *args)

    def create_task(self, coro: Any, **kwargs: Any) -> asyncio.Task[Any]:
        """Delegate background task creation to the real running event loop."""
        return self._real_loop.create_task(coro, **kwargs)

    def run_in_executor(
        self, executor: Any, func: Any, *args: Any
    ) -> asyncio.Future[Any]:
        """Delegate executor calls to the real running event loop."""
        return self._real_loop.run_in_executor(executor, func, *args)

    async def advance_by(self, seconds: float, *, wakeup_delay: float = 0.0) -> None:
        """Advance virtual time by ``seconds`` and fire all due timers in order."""
        target = self._now + seconds
        while self._timers and self._timers[0][0] <= target:
            when, _, handle = heapq.heappop(self._timers)
            if handle.cancelled():
                continue
            self._now = max(self._now, when + wakeup_delay)
            handle._callback(*handle._args)
        self._now = max(self._now, target)
        await asyncio.sleep(0)


@pytest_asyncio.fixture(name="fake_loop")
async def _fake_loop(monkeypatch: pytest.MonkeyPatch) -> _FakeEventLoop:
    """Install a deterministic virtual event loop clock on ``ctx.evt_loop``."""
    loop = _FakeEventLoop(asyncio.get_running_loop())
    monkeypatch.setattr(ctx, "evt_loop", loop)
    return loop


@pytest.fixture(name="state_manager")
def _state_manager() -> Generator[RaceStateManager]:
    """Provide a fresh RaceStateManager and ensure timers are stopped on teardown."""
    manager = RaceStateManager()
    yield manager
    if manager.status not in (RaceStatus.READY, RaceStatus.STOPPED):
        manager.stop_race()


def _make_format(
    *,
    stage_time_sec: int = 0,
    random_stage_delay: int = 0,
    unlimited_time: bool = False,
    race_time_sec: int = 1,
    overtime_sec: int = 1,
) -> SafeRaceFormat[RulesetCustomFields]:
    """Build an immutable SafeRaceFormat for state machine tests."""
    return SafeRaceFormat(
        stage_time_sec=stage_time_sec,
        random_stage_delay=random_stage_delay,
        unlimited_time=unlimited_time,
        race_time_sec=race_time_sec,
        overtime_sec=overtime_sec,
        fields=RulesetCustomFields(),
    )


def _event_waiter(event_id: EventID) -> asyncio.Event:
    """Register a callback on ctx.event_broker that sets an Event on emission."""
    flag = asyncio.Event()

    async def _set_flag(_data: object) -> None:
        flag.set()

    ctx.event_broker.register_event_callback(_set_flag, event_id)
    return flag


@pytest.mark.parametrize(
    ("status", "underway", "finished", "prerace", "preparation"),
    [
        pytest.param(RaceStatus.READY, False, False, True, False, id="ready"),
        pytest.param(RaceStatus.SCHEDULED, False, False, True, True, id="scheduled"),
        pytest.param(RaceStatus.STAGING, False, False, True, True, id="staging"),
        pytest.param(RaceStatus.RACING, True, False, False, False, id="racing"),
        pytest.param(RaceStatus.OVERTIME, True, True, False, False, id="overtime"),
        pytest.param(RaceStatus.PAUSED, False, False, False, False, id="paused"),
        pytest.param(RaceStatus.STOPPED, False, True, False, False, id="stopped"),
    ],
)
def test_race_status_group_properties(
    status: RaceStatus,
    underway: bool,
    finished: bool,
    prerace: bool,
    preparation: bool,
) -> None:
    """RaceStatus boolean grouping properties match every state's contract."""
    assert status.is_underway is underway
    assert status.is_finished is finished
    assert status.is_prerace is prerace
    assert status.is_preparation is preparation


def test_stop_race_while_ready_is_noop(state_manager: RaceStateManager) -> None:
    """Calling stop_race while READY leaves status READY."""
    assert state_manager.status is RaceStatus.READY
    state_manager.stop_race()
    assert state_manager.status is RaceStatus.READY


def test_schedule_race_in_past_raises_and_stays_ready(
    state_manager: RaceStateManager,
) -> None:
    """Scheduling a race with assigned_start in the past raises ValueError."""
    with pytest.raises(ValueError, match="past"):
        state_manager.schedule_race(
            _make_format(), assigned_start=time.monotonic() - 0.1
        )

    assert state_manager.status is RaceStatus.READY


def test_reset_before_stopped_raises(state_manager: RaceStateManager) -> None:
    """Calling reset when status is not STOPPED raises RuntimeError."""
    with pytest.raises(RuntimeError, match="race status is not stopped"):
        state_manager.reset()


async def test_limited_race_full_lifecycle_emits_events_and_resets(
    state_manager: RaceStateManager,
    fake_loop: _FakeEventLoop,
) -> None:
    """Limited schedule transitions from READY through OVERTIME to STOPPED."""
    staged = _event_waiter(EventID.EVENT_RACE_STAGE)
    started = _event_waiter(EventID.EVENT_RACE_START)
    finished = _event_waiter(EventID.EVENT_RACE_FINISH)
    stopped = _event_waiter(EventID.EVENT_RACE_STOP)

    state_manager.schedule_race(
        _make_format(stage_time_sec=1, race_time_sec=1, overtime_sec=1),
        assigned_start=fake_loop.time() + 0.02,
    )
    assert state_manager.status is RaceStatus.SCHEDULED

    await fake_loop.advance_by(0.02)
    await asyncio.wait_for(staged.wait(), timeout=1.0)
    assert state_manager.status is RaceStatus.STAGING

    await fake_loop.advance_by(1.0)
    await asyncio.wait_for(started.wait(), timeout=1.0)
    assert state_manager.status is RaceStatus.RACING
    assert state_manager.get_race_start_time() > 0.0

    await fake_loop.advance_by(1.0)
    await asyncio.wait_for(finished.wait(), timeout=1.0)
    assert state_manager.status is RaceStatus.OVERTIME
    assert state_manager.get_race_finish_time() >= state_manager.get_race_start_time()

    await fake_loop.advance_by(1.0)
    await asyncio.wait_for(stopped.wait(), timeout=1.0)
    assert state_manager.status is RaceStatus.STOPPED
    assert state_manager.get_race_stop_time() >= state_manager.get_race_finish_time()

    state_manager.reset()
    assert state_manager.status is RaceStatus.READY


async def test_limited_race_without_overtime_stops_directly_after_race_time(
    state_manager: RaceStateManager,
    fake_loop: _FakeEventLoop,
) -> None:
    """With overtime_sec=0, the race transitions from RACING directly to STOPPED."""
    started = _event_waiter(EventID.EVENT_RACE_START)
    stopped = _event_waiter(EventID.EVENT_RACE_STOP)

    state_manager.schedule_race(
        _make_format(stage_time_sec=0, race_time_sec=1, overtime_sec=0),
        assigned_start=fake_loop.time() + 0.01,
    )

    await fake_loop.advance_by(0.01)
    await asyncio.wait_for(started.wait(), timeout=1.0)
    assert state_manager.status is RaceStatus.RACING

    await fake_loop.advance_by(1.0)
    await asyncio.wait_for(stopped.wait(), timeout=1.0)
    assert state_manager.status is RaceStatus.STOPPED


async def test_unlimited_race_stays_racing_until_stopped(
    state_manager: RaceStateManager,
) -> None:
    """Unlimited-time schedule remains RACING without auto-stopping."""
    started = _event_waiter(EventID.EVENT_RACE_START)
    stopped = _event_waiter(EventID.EVENT_RACE_STOP)

    state_manager.schedule_race(
        _make_format(stage_time_sec=0, unlimited_time=True, race_time_sec=0),
        assigned_start=time.monotonic() + 0.01,
    )

    await asyncio.wait_for(started.wait(), timeout=2.0)
    assert state_manager.status is RaceStatus.RACING
    assert not stopped.is_set()

    state_manager.stop_race()
    assert state_manager.status is RaceStatus.STOPPED


async def test_unlimited_overtime_enters_overtime_and_survives_pause_resume(
    state_manager: RaceStateManager,
) -> None:
    """overtime_sec < 0 stays in OVERTIME indefinitely, including after pause/resume."""
    finished = _event_waiter(EventID.EVENT_RACE_FINISH)
    stopped = _event_waiter(EventID.EVENT_RACE_STOP)
    paused = _event_waiter(EventID.EVENT_RACE_PAUSE)
    resumed = _event_waiter(EventID.EVENT_RACE_RESUME)

    state_manager.schedule_race(
        _make_format(stage_time_sec=0, race_time_sec=0, overtime_sec=-1),
        assigned_start=time.monotonic() + 0.01,
    )

    await asyncio.wait_for(finished.wait(), timeout=2.0)
    assert state_manager.status is RaceStatus.OVERTIME
    assert not stopped.is_set()

    state_manager.pause_race()
    await asyncio.wait_for(paused.wait(), timeout=1.0)
    assert state_manager.status is RaceStatus.PAUSED

    state_manager.resume_race()
    await asyncio.wait_for(resumed.wait(), timeout=1.0)
    assert state_manager.status is RaceStatus.OVERTIME
    assert not stopped.is_set()

    state_manager.stop_race()
    assert state_manager.status is RaceStatus.STOPPED


@pytest.mark.parametrize(
    ("target_event", "stage_sec", "race_sec", "expected_after_stop"),
    [
        pytest.param(None, 1, 1, RaceStatus.READY, id="stop-from-scheduled"),
        pytest.param(
            EventID.EVENT_RACE_STAGE, 1, 1, RaceStatus.READY, id="stop-from-staging"
        ),
        pytest.param(
            EventID.EVENT_RACE_START, 0, 1, RaceStatus.STOPPED, id="stop-from-racing"
        ),
        pytest.param(
            EventID.EVENT_RACE_FINISH,
            0,
            0,
            RaceStatus.STOPPED,
            id="stop-from-overtime",
        ),
    ],
)
async def test_stop_race_from_each_active_state(
    state_manager: RaceStateManager,
    target_event: EventID | None,
    stage_sec: int,
    race_sec: int,
    expected_after_stop: RaceStatus,
) -> None:
    """Stopping in preparation returns to READY; stopping underway enters STOPPED."""
    waiter = _event_waiter(target_event) if target_event is not None else None
    state_manager.schedule_race(
        _make_format(stage_time_sec=stage_sec, race_time_sec=race_sec, overtime_sec=2),
        assigned_start=time.monotonic() + 0.05,
    )
    if waiter is not None:
        await asyncio.wait_for(waiter.wait(), timeout=2.0)

    state_manager.stop_race()

    assert state_manager.status is expected_after_stop


@pytest.mark.parametrize(
    ("unlimited_time", "target_event", "race_sec", "expected_resumed_status"),
    [
        pytest.param(
            False,
            EventID.EVENT_RACE_START,
            2,
            RaceStatus.RACING,
            id="limited-racing",
        ),
        pytest.param(
            False,
            EventID.EVENT_RACE_FINISH,
            0,
            RaceStatus.OVERTIME,
            id="limited-overtime",
        ),
        pytest.param(
            True,
            EventID.EVENT_RACE_START,
            2,
            RaceStatus.RACING,
            id="unlimited-racing",
        ),
    ],
)
async def test_pause_freezes_time_and_resume_restores_status(
    state_manager: RaceStateManager,
    unlimited_time: bool,
    target_event: EventID,
    race_sec: int,
    expected_resumed_status: RaceStatus,
) -> None:
    """Pausing freezes race time; resuming restores underway status and clock."""
    waiter = _event_waiter(target_event)
    state_manager.schedule_race(
        _make_format(
            stage_time_sec=0,
            unlimited_time=unlimited_time,
            race_time_sec=race_sec,
            overtime_sec=2,
        ),
        assigned_start=time.monotonic() + 0.01,
    )
    await asyncio.wait_for(waiter.wait(), timeout=2.0)

    state_manager.pause_race()
    assert state_manager.status is RaceStatus.PAUSED
    paused_time = state_manager.get_race_time()
    assert paused_time >= 0.0
    assert state_manager.get_race_time() == paused_time

    state_manager.resume_race()
    assert state_manager.status is expected_resumed_status
    assert state_manager.get_race_time() >= paused_time


@pytest.mark.parametrize(
    ("target_event", "race_sec"),
    [
        pytest.param(EventID.EVENT_RACE_START, 2, id="paused-from-racing"),
        pytest.param(EventID.EVENT_RACE_FINISH, 0, id="paused-from-overtime"),
    ],
)
async def test_stop_after_pause_enters_stopped(
    state_manager: RaceStateManager,
    target_event: EventID,
    race_sec: int,
) -> None:
    """Stopping a paused race transitions cleanly to STOPPED and freezes time."""
    waiter = _event_waiter(target_event)
    state_manager.schedule_race(
        _make_format(stage_time_sec=0, race_time_sec=race_sec, overtime_sec=2),
        assigned_start=time.monotonic() + 0.01,
    )
    await asyncio.wait_for(waiter.wait(), timeout=2.0)

    state_manager.pause_race()
    paused_time = state_manager.get_race_time()
    state_manager.stop_race()

    assert state_manager.status is RaceStatus.STOPPED
    assert state_manager.get_race_time() == paused_time


async def test_pause_noop_and_resume_error_in_non_paused_states(
    state_manager: RaceStateManager,
    fake_loop: _FakeEventLoop,
) -> None:
    """pause_race is a no-op outside underway states and resume_race raises."""
    staged = _event_waiter(EventID.EVENT_RACE_STAGE)
    started = _event_waiter(EventID.EVENT_RACE_START)

    # SCHEDULED
    state_manager.schedule_race(
        _make_format(stage_time_sec=1, race_time_sec=2, overtime_sec=1),
        assigned_start=fake_loop.time() + 0.05,
    )
    state_manager.pause_race()
    assert state_manager.status is RaceStatus.SCHEDULED
    with pytest.raises(RuntimeError, match="not paused"):
        state_manager.resume_race()

    # STAGING
    await fake_loop.advance_by(0.05)
    await asyncio.wait_for(staged.wait(), timeout=1.0)
    state_manager.pause_race()
    assert state_manager.status is RaceStatus.STAGING
    with pytest.raises(RuntimeError, match="not paused"):
        state_manager.resume_race()

    # RACING
    await fake_loop.advance_by(1.0)
    await asyncio.wait_for(started.wait(), timeout=1.0)
    with pytest.raises(RuntimeError, match="not paused"):
        state_manager.resume_race()

    # STOPPED
    state_manager.stop_race()
    state_manager.pause_race()
    assert state_manager.status is RaceStatus.STOPPED
    with pytest.raises(RuntimeError, match="not paused"):
        state_manager.resume_race()


async def test_get_race_start_time_raises_before_racing_and_returns_timestamp(
    state_manager: RaceStateManager,
    fake_loop: _FakeEventLoop,
) -> None:
    """get_race_start_time raises before RACING and returns a timestamp in RACING."""
    staged = _event_waiter(EventID.EVENT_RACE_STAGE)
    started = _event_waiter(EventID.EVENT_RACE_START)

    state_manager.schedule_race(
        _make_format(stage_time_sec=1, unlimited_time=True),
        assigned_start=fake_loop.time() + 0.05,
    )
    assert state_manager.get_race_time() == 0.0
    with pytest.raises(RuntimeError, match="Race not underway"):
        state_manager.get_race_start_time()

    await fake_loop.advance_by(0.05)
    await asyncio.wait_for(staged.wait(), timeout=1.0)
    assert state_manager.get_race_time() == 0.0
    with pytest.raises(RuntimeError, match="Race not underway"):
        state_manager.get_race_start_time()

    await fake_loop.advance_by(1.0)
    await asyncio.wait_for(started.wait(), timeout=1.0)
    assert state_manager.get_race_start_time() > 0.0
    assert state_manager.get_race_time() >= 0.0


def _register_state_probe(
    event_id: EventID,
    priority: CallbackPriority,
    reader: Callable[[], tuple[RaceStatus, float]],
    observed: dict[str, tuple[RaceStatus, float]],
    key: str,
) -> asyncio.Event:
    """Register a callback that records ``reader()`` and sets an Event."""
    done = asyncio.Event()

    async def _probe(_data: object) -> None:
        observed[key] = reader()
        done.set()

    ctx.event_broker.register_event_callback(_probe, event_id, priority=priority)
    return done


@pytest.mark.parametrize(
    "priority",
    [
        pytest.param(CallbackPriority.CRITICAL, id="critical"),
        pytest.param(CallbackPriority.NORMAL, id="normal"),
    ],
)
async def test_lifecycle_callbacks_observe_post_transition_state_and_timestamps(
    state_manager: RaceStateManager,
    fake_loop: _FakeEventLoop,
    priority: CallbackPriority,
) -> None:
    """Both CRITICAL and NORMAL callbacks observe committed state and timestamps."""
    observed: dict[str, tuple[RaceStatus, float]] = {}
    stage_done = _register_state_probe(
        EventID.EVENT_RACE_STAGE,
        priority,
        lambda: (state_manager.status, state_manager.get_race_time()),
        observed,
        "stage",
    )
    start_done = _register_state_probe(
        EventID.EVENT_RACE_START,
        priority,
        lambda: (state_manager.status, state_manager.get_race_start_time()),
        observed,
        "start",
    )
    finish_done = _register_state_probe(
        EventID.EVENT_RACE_FINISH,
        priority,
        lambda: (state_manager.status, state_manager.get_race_finish_time()),
        observed,
        "finish",
    )
    stop_done = _register_state_probe(
        EventID.EVENT_RACE_STOP,
        priority,
        lambda: (state_manager.status, state_manager.get_race_stop_time()),
        observed,
        "stop",
    )
    pause_done = _register_state_probe(
        EventID.EVENT_RACE_PAUSE,
        priority,
        lambda: (state_manager.status, state_manager.get_race_time()),
        observed,
        "pause",
    )
    resume_done = _register_state_probe(
        EventID.EVENT_RACE_RESUME,
        priority,
        lambda: (state_manager.status, state_manager.get_race_time()),
        observed,
        "resume",
    )

    state_manager.schedule_race(
        _make_format(stage_time_sec=1, race_time_sec=2, overtime_sec=1),
        assigned_start=fake_loop.time() + 0.05,
    )

    await fake_loop.advance_by(0.05)
    await asyncio.wait_for(stage_done.wait(), timeout=1.0)
    assert observed["stage"] == (RaceStatus.STAGING, 0.0)

    await fake_loop.advance_by(1.0)
    await asyncio.wait_for(start_done.wait(), timeout=1.0)
    assert observed["start"][0] is RaceStatus.RACING
    assert observed["start"][1] > 0.0

    state_manager.pause_race()
    await asyncio.wait_for(pause_done.wait(), timeout=1.0)
    assert observed["pause"][0] is RaceStatus.PAUSED

    state_manager.resume_race()
    await asyncio.wait_for(resume_done.wait(), timeout=1.0)
    assert observed["resume"][0] is RaceStatus.RACING

    await fake_loop.advance_by(2.0)
    await asyncio.wait_for(finish_done.wait(), timeout=1.0)
    assert observed["finish"][0] is RaceStatus.OVERTIME
    assert observed["finish"][1] >= observed["start"][1]

    await fake_loop.advance_by(1.0)
    await asyncio.wait_for(stop_done.wait(), timeout=1.0)
    assert observed["stop"][0] is RaceStatus.STOPPED
    assert observed["stop"][1] >= observed["finish"][1]


@pytest.mark.parametrize(
    "priority",
    [
        pytest.param(CallbackPriority.CRITICAL, id="critical"),
        pytest.param(CallbackPriority.NORMAL, id="normal"),
    ],
)
async def test_finish_without_overtime_callbacks_observe_stopped_and_finish_time(
    state_manager: RaceStateManager,
    fake_loop: _FakeEventLoop,
    priority: CallbackPriority,
) -> None:
    """When overtime_sec=0, EVENT_RACE_FINISH callbacks see STOPPED and finish time."""
    finish_state: tuple[RaceStatus, float] | None = None
    stop_state: tuple[RaceStatus, float] | None = None
    finish_done = asyncio.Event()
    stop_done = asyncio.Event()

    async def on_finish(_data: object) -> None:
        nonlocal finish_state
        finish_state = (state_manager.status, state_manager.get_race_finish_time())
        finish_done.set()

    async def on_stop(_data: object) -> None:
        nonlocal stop_state
        stop_state = (state_manager.status, state_manager.get_race_stop_time())
        stop_done.set()

    ctx.event_broker.register_event_callback(
        on_finish, EventID.EVENT_RACE_FINISH, priority=priority
    )
    ctx.event_broker.register_event_callback(
        on_stop, EventID.EVENT_RACE_STOP, priority=priority
    )

    state_manager.schedule_race(
        _make_format(stage_time_sec=0, race_time_sec=1, overtime_sec=0),
        assigned_start=fake_loop.time() + 0.01,
    )

    await fake_loop.advance_by(1.01)
    await asyncio.wait_for(finish_done.wait(), timeout=1.0)
    await asyncio.wait_for(stop_done.wait(), timeout=1.0)

    assert finish_state is not None
    assert finish_state[0] is RaceStatus.STOPPED
    assert finish_state[0].is_finished is True
    assert finish_state[1] >= state_manager.get_race_start_time()
    assert stop_state is not None
    assert stop_state[0] is RaceStatus.STOPPED


@pytest.mark.parametrize(
    ("trigger_from", "expected_finish_fired"),
    [
        pytest.param("racing", True, id="stop-from-racing"),
        pytest.param("overtime", False, id="stop-from-overtime"),
        pytest.param("paused-racing", True, id="stop-from-paused-racing"),
    ],
)
async def test_manual_stop_race_callbacks_observe_stopped_status(
    state_manager: RaceStateManager,
    fake_loop: _FakeEventLoop,
    trigger_from: str,
    expected_finish_fired: bool,
) -> None:
    """Manual stop_race() commits STOPPED before dispatching finish/stop events."""
    observed: list[tuple[str, RaceStatus]] = []
    stop_done = asyncio.Event()

    async def on_finish(_data: object) -> None:
        observed.append(("finish", state_manager.status))

    async def on_stop(_data: object) -> None:
        observed.append(("stop", state_manager.status))
        stop_done.set()

    state_manager.schedule_race(
        _make_format(stage_time_sec=0, race_time_sec=2, overtime_sec=2),
        assigned_start=fake_loop.time() + 0.01,
    )
    await fake_loop.advance_by(0.01)

    if trigger_from == "overtime":
        await fake_loop.advance_by(2.0)
    elif trigger_from == "paused-racing":
        state_manager.pause_race()

    # Register after reaching the target state so earlier transitions do not fire these.
    ctx.event_broker.register_event_callback(
        on_finish, EventID.EVENT_RACE_FINISH, priority=CallbackPriority.CRITICAL
    )
    ctx.event_broker.register_event_callback(
        on_stop, EventID.EVENT_RACE_STOP, priority=CallbackPriority.CRITICAL
    )

    state_manager.stop_race()
    await asyncio.wait_for(stop_done.wait(), timeout=1.0)

    expected = [("stop", RaceStatus.STOPPED)]
    if expected_finish_fired:
        expected.insert(0, ("finish", RaceStatus.STOPPED))
    assert observed == expected


async def test_reentrant_critical_callback_can_stop_from_stage_and_start(
    state_manager: RaceStateManager,
    fake_loop: _FakeEventLoop,
) -> None:
    """CRITICAL callbacks can call stop_race() re-entrantly and cancel timers."""
    started = False

    async def stop_on_stage(_data: object) -> None:
        state_manager.stop_race()

    async def mark_start(_data: object) -> None:
        nonlocal started
        started = True

    ctx.event_broker.register_event_callback(
        stop_on_stage, EventID.EVENT_RACE_STAGE, priority=CallbackPriority.CRITICAL
    )
    ctx.event_broker.register_event_callback(
        mark_start, EventID.EVENT_RACE_START, priority=CallbackPriority.CRITICAL
    )

    state_manager.schedule_race(
        _make_format(stage_time_sec=1, race_time_sec=2, overtime_sec=1),
        assigned_start=fake_loop.time() + 0.05,
    )
    await fake_loop.advance_by(0.05)
    assert state_manager.status is RaceStatus.READY

    # Advancing past stage_time_sec must not fire _start (timer was cancelled).
    await fake_loop.advance_by(2.0)
    assert state_manager.status is RaceStatus.READY
    assert started is False

    # Now test re-entrant stop_race() inside EVENT_RACE_START.
    ctx.event_broker.unregister_event_callback(stop_on_stage, EventID.EVENT_RACE_STAGE)
    finished = False

    async def stop_on_start(_data: object) -> None:
        assert state_manager.status is RaceStatus.RACING
        state_manager.stop_race()

    async def mark_finish(_data: object) -> None:
        nonlocal finished
        finished = True

    ctx.event_broker.register_event_callback(
        stop_on_start, EventID.EVENT_RACE_START, priority=CallbackPriority.CRITICAL
    )
    ctx.event_broker.register_event_callback(
        mark_finish, EventID.EVENT_RACE_FINISH, priority=CallbackPriority.CRITICAL
    )

    state_manager.schedule_race(
        _make_format(stage_time_sec=0, race_time_sec=1, overtime_sec=1),
        assigned_start=fake_loop.time() + 0.01,
    )
    await fake_loop.advance_by(0.01)
    assert state_manager.status is RaceStatus.STOPPED
    assert finished is True

    # Advancing past race_time_sec must not fire _finish again.
    finished = False
    await fake_loop.advance_by(2.0)
    assert finished is False


async def test_stage_emits_timing_payload_and_stop_during_preparation_emits_race_stop(
    state_manager: RaceStateManager,
    fake_loop: _FakeEventLoop,
) -> None:
    """_stage emits RaceStageData timing and stop_race emits RaceStop in preparation."""
    stage_payloads: list[dict[str, Any]] = []
    stage_done = asyncio.Event()
    stop_count = 0
    stop_done = asyncio.Event()

    async def on_stage(data: dict[str, Any]) -> None:
        stage_payloads.append(data)
        stage_done.set()

    async def on_stop(_data: object) -> None:
        nonlocal stop_count
        stop_count += 1
        stop_done.set()

    ctx.event_broker.register_event_callback(on_stage, EventID.EVENT_RACE_STAGE)
    ctx.event_broker.register_event_callback(on_stop, EventID.EVENT_RACE_STOP)

    # Stop from SCHEDULED emits RaceStop and returns to READY
    assigned = fake_loop.time() + 1.0
    state_manager.schedule_race(
        _make_format(stage_time_sec=3, random_stage_delay=0),
        assigned_start=assigned,
    )
    state_manager.stop_race()
    await asyncio.wait_for(stop_done.wait(), timeout=1.0)
    assert state_manager.status is RaceStatus.READY
    assert stop_count == 1

    # Stage with random delay emits exact RaceStage timing fields
    stop_done.clear()
    assigned_stage = fake_loop.time() + 0.5
    state_manager.schedule_race(
        _make_format(stage_time_sec=4, random_stage_delay=500),
        assigned_start=assigned_stage,
    )
    await fake_loop.advance_by(0.5)
    await asyncio.wait_for(stage_done.wait(), timeout=1.0)

    assert len(stage_payloads) == 1
    payload = stage_payloads[0]
    assert payload["stage_start_ms"] == pytest.approx(assigned_stage * 1000.0)
    assert payload["stage_time_sec"] == 4
    assert payload["random_stage_delay_ms"] == 500
    assert (
        assigned_stage * 1000.0 + 4000.0
        <= payload["target_start_ms"]
        <= assigned_stage * 1000.0 + 4500.0
    )

    # Stop from STAGING emits RaceStop and returns to READY
    state_manager.stop_race()
    await asyncio.wait_for(stop_done.wait(), timeout=1.0)
    assert state_manager.status is RaceStatus.READY
    assert stop_count == 2


@pytest.mark.parametrize(
    ("scheduled", "actual", "expected_ms"),
    [
        pytest.param(100.0, 100.0, 0.0, id="zero-drift"),
        pytest.param(100.0, 100.0045, 4.5, id="positive-drift"),
        pytest.param(100.0, 99.999, -1.0, id="negative-drift"),
        pytest.param(100.0, 100.00025, 0.25, id="sub-millisecond"),
    ],
)
def test_calculate_wakeup_drift_ms(
    scheduled: float, actual: float, expected_ms: float
) -> None:
    """calculate_wakeup_drift_ms returns signed drift in milliseconds."""
    assert calculate_wakeup_drift_ms(scheduled, actual) == pytest.approx(expected_ms)


@pytest.mark.parametrize(
    ("threshold", "expected"),
    [
        pytest.param(0, 0.0, id="zero-int"),
        pytest.param(0.0, 0.0, id="zero-float"),
        pytest.param(5, 5.0, id="int-coerced"),
        pytest.param(12.5, 12.5, id="positive-float"),
    ],
)
def test_state_manager_accepts_valid_wakeup_drift_threshold(
    threshold: float, expected: float
) -> None:
    """RaceStateManager normalizes valid drift warning thresholds to float."""
    manager = RaceStateManager(wakeup_drift_warn_ms=threshold)
    assert manager.wakeup_drift_warn_ms == expected
    assert isinstance(manager.wakeup_drift_warn_ms, float)
    assert manager.last_start_wakeup_drift_ms is None


@pytest.mark.parametrize(
    ("bad_threshold", "exc_type"),
    [
        pytest.param(True, TypeError, id="bool"),
        pytest.param("10", TypeError, id="string"),
        pytest.param(-0.1, ValueError, id="negative"),
        pytest.param(float("nan"), ValueError, id="nan"),
        pytest.param(float("inf"), ValueError, id="inf"),
    ],
)
def test_state_manager_rejects_invalid_wakeup_drift_threshold(
    bad_threshold: Any, exc_type: type[Exception]
) -> None:
    """RaceStateManager rejects invalid drift warning thresholds."""
    with pytest.raises(exc_type):
        RaceStateManager(wakeup_drift_warn_ms=bad_threshold)


@pytest.mark.parametrize(
    ("wakeup_delay_sec", "threshold_ms", "expect_warning"),
    [
        pytest.param(0.0, DEFAULT_START_WAKEUP_DRIFT_WARN_MS, False, id="zero-drift"),
        pytest.param(0.0045, DEFAULT_START_WAKEUP_DRIFT_WARN_MS, False, id="below"),
        pytest.param(0.0078125, 7.8125, False, id="exact"),
        pytest.param(0.01525, DEFAULT_START_WAKEUP_DRIFT_WARN_MS, True, id="above"),
        pytest.param(0.0025, 2.0, True, id="custom-threshold-exceeded"),
    ],
)
async def test_start_wakeup_drift_telemetry_and_warning_threshold(
    fake_loop: _FakeEventLoop,
    caplog: pytest.LogCaptureFixture,
    wakeup_delay_sec: float,
    threshold_ms: float,
    expect_warning: bool,
) -> None:
    """Log wakeup drift at INFO and warn only when threshold is exceeded."""
    manager = RaceStateManager(wakeup_drift_warn_ms=threshold_ms)
    started = _event_waiter(EventID.EVENT_RACE_START)

    manager.schedule_race(
        _make_format(stage_time_sec=1, unlimited_time=True),
        assigned_start=fake_loop.time() + 0.05,
    )
    await fake_loop.advance_by(0.05)

    with caplog.at_level(logging.INFO, logger="pulsarity._core.race._state"):
        await fake_loop.advance_by(
            1.0 + wakeup_delay_sec, wakeup_delay=wakeup_delay_sec
        )
        await asyncio.wait_for(started.wait(), timeout=1.0)

    expected_drift_ms = wakeup_delay_sec * 1000.0
    assert manager.status is RaceStatus.RACING
    assert manager.last_start_wakeup_drift_ms == pytest.approx(expected_drift_ms)

    info_messages = [
        r.getMessage() for r in caplog.records if r.levelno == logging.INFO
    ]
    warn_messages = [
        r.getMessage() for r in caplog.records if r.levelno == logging.WARNING
    ]

    assert any(
        f"wakeup drift: {expected_drift_ms:.3f} ms" in msg for msg in info_messages
    )

    if expect_warning:
        assert len(warn_messages) == 1
        assert f"{expected_drift_ms:.3f} ms" in warn_messages[0]
        assert f"{threshold_ms:.3f} ms" in warn_messages[0]
    else:
        assert warn_messages == []

    manager.stop_race()
    manager.reset()
    assert manager.last_start_wakeup_drift_ms is None
