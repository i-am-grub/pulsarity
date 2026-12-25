"""Tests for RaceManager lifecycle, recording, persistence, and _sort_history."""

import asyncio
import time
from typing import TYPE_CHECKING

import pytest
from pulsarity._core.database import Lap, RaceFormat, SignalHistory, Slot
from pulsarity._core.race._state import RaceStatus
from pulsarity._core.race.manager import (
    RaceManager,
    _SignalHistory,
    _SignalHistoryTuple,
    _sort_history,
)
from pulsarity._core.race.ruleset import RaceRulesetManager
from pulsarity._core.timing_interface.timer_manager import FullLapData, FullSignalData
from pulsarity._native.rulesets.most_progress import MostProgressRuleset

if TYPE_CHECKING:
    from collections.abc import Sequence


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
    """Verify _sort_history sorts signal timestamps and pairs values cleanly."""
    history = _SignalHistory(list(millis), list(values))
    assert _sort_history(history) == expected


def test_race_manager_errors_without_ruleset() -> None:
    """Verify adding or removing laps without an active ruleset raises RuntimeError."""
    manager = RaceManager()
    lap = FullLapData(1000, 0, "timer", 0)

    assert manager.status is RaceStatus.READY
    assert manager.get_race_time() == 0.0

    with pytest.raises(RuntimeError, match="Race not underway"):
        manager.get_race_start_time()
    with pytest.raises(RuntimeError, match="Race not finished"):
        manager.get_race_finish_time()
    with pytest.raises(RuntimeError, match="Race not stopped"):
        manager.get_race_stop_time()

    with pytest.raises(RuntimeError, match="ruleset is not set"):
        manager.add_lap_record(0, lap)

    with pytest.raises(RuntimeError, match="ruleset is not set"):
        manager.remove_lap_record(0, 0)

    # Status-aware calls silently ignore data while READY
    manager.status_aware_lap_record(0, lap)
    manager.status_aware_signal_record(FullSignalData(1000, 0, 50.0, "timer", 0))


async def test_race_manager_schedule_record_save_and_reset(basic_slot: Slot) -> None:
    """Verify RaceManager lifecycle: schedule, record, pause, stop, save, and reset."""
    RaceRulesetManager.register(MostProgressRuleset)

    race_format = await RaceFormat.create(
        name="quick-format",
        stage_time_sec=0,
        random_stage_delay=0,
        unlimited_time=True,
        race_time_sec=10,
        overtime_sec=0,
        ruleset_id="most_progress",
    )
    await race_format.fetch_related("ruleset_fields")

    manager = RaceManager()
    manager.schedule_race(race_format, assigned_start=time.monotonic() + 0.02)
    assert manager.status is RaceStatus.SCHEDULED

    with pytest.raises(RuntimeError, match="Unable to schedule race"):
        manager.schedule_race(race_format, assigned_start=time.monotonic() + 1.0)

    await asyncio.sleep(0.06)
    assert manager.status is RaceStatus.RACING
    assert manager.get_race_start_time() > 0.0

    # Record laps and signals while underway
    lap = FullLapData(1500, basic_slot.id, "timer", 0)
    manager.status_aware_lap_record(basic_slot.id, lap)
    manager.status_aware_signal_record(
        FullSignalData(200, basic_slot.id, 0.8, "timer", 0)
    )
    manager.status_aware_signal_record(
        FullSignalData(100, basic_slot.id, 0.4, "timer", 0)
    )

    with pytest.raises(ValueError, match="Invalid value for lap key"):
        manager.remove_lap_record(basic_slot.id, 999)

    manager.pause_race()
    assert manager.status is RaceStatus.PAUSED

    manager.stop_race()
    assert manager.status is RaceStatus.STOPPED
    assert manager.get_race_stop_time() > 0.0

    await manager.save_race_data()

    saved_laps = await Lap.all()
    assert len(saved_laps) == 1
    assert saved_laps[0].millis == 1500

    saved_signals = await SignalHistory.all()
    assert len(saved_signals) == 1
    assert list(saved_signals[0].history.millis) == [100, 200]

    await manager.reset()
    assert manager.status is RaceStatus.READY
