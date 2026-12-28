"""Behavioral unit tests for FastestConsecRuleset."""

import pytest
from pulsarity._core.race.ruleset import SafeRaceFormat
from pulsarity._core.timing_interface.timer_interface import FullLapData
from pulsarity._native.rulesets.fastest_consec import FastestConsecRuleset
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
    race_time_sec: int = 30,
    overtime_sec: int = 5,
    unlimited_time: bool = False,
    holeshot: bool = False,
    consecutive: int = 3,
) -> SafeRaceFormat[SoloRulesetFields]:
    """Create a SafeRaceFormat for FastestConsecRuleset."""
    return SafeRaceFormat(
        0,
        0,
        unlimited_time,
        race_time_sec,
        overtime_sec,
        SoloRulesetFields(holeshot=holeshot, consecutive=consecutive),
    )


def test_fastest_consec_base_takes_precedence_over_window_time() -> None:
    """Higher consecutive base outranks a faster smaller lap count."""
    ruleset = FastestConsecRuleset(_fmt(consecutive=3))

    ruleset.add_lap_record(0, _lap(3000, 0))
    ruleset.add_lap_record(0, _lap(6000, 0))
    ruleset.add_lap_record(0, _lap(9000, 0))

    ruleset.add_lap_record(1, _lap(1000, 1))
    ruleset.add_lap_record(1, _lap(2000, 1))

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
        pytest.param((500, 1000, 3000, 5000), 1000, id="fastest-at-start"),
        pytest.param((2000, 2500, 3000, 6000), 1000, id="fastest-in-middle"),
        pytest.param((2000, 4000, 4400, 5000), 1000, id="fastest-at-end"),
    ],
)
def test_fastest_consec_sliding_window_positions(
    timestamps: tuple[int, ...], expected_window_ms: int
) -> None:
    """Sliding window finds the fastest consecutive stretch anywhere in the race."""
    ruleset = FastestConsecRuleset(_fmt(consecutive=2))
    for ms in timestamps:
        ruleset.add_lap_record(0, _lap(ms, 0))

    result = ruleset.get_slot_result(0)
    assert result is not None
    assert result.data is not None
    assert result.data.fastest_consec_base == 2
    assert result.data.fastest_consec_time_ms == expected_window_ms


def test_fastest_consec_holeshot_excludes_first_crossing() -> None:
    """Holeshot excludes the first crossing for both consecutive=1 and consecutive>1."""
    ruleset = FastestConsecRuleset(_fmt(holeshot=True, consecutive=2))

    # Slot 0: holeshot only -> no completed laps (ties with empty slot 2)
    ruleset.add_lap_record(0, _lap(500, 0))
    assert ruleset.is_slot_done(2) is False

    # Slot 1: holeshot at 1000, laps 2000ms + 1200ms -> 2-lap window = 3200ms
    ruleset.add_lap_record(1, _lap(1000, 1))
    ruleset.add_lap_record(1, _lap(3000, 1))
    ruleset.add_lap_record(1, _lap(4200, 1))

    results = ruleset.get_race_results()
    assert results[0].slots == (1,)
    assert results[0].position == 1
    assert results[0].data is not None
    assert results[0].data.fastest_consec_base == 2
    assert results[0].data.fastest_consec_time_ms == 3200
    assert [r.position for r in results[1:]] == [2, 2]
    assert {r.slots for r in results[1:]} == {(0,), (2,)}
    assert all(r.data is None for r in results[1:])


def test_fastest_consec_ties_ignore_splits_and_second_overtime() -> None:
    """Equal consecutive windows tie while splits and 2nd overtime laps are ignored."""
    ruleset = FastestConsecRuleset(
        _fmt(race_time_sec=10, overtime_sec=5, consecutive=2)
    )

    ruleset.add_lap_record(0, _lap(4000, 0))
    ruleset.add_lap_record(0, _lap(9000, 0))
    ruleset.add_lap_record(0, _lap(10500, 0))
    ruleset.add_lap_record(0, _lap(10600, 0))

    ruleset.add_lap_record(1, _lap(1000, 1, timer_index=1))
    ruleset.add_lap_record(1, _lap(3500, 1))
    ruleset.add_lap_record(1, _lap(6500, 1))

    results = ruleset.get_race_results()
    assert [r.position for r in results] == [1, 1]
    assert {r.slots for r in results} == {(0,), (1,)}


def test_fastest_consec_removal_and_out_of_order_insertion() -> None:
    """Removing laps (including only lap) and out-of-order inserts recompute rank."""
    ruleset = FastestConsecRuleset(
        _fmt(race_time_sec=10, overtime_sec=5, consecutive=2)
    )

    ruleset.add_lap_record(0, _lap(4000, 0))
    ruleset.add_lap_record(0, _lap(9000, 0))
    ot_key = ruleset.add_lap_record(0, _lap(10500, 0))
    assert ot_key is not None
    ruleset.add_lap_record(0, _lap(10600, 0))

    only_key = ruleset.add_lap_record(1, _lap(6500, 1))
    assert only_key is not None
    # Out-of-order earlier lap splits 6500 into 3500 + 3000 = 6500 (2-lap window)
    ruleset.add_lap_record(1, _lap(3500, 1))

    # Removing slot 0's first OT exposes 10600 (window 6600ms) -> slot 1 takes 1st
    ruleset.remove_lap_record(0, ot_key)
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]

    # Removing both laps from a single-lap slot resets data to None
    single_ruleset = FastestConsecRuleset(_fmt(consecutive=2))
    key = single_ruleset.add_lap_record(0, _lap(2000, 0))
    assert key is not None
    single_ruleset.remove_lap_record(0, key)
    slot0 = single_ruleset.get_slot_result(0)
    assert slot0 is not None
    assert slot0.data is None
