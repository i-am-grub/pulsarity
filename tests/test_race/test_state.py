"""Tests for RaceStateManager state transitions, timing, and event emission."""

import asyncio
import heapq
import itertools
import time
from typing import TYPE_CHECKING, Any

import pytest
import pytest_asyncio
from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.race._state import RaceStateManager, RaceStatus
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

    async def advance_by(self, seconds: float) -> None:
        """Advance virtual time by ``seconds`` and fire all due timers in order."""
        target = self._now + seconds
        while self._timers and self._timers[0][0] <= target:
            when, _, handle = heapq.heappop(self._timers)
            if handle.cancelled():
                continue
            self._now = max(self._now, when)
            handle._callback(*handle._args)
        self._now = target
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
