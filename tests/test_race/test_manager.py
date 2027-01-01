"""Tests for RaceManager lifecycle, recording, persistence, and signal sorting."""

import asyncio
import time
from typing import TYPE_CHECKING

import pytest
from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.database import (
    Heat,
    Lap,
    Pilot,
    RaceFormat,
    Round,
    SignalHistory,
    Slot,
)
from pulsarity._core.race._state import RaceStatus
from pulsarity._core.race.manager import (
    RaceManager,
    _SignalHistory,
    _SignalHistoryTuple,
    _sort_history,
)
from pulsarity._core.timing_interface.timer_interface import FullLapData, FullSignalData
from pulsarity._native.rulesets.most_progress import MostProgressRuleset

if TYPE_CHECKING:
    from collections.abc import Sequence


async def _create_unlimited_format(name: str = "quick-format") -> RaceFormat:
    """Create and prefetch an unlimited-time RaceFormat using most_progress."""
    ctx.ruleset_registry.register(MostProgressRuleset)
    race_format = await RaceFormat.create(
        name=name,
        stage_time_sec=0,
        random_stage_delay=0,
        unlimited_time=True,
        race_time_sec=10,
        overtime_sec=0,
        ruleset_id="most_progress",
    )
    await race_format.fetch_related("ruleset_fields")
    return race_format


def _event_waiter(event_id: EventID) -> asyncio.Event:
    """Register a one-shot callback on ctx.event_broker that sets an Event."""
    flag = asyncio.Event()

    async def _set_flag(_data: object) -> None:
        flag.set()

    ctx.event_broker.register_event_callback(_set_flag, event_id)
    return flag


@pytest.mark.parametrize(
    ("millis", "values", "expected"),
    [
        pytest.param(
            [100],
            [1.5],
            _SignalHistoryTuple((100,), (1.5,)),
            id="single-sample",
        ),
        pytest.param(
            [100, 200, 300],
            [1.0, 2.0, 3.0],
            _SignalHistoryTuple((100, 200, 300), (1.0, 2.0, 3.0)),
            id="already-sorted",
        ),
        pytest.param(
            [300, 100, 200],
            [3.0, 1.0, 2.0],
            _SignalHistoryTuple((100, 200, 300), (1.0, 2.0, 3.0)),
            id="unsorted",
        ),
        pytest.param(
            [200, 100, 200],
            [5.0, 1.0, 2.0],
            _SignalHistoryTuple((100, 200, 200), (1.0, 2.0, 5.0)),
            id="duplicate-timestamps",
        ),
    ],
)
def test_sort_history(
    millis: Sequence[int],
    values: Sequence[float],
    expected: _SignalHistoryTuple,
) -> None:
    """_sort_history sorts signal timestamps and pairs values."""
    history = _SignalHistory(list(millis), list(values))
    assert _sort_history(history) == expected


def test_sort_history_rejects_mismatched_lengths() -> None:
    """_sort_history raises ValueError when millis and value lengths differ."""
    history = _SignalHistory([100, 200], [1.0])

    with pytest.raises(ValueError, match="argument 2 is shorter"):
        _sort_history(history)


def test_race_manager_initial_state_and_time_accessor_errors() -> None:
    """Fresh RaceManager is READY with zero time and raises on unset timestamps."""
    manager = RaceManager()

    assert manager.status is RaceStatus.READY
    assert manager.get_race_time() == 0.0

    with pytest.raises(RuntimeError, match="Race not underway"):
        manager.get_race_start_time()
    with pytest.raises(RuntimeError, match="Race not finished"):
        manager.get_race_finish_time()
    with pytest.raises(RuntimeError, match="Race not stopped"):
        manager.get_race_stop_time()


def test_race_manager_lap_mutations_without_ruleset_raise() -> None:
    """Adding or removing laps without an active ruleset raises RuntimeError."""
    manager = RaceManager()
    lap = FullLapData(
        millis=1000, node_index=0, timer_identifier="timer", timer_index=0
    )

    with pytest.raises(RuntimeError, match="ruleset is not set"):
        manager.add_lap_record(0, lap)
    with pytest.raises(RuntimeError, match="ruleset is not set"):
        manager.remove_lap_record(0, 0)


@pytest.mark.usefixtures("database_init")
async def test_race_manager_status_aware_recording_ignored_when_ready() -> None:
    """status_aware_lap_record and signal_record ignore inputs while READY."""
    manager = RaceManager()

    manager.status_aware_lap_record(
        0,
        FullLapData(millis=1000, node_index=0, timer_identifier="timer", timer_index=0),
    )
    manager.status_aware_signal_record(
        FullSignalData(
            millis=1000,
            node_index=0,
            value=50.0,
            timer_uid="timer",
            timer_index=0,
        )
    )
    await manager.save_race_data()

    assert await Lap.all().count() == 0
    assert await SignalHistory.all().count() == 0


@pytest.mark.usefixtures("database_init")
async def test_race_manager_schedule_rejects_duplicate_schedule() -> None:
    """Scheduling a race while already scheduled raises RuntimeError."""
    race_format = await _create_unlimited_format()
    manager = RaceManager()
    manager.schedule_race(race_format, assigned_start=time.monotonic() + 1.0)
    try:
        assert manager.status is RaceStatus.SCHEDULED
        with pytest.raises(RuntimeError, match="Unable to schedule race"):
            manager.schedule_race(race_format, assigned_start=time.monotonic() + 2.0)
    finally:
        manager.stop_race()


