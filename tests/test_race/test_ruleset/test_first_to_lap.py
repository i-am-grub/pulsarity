"""Behavioral unit tests for FirstToLapRuleset."""

import pytest
from pulsarity._core.race.ruleset import SafeRaceFormat
from pulsarity._core.timing_interface.timer_manager import FullLapData
from pulsarity._native.rulesets.first_to_lap import (
    FirstToLapRuleset,
    _FirstToLapFields,
)


def _lap(millis: int, slot: int, timer_index: int = 0) -> FullLapData:
    """Create a FullLapData record."""
    return FullLapData(millis, slot, "timer", timer_index)


def _fmt(
    *,
    race_time_sec: int = 10,
    overtime_sec: int = 5,
    holeshot: bool = False,
    goal_lap_count: int = 2,
) -> SafeRaceFormat[_FirstToLapFields]:
    """Create a SafeRaceFormat for FirstToLapRuleset."""
    return SafeRaceFormat(
        0,
        0,
        False,
        race_time_sec,
        overtime_sec,
        _FirstToLapFields(holeshot=holeshot, goal_lap_count=goal_lap_count),
    )


@pytest.mark.parametrize(
    ("holeshot", "timestamps", "done_after_two", "done_after_three"),
    [
        pytest.param(False, (2000, 4000, 6000), True, True, id="no-holeshot"),
        pytest.param(True, (1000, 3000, 5000), False, True, id="with-holeshot"),
    ],
)
def test_first_to_lap_holeshot_completion_and_goal_capping(
    holeshot: bool,
    timestamps: tuple[int, int, int],
    done_after_two: bool,
    done_after_three: bool,
) -> None:
    """Verify holeshot shifts goal crossing count and extra laps don't alter finish."""
    ruleset = FirstToLapRuleset(_fmt(holeshot=holeshot, goal_lap_count=2))

    ruleset.add_lap_record(0, _lap(timestamps[0], 0))
    assert ruleset.is_slot_done(0) is False

    ruleset.add_lap_record(0, _lap(timestamps[1], 0))
    assert ruleset.is_slot_done(0) is done_after_two

    ruleset.add_lap_record(0, _lap(timestamps[2], 0))
    assert ruleset.is_slot_done(0) is done_after_three

    # Slot 1 finishes slightly slower than slot 0's goal crossing
    if holeshot:
        ruleset.add_lap_record(1, _lap(1000, 1))
        ruleset.add_lap_record(1, _lap(3000, 1))
        ruleset.add_lap_record(1, _lap(5500, 1))
    else:
        ruleset.add_lap_record(1, _lap(2000, 1))
        ruleset.add_lap_record(1, _lap(4500, 1))

    # Extra late lap for slot 0 does NOT push its finish time behind slot 1
    ruleset.add_lap_record(0, _lap(9000, 0))
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
    ]


@pytest.mark.parametrize("holeshot", [False, True], ids=["no-holeshot", "holeshot"])
def test_first_to_lap_overtime_goal_completion(holeshot: bool) -> None:
    """Verify reaching goal_lap_count via the first overtime lap completes the slot."""
    ruleset = FirstToLapRuleset(
        _fmt(race_time_sec=10, overtime_sec=5, holeshot=holeshot, goal_lap_count=2)
    )

    if holeshot:
        ruleset.add_lap_record(0, _lap(1000, 0))
        ruleset.add_lap_record(0, _lap(5000, 0))
    else:
        ruleset.add_lap_record(0, _lap(5000, 0))

    assert ruleset.is_slot_done(0) is False

    # Overtime lap completes the goal
    ruleset.add_lap_record(0, _lap(11000, 0))
    assert ruleset.is_slot_done(0) is True

    # Slot 1 finished in main time at 8000ms -> outranks overtime finisher
    if holeshot:
        ruleset.add_lap_record(1, _lap(1000, 1))
    ruleset.add_lap_record(1, _lap(4000, 1))
    ruleset.add_lap_record(1, _lap(8000, 1))

    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]


def test_first_to_lap_ties_incomplete_slots_and_empty_slot() -> None:
    """Verify ties on goal lap, incomplete slot ordering, and empty slot last."""
    ruleset = FirstToLapRuleset(_fmt(goal_lap_count=2))

    # Slots 0 and 1 tie on goal lap at 4000ms
    ruleset.add_lap_record(0, _lap(1500, 0))
    ruleset.add_lap_record(0, _lap(4000, 0))
    ruleset.add_lap_record(1, _lap(2000, 1))
    ruleset.add_lap_record(1, _lap(4000, 1))

    # Slots 2 and 3 are incomplete (1 lap each); slot 2 has earlier timestamp
    ruleset.add_lap_record(2, _lap(1500, 2))
    ruleset.add_lap_record(3, _lap(2500, 3))

    # Empty slot 4
    assert ruleset.is_slot_done(4) is False

    results = ruleset.get_race_results()
    assert [r.position for r in results] == [1, 1, 3, 4, 5]
    assert [r.slots for r in results[2:]] == [(2,), (3,), (4,)]
    assert results[4].data is None


def test_first_to_lap_removal_and_out_of_order_insertion() -> None:
    """Verify lap removal reverts done status and out-of-order lap shifts finish."""
    ruleset = FirstToLapRuleset(_fmt(goal_lap_count=2))

    ruleset.add_lap_record(0, _lap(2000, 0))
    goal_key = ruleset.add_lap_record(0, _lap(5000, 0))
    assert goal_key is not None
    assert ruleset.is_slot_done(0) is True

    ruleset.add_lap_record(1, _lap(2000, 1))
    ruleset.add_lap_record(1, _lap(4500, 1))
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]

    # Removing slot 0's goal lap reverts is_slot_done to False
    ruleset.remove_lap_record(0, goal_key)
    assert ruleset.is_slot_done(0) is False

    # Out-of-order lap at 3500ms completes slot 0 faster than slot 1's 4500ms
    ruleset.add_lap_record(0, _lap(3500, 0))
    assert ruleset.is_slot_done(0) is True
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
    ]
