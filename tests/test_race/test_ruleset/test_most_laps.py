"""Behavioral unit tests for MostLapsRuleset."""

import pytest
from pulsarity._core.race.ruleset import SafeRaceFormat
from pulsarity._core.timing_interface.timer_manager import FullLapData
from pulsarity._native.rulesets.most_laps import MostLapsRuleset
from pulsarity.api.ruleset import SoloRulesetFields


def _lap(millis: int, slot: int, timer_index: int = 0) -> FullLapData:
    """Create a FullLapData record."""
    return FullLapData(millis, slot, "timer", timer_index)


def _fmt(
    *,
    race_time_sec: int = 10,
    overtime_sec: int = 5,
    unlimited_time: bool = False,
    holeshot: bool = False,
) -> SafeRaceFormat[SoloRulesetFields]:
    """Create a SafeRaceFormat for MostLapsRuleset."""
    return SafeRaceFormat(
        0,
        0,
        unlimited_time,
        race_time_sec,
        overtime_sec,
        SoloRulesetFields(holeshot=holeshot),
    )


def test_most_laps_ranks_by_primary_count_including_holeshot() -> None:
    """Verify holeshot crossings still outrank zero crossings."""
    ruleset = MostLapsRuleset(_fmt(holeshot=True))

    # Empty slot 2 (0 crossings)
    assert ruleset.is_slot_done(2) is False
    # Slot 0: holeshot only (1 crossing)
    ruleset.add_lap_record(0, _lap(1000, 0))
    # Slot 1: holeshot + 1 completed lap (2 crossings)
    ruleset.add_lap_record(1, _lap(1000, 1))
    ruleset.add_lap_record(1, _lap(3000, 1))

    results = ruleset.get_race_results()
    assert [(r.slots, r.position) for r in results] == [
        ((1,), 1),
        ((0,), 2),
        ((2,), 3),
    ]
    assert results[2].data is None


def test_most_laps_ties_ignore_total_time_and_split_laps() -> None:
    """Verify equal primary lap counts tie regardless of timestamps or splits."""
    ruleset = MostLapsRuleset(_fmt())

    # Slot 0: 2 primary laps (slower) + split lap
    ruleset.add_lap_record(0, _lap(3000, 0))
    ruleset.add_lap_record(0, _lap(6000, 0))
    ruleset.add_lap_record(0, _lap(7000, 0, timer_index=1))

    # Slot 1: 2 primary laps (faster)
    ruleset.add_lap_record(1, _lap(1000, 1))
    ruleset.add_lap_record(1, _lap(2000, 1))

    # Slot 2: 1 primary lap + 3 split laps
    ruleset.add_lap_record(2, _lap(1000, 2))
    ruleset.add_lap_record(2, _lap(2000, 2, timer_index=1))
    ruleset.add_lap_record(2, _lap(3000, 2, timer_index=2))
    ruleset.add_lap_record(2, _lap(4000, 2, timer_index=3))

    results = ruleset.get_race_results()
    assert [r.position for r in results] == [1, 1, 3]
    assert results[2].slots == (2,)


@pytest.mark.parametrize(
    ("unlimited_time", "overtime_sec", "expected_first_overtime_counts"),
    [
        pytest.param(False, 5, True, id="timed-overtime-enabled"),
        pytest.param(False, -1, True, id="unlimited-overtime-enabled"),
        pytest.param(False, 0, False, id="overtime-disabled"),
        pytest.param(True, 5, False, id="unlimited-race-ignores-overtime"),
    ],
)
def test_most_laps_overtime_convention_and_single_overtime_cap(
    unlimited_time: bool,
    overtime_sec: int,
    expected_first_overtime_counts: bool,
) -> None:
    """Verify first overtime lap counts only when enabled and second is ignored."""
    ruleset = MostLapsRuleset(
        _fmt(
            race_time_sec=10,
            overtime_sec=overtime_sec,
            unlimited_time=unlimited_time,
        )
    )

    # Slot 0: 1 main lap + 2 overtime laps
    ruleset.add_lap_record(0, _lap(5000, 0))
    ruleset.add_lap_record(0, _lap(11000, 0))
    ruleset.add_lap_record(0, _lap(14000, 0))

    # Slot 1: 2 main laps
    ruleset.add_lap_record(1, _lap(4000, 1))
    ruleset.add_lap_record(1, _lap(8000, 1))

    results = ruleset.get_race_results()
    if expected_first_overtime_counts:
        # Both slots have 2 valid laps (second overtime lap ignored) -> tie at 1
        assert [r.position for r in results] == [1, 1]
    else:
        # Slot 0 only has 1 valid lap -> slot 1 wins outright
        assert [(r.slots, r.position) for r in results] == [((1,), 1), ((0,), 2)]


def test_most_laps_removal_and_out_of_order_insertion() -> None:
    """Verify removing or inserting laps out of order updates rankings."""
    ruleset = MostLapsRuleset(_fmt())

    key0 = ruleset.add_lap_record(0, _lap(4000, 0))
    assert key0 is not None
    ruleset.add_lap_record(0, _lap(8000, 0))
    ruleset.add_lap_record(1, _lap(5000, 1))

    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
    ]

    # Removing one lap from slot 0 creates a tie
    ruleset.remove_lap_record(0, key0)
    assert [r.position for r in ruleset.get_race_results()] == [1, 1]

    # Out-of-order earlier lap puts slot 1 in 1st
    ruleset.add_lap_record(1, _lap(2000, 1))
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]
