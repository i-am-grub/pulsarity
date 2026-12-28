"""Behavioral unit tests for FastestLapRuleset."""

import pytest
from pulsarity._core.race.ruleset import SafeRaceFormat
from pulsarity._core.timing_interface.timer_interface import FullLapData
from pulsarity._native.rulesets.fastest_lap import FastestLapRuleset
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
    """Create a SafeRaceFormat for FastestLapRuleset."""
    return SafeRaceFormat(
        0,
        0,
        unlimited_time,
        race_time_sec,
        overtime_sec,
        SoloRulesetFields(holeshot=holeshot),
    )


def test_fastest_lap_without_holeshot_counts_first_crossing() -> None:
    """Without holeshot, the first crossing counts as lap 1."""
    ruleset = FastestLapRuleset(_fmt(holeshot=False))
    assert ruleset.is_slot_done(2) is False
    ruleset.add_lap_record(0, _lap(1000, 0))
    ruleset.add_lap_record(1, _lap(2000, 1))
    ruleset.add_lap_record(1, _lap(3500, 1))

    results = ruleset.get_race_results()
    assert [(r.slots, r.position) for r in results] == [
        ((0,), 1),
        ((1,), 2),
        ((2,), 3),
    ]


def test_fastest_lap_with_holeshot_excludes_first_crossing() -> None:
    """With holeshot, a single crossing yields no completed lap and ties empty slots."""
    ruleset = FastestLapRuleset(_fmt(holeshot=True))
    assert ruleset.is_slot_done(2) is False
    ruleset.add_lap_record(0, _lap(1000, 0))
    ruleset.add_lap_record(1, _lap(2000, 1))
    ruleset.add_lap_record(1, _lap(3500, 1))

    results = ruleset.get_race_results()
    assert results[0].slots == (1,)
    assert results[0].position == 1
    assert [r.position for r in results[1:]] == [2, 2]
    assert {r.slots for r in results[1:]} == {(0,), (2,)}


def test_fastest_lap_ties_share_position() -> None:
    """Equal fastest lap times share the same position."""
    ruleset = FastestLapRuleset(_fmt())

    ruleset.add_lap_record(0, _lap(3000, 0))
    ruleset.add_lap_record(0, _lap(4500, 0))
    ruleset.add_lap_record(1, _lap(1500, 1))
    ruleset.add_lap_record(2, _lap(2000, 2))

    results = ruleset.get_race_results()
    assert [r.position for r in results] == [1, 1, 3]
    assert {r.slots for r in results[:2]} == {(0,), (1,)}
    assert results[2].slots == (2,)


def test_fastest_lap_overtime_and_split_laps() -> None:
    """First overtime lap counts, while second overtime and split laps are ignored."""
    ruleset = FastestLapRuleset(_fmt(race_time_sec=10, overtime_sec=5))

    ruleset.add_lap_record(0, _lap(9500, 0))
    ruleset.add_lap_record(0, _lap(10500, 0))
    ruleset.add_lap_record(0, _lap(10700, 0))

    ruleset.add_lap_record(1, _lap(9000, 1))
    ruleset.add_lap_record(1, _lap(9100, 1, timer_index=1))
    ruleset.add_lap_record(1, _lap(10200, 1))

    results = ruleset.get_race_results()
    assert [(r.slots, r.position) for r in results] == [((0,), 1), ((1,), 2)]
    assert results[0].data is not None
    assert results[0].data.fastest_time_ms == 1000


def test_fastest_lap_removal_recomputes_ranking() -> None:
    """Removing a slot's fastest lap or only lap recomputes rankings cleanly."""
    ruleset = FastestLapRuleset(_fmt())

    ruleset.add_lap_record(0, _lap(3000, 0))
    fast_key = ruleset.add_lap_record(0, _lap(4000, 0))
    only_key = ruleset.add_lap_record(1, _lap(2000, 1))
    assert fast_key is not None
    assert only_key is not None

    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
    ]

    ruleset.remove_lap_record(0, fast_key)
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]

    ruleset.remove_lap_record(1, only_key)
    slot1 = ruleset.get_slot_result(1)
    assert slot1 is not None
    assert slot1.data is None


def test_fastest_lap_out_of_order_insertion_splits_lap() -> None:
    """Inserting an earlier lap out of order splits the interval and updates fastest."""
    ruleset = FastestLapRuleset(_fmt())
    ruleset.add_lap_record(0, _lap(3000, 0))
    ruleset.add_lap_record(1, _lap(2000, 1))

    ruleset.add_lap_record(0, _lap(1500, 0))

    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
    ]


@pytest.mark.parametrize(
    ("overtime_sec", "unlimited_time", "expected_fastest"),
    [
        pytest.param(0, False, 9000, id="overtime-disabled"),
        pytest.param(-1, False, 1500, id="unlimited-overtime-enabled"),
        pytest.param(5, True, 9000, id="unlimited-race-ignores-overtime"),
    ],
)
def test_fastest_lap_overtime_modes(
    overtime_sec: int, unlimited_time: bool, expected_fastest: int
) -> None:
    """Overtime laps contribute to fastest lap only when overtime is enabled."""
    ruleset = FastestLapRuleset(
        _fmt(
            race_time_sec=10,
            overtime_sec=overtime_sec,
            unlimited_time=unlimited_time,
        )
    )
    ruleset.add_lap_record(0, _lap(9000, 0))
    ruleset.add_lap_record(0, _lap(10500, 0))

    result = ruleset.get_slot_result(0)
    assert result is not None
    assert result.data is not None
    assert result.data.fastest_time_ms == expected_fastest
