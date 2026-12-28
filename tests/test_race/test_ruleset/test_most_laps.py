"""Behavioral unit tests for MostLapsRuleset."""

import pytest
from pulsarity._core.race.ruleset import SafeRaceFormat
from pulsarity._core.timing_interface.timer_interface import FullLapData
from pulsarity._native.rulesets.most_laps import MostLapsRuleset
from pulsarity.api.ruleset import SoloRulesetFields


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
    """Holeshot crossings outrank zero crossings and empty slots rank last."""
    ruleset = MostLapsRuleset(_fmt(holeshot=True))

    assert ruleset.is_slot_done(2) is False
    ruleset.add_lap_record(0, _lap(1000, 0))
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
    """Equal primary lap counts tie regardless of timestamps or splits."""
    ruleset = MostLapsRuleset(_fmt())

    ruleset.add_lap_record(0, _lap(3000, 0))
    ruleset.add_lap_record(0, _lap(6000, 0))
    ruleset.add_lap_record(0, _lap(7000, 0, timer_index=1))

    ruleset.add_lap_record(1, _lap(1000, 1))
    ruleset.add_lap_record(1, _lap(2000, 1))

    ruleset.add_lap_record(2, _lap(1000, 2))
    ruleset.add_lap_record(2, _lap(2000, 2, timer_index=1))
    ruleset.add_lap_record(2, _lap(3000, 2, timer_index=2))
    ruleset.add_lap_record(2, _lap(4000, 2, timer_index=3))

    results = ruleset.get_race_results()
    assert [r.position for r in results] == [1, 1, 3]
    assert {r.slots for r in results[:2]} == {(0,), (1,)}
    assert results[2].slots == (2,)


@pytest.mark.parametrize(
    ("unlimited_time", "overtime_sec", "expected_positions"),
    [
        pytest.param(False, 5, [1, 1], id="timed-overtime-enabled"),
        pytest.param(False, -1, [1, 1], id="unlimited-overtime-enabled"),
        pytest.param(False, 0, [1, 2], id="overtime-disabled"),
        pytest.param(True, 5, [1, 2], id="unlimited-race-ignores-overtime"),
    ],
)
def test_most_laps_overtime_convention_and_single_overtime_cap(
    unlimited_time: bool,
    overtime_sec: int,
    expected_positions: list[int],
) -> None:
    """First overtime lap counts only when enabled and second is always ignored."""
    ruleset = MostLapsRuleset(
        _fmt(
            race_time_sec=10,
            overtime_sec=overtime_sec,
            unlimited_time=unlimited_time,
        )
    )

    ruleset.add_lap_record(0, _lap(5000, 0))
    ruleset.add_lap_record(0, _lap(11000, 0))
    ruleset.add_lap_record(0, _lap(14000, 0))

    ruleset.add_lap_record(1, _lap(4000, 1))
    ruleset.add_lap_record(1, _lap(8000, 1))

    results = ruleset.get_race_results()
    assert [r.position for r in results] == expected_positions
    if expected_positions == [1, 1]:
        assert {r.slots for r in results} == {(0,), (1,)}
    else:
        assert [r.slots for r in results] == [(1,), (0,)]


def test_most_laps_removal_and_out_of_order_insertion() -> None:
    """Removing laps (including the only lap) and out-of-order inserts update ranks."""
    ruleset = MostLapsRuleset(_fmt())

    key0 = ruleset.add_lap_record(0, _lap(4000, 0))
    key1 = ruleset.add_lap_record(0, _lap(8000, 0))
    assert key0 is not None
    assert key1 is not None
    ruleset.add_lap_record(1, _lap(5000, 1))

    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
    ]

    ruleset.remove_lap_record(0, key0)
    results = ruleset.get_race_results()
    assert [r.position for r in results] == [1, 1]
    assert {r.slots for r in results} == {(0,), (1,)}

    ruleset.add_lap_record(1, _lap(2000, 1))
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]

    ruleset.remove_lap_record(0, key1)
    slot0 = ruleset.get_slot_result(0)
    assert slot0 is not None
    assert slot0.data is None
