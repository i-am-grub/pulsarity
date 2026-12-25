"""Behavioral unit tests for MostProgressRuleset."""

from pulsarity._core.race.ruleset import SafeRaceFormat
from pulsarity._core.timing_interface.timer_manager import FullLapData
from pulsarity._native.rulesets.most_progress import (
    MostProgressRuleset,
    SoloRulesetFields,
)


def _lap(millis: int, slot: int, timer_index: int = 0) -> FullLapData:
    """Create a FullLapData record for testing."""
    return FullLapData(millis, slot, "foo", timer_index)


def test_most_progress_empty_slot_and_holeshot_ranking() -> None:
    """Verify empty slots rank last and a holeshot crossing outranks zero crossings."""
    race_format = SafeRaceFormat(0, 0, False, 4, 1, SoloRulesetFields(holeshot=True))
    ruleset = MostProgressRuleset(race_format)

    assert ruleset.is_slot_done(0) is False
    ruleset.add_lap_record(1, _lap(1000, slot=1))

    results = ruleset.get_race_results()
    assert [(r.slots, r.position) for r in results] == [((1,), 1), ((0,), 2)]
    assert results[1].data is None


def test_most_progress_ties_share_position() -> None:
    """Verify identical laps, timer index, and timestamps tie at the same position."""
    race_format = SafeRaceFormat(0, 0, False, 10, 1, SoloRulesetFields())
    ruleset = MostProgressRuleset(race_format)

    ruleset.add_lap_record(0, _lap(2000, slot=0, timer_index=0))
    ruleset.add_lap_record(1, _lap(2000, slot=1, timer_index=0))
    ruleset.add_lap_record(2, _lap(3000, slot=2, timer_index=0))

    results = ruleset.get_race_results()
    assert [r.position for r in results] == [1, 1, 3]
    assert results[2].slots == (2,)


def test_most_progress_split_lap_tiebreaker_in_main_and_overtime() -> None:
    """Verify higher split timer index breaks ties in both main time and overtime."""
    race_format = SafeRaceFormat(0, 0, False, 10, 5, SoloRulesetFields())
    ruleset = MostProgressRuleset(race_format)

    ruleset.add_lap_record(0, _lap(2000, slot=0, timer_index=0))
    ruleset.add_lap_record(0, _lap(3000, slot=0, timer_index=1))

    ruleset.add_lap_record(1, _lap(2000, slot=1, timer_index=0))
    ruleset.add_lap_record(1, _lap(3500, slot=1, timer_index=2))

    assert [r.slots for r in ruleset.get_race_results()] == [(1,), (0,)]

    # Overtime split lap for slot 0 at timer_index=3 overtakes slot 1
    ruleset.add_lap_record(0, _lap(11000, slot=0, timer_index=3))
    assert [r.slots for r in ruleset.get_race_results()] == [(0,), (1,)]


def test_most_progress_ignores_second_overtime_primary_lap() -> None:
    """Verify only the first overtime primary lap determines finish time and count."""
    race_format = SafeRaceFormat(0, 0, False, 4, 5, SoloRulesetFields())
    ruleset = MostProgressRuleset(race_format)

    # Slot 0: 1 main + 2 overtime primary laps (2nd overtime ignored)
    ruleset.add_lap_record(0, _lap(2000, slot=0))
    ruleset.add_lap_record(0, _lap(5000, slot=0))
    ruleset.add_lap_record(0, _lap(7000, slot=0))

    # Slot 1: 1 main + 1 faster overtime primary lap -> wins 1st
    ruleset.add_lap_record(1, _lap(2000, slot=1))
    ruleset.add_lap_record(1, _lap(4500, slot=1))

    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]


def test_most_progress_overtime_add_remove_and_out_of_order() -> None:
    """Verify overtime completion, lap removal, and out-of-order lap insertion."""
    race_format = SafeRaceFormat(0, 0, False, 4, 1, SoloRulesetFields())
    ruleset = MostProgressRuleset(race_format)

    assert ruleset.add_lap_record(0, _lap(1000, 0)) == 0
    assert ruleset.is_slot_done(0) is False
    assert ruleset.add_lap_record(0, _lap(3000, 0)) == 1
    assert ruleset.is_slot_done(0) is False
    assert ruleset.add_lap_record(0, _lap(5000, 0)) == 2
    assert ruleset.is_slot_done(0) is True

    assert ruleset.add_lap_record(1, _lap(2000, 1)) == 3
    assert ruleset.add_lap_record(1, _lap(3000, 1)) == 4
    assert ruleset.is_slot_done(1) is False

    results = ruleset.get_race_results()
    assert [(r.slots, r.position) for r in results] == [((0,), 1), ((1,), 2)]

    assert ruleset.add_lap_record(1, _lap(4500, 1)) == 5
    assert ruleset.is_slot_done(1) is True
    results = ruleset.get_race_results()
    assert [(r.slots, r.position) for r in results] == [((1,), 1), ((0,), 2)]
    assert len(list(ruleset.get_laps_iterable())) == 6

    ruleset.remove_lap_record(1, 4)
    assert ruleset.is_slot_done(1) is True
    assert len(list(ruleset.get_laps_iterable())) == 5
    results = ruleset.get_race_results()
    assert [(r.slots, r.position) for r in results] == [((0,), 1), ((1,), 2)]

    assert ruleset.add_lap_record(1, _lap(1000, 1)) == 6
    assert ruleset.is_slot_done(1) is True
    results = ruleset.get_race_results()
    assert [(r.slots, r.position) for r in results] == [((1,), 1), ((0,), 2)]
