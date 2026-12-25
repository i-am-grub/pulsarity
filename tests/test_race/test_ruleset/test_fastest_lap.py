"""Behavioral unit tests for FastestLapRuleset."""

import pytest
from pulsarity._core.race.ruleset import SafeRaceFormat
from pulsarity._core.timing_interface.timer_manager import FullLapData
from pulsarity._native.rulesets.fastest_lap import FastestLapRuleset
from pulsarity.api.ruleset import SoloRulesetFields


def _lap(millis: int, slot: int, timer_index: int = 0) -> FullLapData:
    """Create a FullLapData record."""
    return FullLapData(millis, slot, "timer", timer_index)


def _fmt(
    *,
    race_time_sec: int = 10,
    overtime_sec: int = 5,
    holeshot: bool = False,
) -> SafeRaceFormat[SoloRulesetFields]:
    """Create a SafeRaceFormat for FastestLapRuleset."""
    return SafeRaceFormat(
        0,
        0,
        False,
        race_time_sec,
        overtime_sec,
        SoloRulesetFields(holeshot=holeshot),
    )


@pytest.mark.parametrize(
    ("holeshot", "expected_order"),
    [
        # Without holeshot: slot 0 fastest=1000ms (1st crossing), slot 1=1500ms
        pytest.param(False, [(0,), (1,), (2,)], id="no-holeshot"),
        # With holeshot: slot 0 only has 1 crossing -> no completed lap (ties with 2);
        # slot 1 has lap 1000..2500 -> 1500ms and takes 1st.
        pytest.param(True, [(1,), (0,), (2,)], id="holeshot-excludes-first-crossing"),
    ],
)
def test_fastest_lap_holeshot_behavior(
    holeshot: bool, expected_order: list[tuple[int, ...]]
) -> None:
    """Verify holeshot excludes the first crossing from fastest-lap scoring."""
    ruleset = FastestLapRuleset(_fmt(holeshot=holeshot))

    # Empty slot 2
    assert ruleset.is_slot_done(2) is False
    # Slot 0: single crossing at 1000ms
    ruleset.add_lap_record(0, _lap(1000, 0))
    # Slot 1: crossings at 2000ms and 3500ms (lap 2 = 1500ms)
    ruleset.add_lap_record(1, _lap(2000, 1))
    ruleset.add_lap_record(1, _lap(3500, 1))

    results = ruleset.get_race_results()
    if holeshot:
        assert results[0].slots == expected_order[0]
        assert results[0].position == 1
        assert [r.position for r in results[1:]] == [2, 2]
        assert {r.slots for r in results[1:]} == {(0,), (2,)}
    else:
        assert [r.slots for r in results] == expected_order
        assert [r.position for r in results] == [1, 2, 3]


def test_fastest_lap_ties_share_position() -> None:
    """Verify equal fastest lap times share the same position."""
    ruleset = FastestLapRuleset(_fmt())

    # Slot 0: laps 3000ms, 1500ms -> fastest 1500ms
    ruleset.add_lap_record(0, _lap(3000, 0))
    ruleset.add_lap_record(0, _lap(4500, 0))

    # Slot 1: lap 1500ms -> fastest 1500ms
    ruleset.add_lap_record(1, _lap(1500, 1))

    # Slot 2: lap 2000ms -> fastest 2000ms
    ruleset.add_lap_record(2, _lap(2000, 2))

    results = ruleset.get_race_results()
    assert [r.position for r in results] == [1, 1, 3]
    assert results[2].slots == (2,)


def test_fastest_lap_overtime_and_split_laps() -> None:
    """Verify first overtime lap counts, second overtime and split laps are ignored."""
    ruleset = FastestLapRuleset(_fmt(race_time_sec=10, overtime_sec=5))

    # Slot 0: main lap 9500ms, 1st overtime at 10500ms (1000ms lap!),
    # 2nd overtime at 10700ms (200ms lap - must be ignored)
    ruleset.add_lap_record(0, _lap(9500, 0))
    ruleset.add_lap_record(0, _lap(10500, 0))
    ruleset.add_lap_record(0, _lap(10700, 0))

    # Slot 1: main lap 9000ms, split at 9100ms (ignored), 1st overtime at 9800+500
    ruleset.add_lap_record(1, _lap(9000, 1))
    ruleset.add_lap_record(1, _lap(9100, 1, timer_index=1))
    ruleset.add_lap_record(1, _lap(10200, 1))  # 1200ms lap

    results = ruleset.get_race_results()
    assert [(r.slots, r.position) for r in results] == [((0,), 1), ((1,), 2)]
    assert results[0].data is not None
    assert results[0].data.fastest_time_ms == 1000


def test_fastest_lap_removal_and_out_of_order_insertion() -> None:
    """Verify removing or inserting laps out of order recomputes fastest lap."""
    ruleset = FastestLapRuleset(_fmt())

    # Slot 0: 3000ms, then 1000ms (fastest=1000ms)
    ruleset.add_lap_record(0, _lap(3000, 0))
    fast_key = ruleset.add_lap_record(0, _lap(4000, 0))
    assert fast_key is not None

    # Slot 1: 2000ms (fastest=2000ms)
    only_key = ruleset.add_lap_record(1, _lap(2000, 1))
    assert only_key is not None

    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
    ]

    # Removing slot 0's fastest lap leaves 3000ms -> slot 1 takes 1st
    ruleset.remove_lap_record(0, fast_key)
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((1,), 1),
        ((0,), 2),
    ]

    # Out-of-order lap at 1500ms splits slot 0's 3000ms into two 1500ms laps -> 1st
    ruleset.add_lap_record(0, _lap(1500, 0))
    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
    ]

    # Removing slot 1's only lap leaves it with no data
    ruleset.remove_lap_record(1, only_key)
    slot1 = ruleset.get_slot_result(1)
    assert slot1 is not None
    assert slot1.data is None