async def test_race_manager_records_removes_saves_and_resets(basic_slot: Slot) -> None:
    """RaceManager records laps/signals underway, persists sorted data, and resets."""
    race_format = await _create_unlimited_format()
    manager = RaceManager()
    await manager.load_heat((await basic_slot.heat).id)
    started = _event_waiter(EventID.EVENT_RACE_START)

    manager.schedule_race(race_format, assigned_start=time.monotonic() + 0.01)
    try:
        await asyncio.wait_for(started.wait(), timeout=2.0)
        assert manager.status is RaceStatus.RACING
        assert manager.get_race_start_time() > 0.0

        # Record a lap while underway
        manager.status_aware_lap_record(
            basic_slot.index,
            FullLapData(
                millis=1500,
                node_index=basic_slot.index,
                timer_identifier="timer-a",
                timer_index=0,
            ),
        )

        with pytest.raises(ValueError, match="Invalid value for lap key"):
            manager.remove_lap_record(basic_slot.index, 999)

        # Record unsorted signal samples; save_race_data persists them sorted by millis
        manager.status_aware_signal_record(
            FullSignalData(
                millis=200,
                node_index=basic_slot.index,
                value=0.8,
                timer_uid="timer-a",
                timer_index=0,
            )
        )
        manager.status_aware_signal_record(
            FullSignalData(
                millis=100,
                node_index=basic_slot.index,
                value=0.4,
                timer_uid="timer-a",
                timer_index=0,
            )
        )

        manager.pause_race()
        assert manager.status is RaceStatus.PAUSED
        # Ignored while PAUSED
        manager.status_aware_lap_record(
            basic_slot.index,
            FullLapData(
                millis=3500,
                node_index=basic_slot.index,
                timer_identifier="timer-a",
                timer_index=0,
            ),
        )

        manager.stop_race()
        assert manager.status is RaceStatus.STOPPED
        assert manager.get_race_stop_time() > 0.0
    finally:
        if manager.status not in (RaceStatus.READY, RaceStatus.STOPPED):
            manager.stop_race()

    await manager.save_race_data()

    saved_laps = await Lap.all()
    assert len(saved_laps) == 1
    assert saved_laps[0].millis == 1500
    assert saved_laps[0].timer_index == 0
    assert (await saved_laps[0].slot).id == basic_slot.id

    saved_signals = await SignalHistory.all()
    assert len(saved_signals) == 1
    assert saved_signals[0].timer_index == 0
    assert saved_signals[0].timer_uid == "timer-a"
    assert list(saved_signals[0].history.millis) == [100, 200]
    assert list(saved_signals[0].history.value) == pytest.approx([0.4, 0.8])

    loaded_heat_id = manager.loaded_heat_id
    await manager.reset()
    assert manager.status is RaceStatus.READY
    assert manager.loaded_heat_id == loaded_heat_id


async def test_race_manager_heat_lifecycle_and_slot_mapping(
    basic_round: Round,
) -> None:
    """load_heat maps node_index -> Slot.id, skips unslotted lanes, and guards state."""
    race_format = await _create_unlimited_format("slot-map-format")
    heat = await Heat.create(round=basic_round, heat_num=2)
    pilot = await Pilot.create(callsign="MappedPilot")
    slot = await Slot.create(heat=heat, index=2, pilot=pilot)
    assert slot.id != slot.index

    manager = RaceManager()
    assert manager.loaded_heat_id is None
    await manager.unload_heat()  # No-op when nothing is loaded

    with pytest.raises(LookupError, match="Heat with id=99999"):
        await manager.load_heat(99999)
    assert manager.loaded_heat_id is None

    # Save without loaded heat fails
    started_no_heat = _event_waiter(EventID.EVENT_RACE_START)
    manager.schedule_race(race_format, assigned_start=time.monotonic() + 0.01)
    await asyncio.wait_for(started_no_heat.wait(), timeout=2.0)
    with pytest.raises(RuntimeError, match="Unable to load heat"):
        await manager.load_heat(heat.id)
    with pytest.raises(RuntimeError, match="Unable to unload heat"):
        await manager.unload_heat()
    manager.stop_race()
    with pytest.raises(RuntimeError, match="without a loaded heat"):
        await manager.save_race_data()
    await manager.reset()

    await manager.load_heat(heat.id)
    assert manager.loaded_heat_id == heat.id

    started = _event_waiter(EventID.EVENT_RACE_START)
    manager.schedule_race(race_format, assigned_start=time.monotonic() + 0.01)
    await asyncio.wait_for(started.wait(), timeout=2.0)

    # Slotted lane (index=2 -> slot.id) and unslotted lane (index=3 -> skipped)
    manager.status_aware_lap_record(
        2,
        FullLapData(millis=1200, node_index=2, timer_identifier="t", timer_index=0),
    )
    manager.status_aware_lap_record(
        3,
        FullLapData(millis=1300, node_index=3, timer_identifier="t", timer_index=0),
    )
    manager.status_aware_signal_record(
        FullSignalData(
            millis=500, node_index=2, value=1.0, timer_uid="t", timer_index=0
        )
    )
    manager.status_aware_signal_record(
        FullSignalData(
            millis=500, node_index=3, value=2.0, timer_uid="t", timer_index=0
        )
    )
    manager.stop_race()
    await manager.save_race_data()

    laps = await Lap.all()
    assert len(laps) == 1
    assert (await laps[0].slot).id == slot.id

    signals = await SignalHistory.all()
    assert len(signals) == 1
    assert (await signals[0].slot).id == slot.id

    await manager.reset()
    assert manager.loaded_heat_id == heat.id
    await manager.unload_heat()
    assert manager.loaded_heat_id is None
