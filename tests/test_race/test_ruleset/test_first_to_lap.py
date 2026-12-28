"""Behavioral unit tests for FirstToLapRuleset."""

from typing import Any

import pytest
from pulsarity._core.race.ruleset import SafeRaceFormat
from pulsarity._core.timing_interface.timer_interface import FullLapData
from pulsarity._native.rulesets.first_to_lap import FirstToLapRuleset


def _lap(millis: int, slot: int, timer_index: int = 0) -> FullLapData:
    """Create a FullLapData record."""
    return FullLapData(
        millis=millis,
        node_index=slot,
        timer_identifier="timer",
        timer_index=timer_index,
    )


def _fmt(
    *,
    race_time_sec: int = 10,
    overtime_sec: int = 5,
    unlimited_time: bool = False,
    holeshot: bool = False,
    goal_lap_count: int = 2,
) -> SafeRaceFormat[Any]:
    """Create a SafeRaceFormat for FirstToLapRuleset using its public fields type."""
    fields_cls: Any = FirstToLapRuleset.__meta__.fields
    return SafeRaceFormat(
        0,
        0,
        unlimited_time,
        race_time_sec,
        overtime_sec,
        fields_cls(holeshot=holeshot, goal_lap_count=goal_lap_count),
    )


@pytest.mark.parametrize(
    ("holeshot", "slot0_laps", "slot1_laps", "done_after_two"),
    [
        pytest.param(
            False,
            (2000, 4000, 6000),
            (2000, 4500),
            True,
            id="no-holeshot",
        ),
        pytest.param(
            True,
            (1000, 3000, 5000),
            (1000, 3000, 5500),
            False,
            id="with-holeshot",
        ),
    ],
)
def test_first_to_lap_holeshot_completion_and_goal_capping(
    holeshot: bool,
    slot0_laps: tuple[int, int, int],
    slot1_laps: tuple[int, ...],
    done_after_two: bool,
) -> None:
    """Holeshot shifts goal crossing count and extra laps do not alter finish time."""
    ruleset = FirstToLapRuleset(_fmt(holeshot=holeshot, goal_lap_count=2))

    ruleset.add_lap_record(0, _lap(slot0_laps[0], 0))
    assert ruleset.is_slot_done(0) is False

    ruleset.add_lap_record(0, _lap(slot0_laps[1], 0))
    assert ruleset.is_slot_done(0) is done_after_two

    ruleset.add_lap_record(0, _lap(slot0_laps[2], 0))
    assert ruleset.is_slot_done(0) is True

    for ms in slot1_laps:
        ruleset.add_lap_record(1, _lap(ms, 1))

    assert ruleset.all_slots_finished() is True

    # Extra late lap for slot 0 does not push its finish time behind slot 1
    ruleset.add_lap_record(0, _lap(9000, 0))
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
    ]


@pytest.mark.parametrize(
    ("holeshot", "slot0_main", "slot1_main"),
    [
        pytest.param(False, (5000,), (4000, 8000), id="no-holeshot"),
        pytest.param(True, (1000, 5000), (1000, 4000, 8000), id="with-holeshot"),
    ],
)
def test_first_to_lap_overtime_goal_completion(
    holeshot: bool,
    slot0_main: tuple[int, ...],
    slot1_main: tuple[int, ...],
) -> None:
    """Reaching goal_lap_count via the first overtime lap completes the slot."""
    ruleset = FirstToLapRuleset(
        _fmt(race_time_sec=10, overtime_sec=5, holeshot=holeshot, goal_lap_count=2)
    )

    for ms in slot0_main:
        ruleset.add_lap_record(0, _lap(ms, 0))
    assert ruleset.is_slot_done(0) is False

    ruleset.add_lap_record(0, _lap(11000, 0))
    assert ruleset.is_slot_done(0) is True

    for ms in slot1_main:
        ruleset.add_lap_record(1, _lap(ms, 1))

    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]


def test_first_to_lap_ties_incomplete_slots_and_empty_slot() -> None:
    """Ties share position, incomplete slots rank by lap/time, and empty slots last."""
    ruleset = FirstToLapRuleset(_fmt(goal_lap_count=2))

    ruleset.add_lap_record(0, _lap(1500, 0))
    ruleset.add_lap_record(0, _lap(4000, 0))
    ruleset.add_lap_record(1, _lap(2000, 1))
    ruleset.add_lap_record(1, _lap(4000, 1))

    ruleset.add_lap_record(2, _lap(1500, 2))
    ruleset.add_lap_record(3, _lap(2500, 3))

    assert ruleset.is_slot_done(4) is False

    results = ruleset.get_race_results()
    assert [r.position for r in results] == [1, 1, 3, 4, 5]
    assert {r.slots for r in results[:2]} == {(0,), (1,)}
    assert [r.slots for r in results[2:]] == [(2,), (3,), (4,)]
    assert results[4].data is None


def test_first_to_lap_incomplete_slots_rank_by_last_record_timestamp() -> None:
    """Incomplete slots tie-break by earliest last valid timestamp."""
    ruleset = FirstToLapRuleset(_fmt(goal_lap_count=3))

    ruleset.add_lap_record(0, _lap(2000, 0))
    ruleset.add_lap_record(0, _lap(2500, 0, timer_index=1))

    ruleset.add_lap_record(1, _lap(2000, 1))
    ruleset.add_lap_record(1, _lap(3000, 1, timer_index=2))

    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
    ]


def test_first_to_lap_removal_reverts_done_status() -> None:
    """Removing a slot's goal lap reverts is_slot_done to False."""
    ruleset = FirstToLapRuleset(_fmt(goal_lap_count=2))
    ruleset.add_lap_record(0, _lap(2000, 0))
    goal_key = ruleset.add_lap_record(0, _lap(5000, 0))
    assert goal_key is not None
    assert ruleset.is_slot_done(0) is True

    ruleset.remove_lap_record(0, goal_key)

    assert ruleset.is_slot_done(0) is False


def test_first_to_lap_out_of_order_insertion_updates_finish_time() -> None:
    """Inserting an earlier lap out of order updates goal completion ranking."""
    ruleset = FirstToLapRuleset(_fmt(goal_lap_count=2))
    ruleset.add_lap_record(0, _lap(2000, 0))
    ruleset.add_lap_record(1, _lap(2000, 1))
    ruleset.add_lap_record(1, _lap(4500, 1))

    ruleset.add_lap_record(0, _lap(3500, 0))

    assert ruleset.is_slot_done(0) is True
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
    ]
