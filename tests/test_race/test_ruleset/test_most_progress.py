"""Behavioral unit tests for MostProgressRuleset."""

from pulsarity._core.race.ruleset import SafeRaceFormat
from pulsarity._core.timing_interface.timer_interface import FullLapData
from pulsarity._native.rulesets.most_progress import (
    MostProgressRuleset,
    SoloRulesetFields,
)


def _lap(millis: int, slot: int, timer_index: int = 0) -> FullLapData:
    """Create a FullLapData record for testing."""
    return FullLapData(
        millis=millis, node_index=slot, timer_identifier="foo", timer_index=timer_index
    )


def test_most_progress_empty_slot_and_holeshot_ranking() -> None:
    """Empty slots rank last and a holeshot crossing outranks zero crossings."""
    race_format = SafeRaceFormat(0, 0, False, 4, 1, SoloRulesetFields(holeshot=True))
    ruleset = MostProgressRuleset(race_format)

    assert ruleset.is_slot_done(0) is False
    ruleset.add_lap_record(1, _lap(1000, slot=1))

    results = ruleset.get_race_results()
    assert [(r.slots, r.position) for r in results] == [((1,), 1), ((0,), 2)]
    assert results[1].data is None


def test_most_progress_ties_share_position() -> None:
    """Identical laps, timer index, and timestamps tie at the same position."""
    race_format = SafeRaceFormat(0, 0, False, 10, 1, SoloRulesetFields())
    ruleset = MostProgressRuleset(race_format)

    ruleset.add_lap_record(0, _lap(2000, slot=0, timer_index=0))
    ruleset.add_lap_record(1, _lap(2000, slot=1, timer_index=0))
    ruleset.add_lap_record(2, _lap(3000, slot=2, timer_index=0))

    results = ruleset.get_race_results()
    assert [r.position for r in results] == [1, 1, 3]
    assert {r.slots for r in results[:2]} == {(0,), (1,)}
    assert results[2].slots == (2,)


def test_most_progress_tiebreaker_precedence() -> None:
    """Primary lap count beats split index, which beats earlier timestamp."""
    race_format = SafeRaceFormat(0, 0, False, 10, 5, SoloRulesetFields())
    ruleset = MostProgressRuleset(race_format)

    # Slot 0: 2 primary laps (no splits) -> 1st
    ruleset.add_lap_record(0, _lap(3000, slot=0, timer_index=0))
    ruleset.add_lap_record(0, _lap(6000, slot=0, timer_index=0))

    # Slot 1: 1 primary lap + split timer_index=2 at 4000ms -> 2nd
    ruleset.add_lap_record(1, _lap(2000, slot=1, timer_index=0))
    ruleset.add_lap_record(1, _lap(4000, slot=1, timer_index=2))

    # Slot 2: 1 primary lap + split timer_index=2 at 4500ms -> 3rd
    ruleset.add_lap_record(2, _lap(2000, slot=2, timer_index=0))
    ruleset.add_lap_record(2, _lap(4500, slot=2, timer_index=2))

    # Slot 3: 1 primary lap + split timer_index=1 at 2500ms -> 4th
    ruleset.add_lap_record(3, _lap(2000, slot=3, timer_index=0))
    ruleset.add_lap_record(3, _lap(2500, slot=3, timer_index=1))

    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
        ((2,), 3),
        ((3,), 4),
    ]


def test_most_progress_overtime_split_advances_progress() -> None:
    """An overtime split lap with higher timer_index breaks ties against main splits."""
    race_format = SafeRaceFormat(0, 0, False, 10, 5, SoloRulesetFields())
    ruleset = MostProgressRuleset(race_format)

    ruleset.add_lap_record(0, _lap(2000, slot=0, timer_index=0))
    ruleset.add_lap_record(0, _lap(3000, slot=0, timer_index=1))
    ruleset.add_lap_record(1, _lap(2000, slot=1, timer_index=0))
    ruleset.add_lap_record(1, _lap(3500, slot=1, timer_index=2))

    assert [r.slots for r in ruleset.get_race_results()] == [(1,), (0,)]

    ruleset.add_lap_record(0, _lap(11000, slot=0, timer_index=3))
    assert [r.slots for r in ruleset.get_race_results()] == [(0,), (1,)]


def test_most_progress_ignores_second_overtime_primary_lap() -> None:
    """Only the first overtime primary lap determines finish time and count."""
    race_format = SafeRaceFormat(0, 0, False, 4, 5, SoloRulesetFields())
    ruleset = MostProgressRuleset(race_format)

    ruleset.add_lap_record(0, _lap(2000, slot=0))
    ruleset.add_lap_record(0, _lap(5000, slot=0))
    ruleset.add_lap_record(0, _lap(7000, slot=0))

    ruleset.add_lap_record(1, _lap(2000, slot=1))
    ruleset.add_lap_record(1, _lap(4500, slot=1))

    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]


def test_most_progress_overtime_removal_reverts_done_and_updates_ranking() -> None:
    """Removing an overtime lap reverts is_slot_done and updates rankings."""
    race_format = SafeRaceFormat(0, 0, False, 4, 1, SoloRulesetFields())
    ruleset = MostProgressRuleset(race_format)

    ruleset.add_lap_record(0, _lap(1000, 0))
    ruleset.add_lap_record(0, _lap(3000, 0))
    ot_key = ruleset.add_lap_record(0, _lap(5000, 0))
    assert ot_key is not None
    assert ruleset.is_slot_done(0) is True

    ruleset.add_lap_record(1, _lap(2000, 1))
    main_key = ruleset.add_lap_record(1, _lap(3000, 1))
    assert main_key is not None
    ruleset.add_lap_record(1, _lap(4500, 1))
    assert ruleset.is_slot_done(1) is True
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]

    # Removing slot 0's overtime lap reverts its done status
    ruleset.remove_lap_record(0, ot_key)
    assert ruleset.is_slot_done(0) is False

    # Removing a main lap from slot 1 drops its count, then out-of-order restores it
    ruleset.remove_lap_record(1, main_key)
    assert len(list(ruleset.get_laps_iterable())) == 4
    ruleset.add_lap_record(1, _lap(1000, 1))
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]
