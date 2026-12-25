"""Behavioral unit tests for FastestConsecRuleset."""

import pytest
from pulsarity._core.race.ruleset import SafeRaceFormat
from pulsarity._core.timing_interface.timer_manager import FullLapData
from pulsarity._native.rulesets.fastest_consec import FastestConsecRuleset
from pulsarity.api.ruleset import SoloRulesetFields


def _lap(millis: int, slot: int, timer_index: int = 0) -> FullLapData:
    """Create a FullLapData record."""
    return FullLapData(millis, slot, "timer", timer_index)


def _fmt(
    *,
    race_time_sec: int = 30,
    overtime_sec: int = 5,
    holeshot: bool = False,
    consecutive: int = 3,
) -> SafeRaceFormat[SoloRulesetFields]:
    """Create a SafeRaceFormat for FastestConsecRuleset."""
    return SafeRaceFormat(
        0,
        0,
        False,
        race_time_sec,
        overtime_sec,
        SoloRulesetFields(holeshot=holeshot, consecutive=consecutive),
    )


def test_fastest_consec_base_takes_precedence_over_window_time() -> None:
    """Verify higher consecutive base outranks a faster smaller lap count."""
    ruleset = FastestConsecRuleset(_fmt(consecutive=3))

    # Slot 0: 3 slow laps (base=3, time=9000ms)
    ruleset.add_lap_record(0, _lap(3000, 0))
    ruleset.add_lap_record(0, _lap(6000, 0))
    ruleset.add_lap_record(0, _lap(9000, 0))

    # Slot 1: 2 fast laps (base=2, time=2000ms)
    ruleset.add_lap_record(1, _lap(1000, 1))
    ruleset.add_lap_record(1, _lap(2000, 1))

    # Empty slot 2 (base=0)
    assert ruleset.is_slot_done(2) is False

    results = ruleset.get_race_results()
    assert [(r.slots, r.position) for r in results] == [
        ((0,), 1),
        ((1,), 2),
        ((2,), 3),
    ]


@pytest.mark.parametrize(
    ("timestamps", "expected_window_ms"),
    [
        # Fastest 2-lap window at start: 500 + 500 = 1000
        pytest.param((500, 1000, 3000, 5000), 1000, id="fastest-at-start"),
        # Fastest 2-lap window in middle: 500 + 500 = 1000 (2000..3000)
        pytest.param((2000, 2500, 3000, 6000), 1000, id="fastest-in-middle"),
        # Fastest 2-lap window at end: 400 + 600 = 1000 (4000..5000)
        pytest.param((2000, 4000, 4400, 5000), 1000, id="fastest-at-end"),
    ],
)
def test_fastest_consec_sliding_window_positions(
    timestamps: tuple[int, ...], expected_window_ms: int
) -> None:
    """Verify sliding window finds the fastest consecutive stretch anywhere."""
    ruleset = FastestConsecRuleset(_fmt(consecutive=2))
    for ms in timestamps:
        ruleset.add_lap_record(0, _lap(ms, 0))

    result = ruleset.get_slot_result(0)
    assert result is not None
    assert result.data is not None
    assert result.data.fastest_consec_base == 2
    assert result.data.fastest_consec_time_ms == expected_window_ms


def test_fastest_consec_holeshot_and_single_consecutive() -> None:
    """Verify holeshot excludes first crossing and consecutive=1 matches fastest lap."""
    ruleset = FastestConsecRuleset(_fmt(holeshot=True, consecutive=1))

    # Slot 0: holeshot only -> base=0 (ties with empty slot 2)
    ruleset.add_lap_record(0, _lap(500, 0))
    assert ruleset.is_slot_done(2) is False

    # Slot 1: holeshot at 1000, lap 1 = 2000ms, lap 2 = 1200ms -> fastest 1200ms
    ruleset.add_lap_record(1, _lap(1000, 1))
    ruleset.add_lap_record(1, _lap(3000, 1))
    ruleset.add_lap_record(1, _lap(4200, 1))

    results = ruleset.get_race_results()
    assert results[0].slots == (1,)
    assert results[0].position == 1
    assert results[0].data is not None
    assert results[0].data.fastest_consec_time_ms == 1200
    assert [r.position for r in results[1:]] == [2, 2]


def test_fastest_consec_ties_overtime_splits_and_removal() -> None:
    """Verify ties, overtime capping, split ignorance, and cache invalidation."""
    ruleset = FastestConsecRuleset(
        _fmt(race_time_sec=10, overtime_sec=5, consecutive=2)
    )

    # Slot 0: laps 4000, 5000 (5000ms), 1st overtime 10500 (5500 -> window 1500ms),
    # 2nd overtime 10600 (ignored)
    ruleset.add_lap_record(0, _lap(4000, 0))
    ruleset.add_lap_record(0, _lap(9000, 0))
    ot_key = ruleset.add_lap_record(0, _lap(10500, 0))
    assert ot_key is not None
    ruleset.add_lap_record(0, _lap(10600, 0))

    # Slot 1: split lap ignored; 2 laps totaling 6500ms -> ties slot 0 (5000+1500=6500)
    ruleset.add_lap_record(1, _lap(1000, 1, timer_index=1))
    ruleset.add_lap_record(1, _lap(3500, 1))
    ruleset.add_lap_record(1, _lap(6500, 1))

    assert [r.position for r in ruleset.get_race_results()] == [1, 1]

    # Removing slot 0's first overtime lap exposes 10600 as the new 1st overtime lap
    # (window 5000 + 1600 = 6600ms) -> slot 1 takes 1st
    ruleset.remove_lap_record(0, ot_key)
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]
