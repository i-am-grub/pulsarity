"""Unit tests for SoloLapsManager and SoloRuleset."""

from collections import defaultdict
from typing import ClassVar, override

import pytest
from pulsarity._core.race.metrics import CombinedMetrics, ConsecutiveMetric
from pulsarity._core.timing_interface.timer_interface import FullLapData
from pulsarity.api.localization import LocalizationKey
from pulsarity.api.ruleset import (
    RulesetMeta,
    SafeRaceFormat,
    SoloLapsManager,
    SoloResultData,
    SoloRuleset,
    SoloRulesetFields,
    _LapDataCollection,
)


def _lap(millis: int, *, slot: int = 0, timer_index: int = 0) -> FullLapData:
    """Create a FullLapData instance (timer_index=0 is PRIMARY, >0 is SPLIT)."""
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
    consecutive: int = 3,
) -> SafeRaceFormat[SoloRulesetFields]:
    """Create a SafeRaceFormat with SoloRulesetFields."""
    return SafeRaceFormat(
        stage_time_sec=1,
        random_stage_delay=0,
        unlimited_time=unlimited_time,
        race_time_sec=race_time_sec,
        overtime_sec=overtime_sec,
        fields=SoloRulesetFields(holeshot=holeshot, consecutive=consecutive),
    )


class _ScoreManager(SoloLapsManager):
    """Concrete SoloLapsManager scoring by primary lap count."""

    @override
    def build_score(self) -> int:
        """Score by primary lap count."""
        return self.get_num_laps(False)


class _DummySoloRuleset(SoloRuleset[SoloRulesetFields, _ScoreManager]):
    """Concrete SoloRuleset for testing caching, ties, and slot queries."""

    __meta__: ClassVar[RulesetMeta] = RulesetMeta(
        uid="dummy_solo",
        display_name_key=LocalizationKey("dummy_solo_name"),
        fields=SoloRulesetFields,
    )

    def __init__(self, race_format: SafeRaceFormat[SoloRulesetFields]) -> None:
        """Initialize lap data defaultdict and base ruleset."""
        self._lap_data: dict[int, _ScoreManager] = defaultdict(
            lambda: _ScoreManager(race_format)
        )
        super().__init__(race_format)


def test_solo_laps_manager_empty_state() -> None:
    """Empty SoloLapsManager reports zero laps and None metrics."""
    manager = _ScoreManager(_fmt(race_time_sec=10))

    assert len(manager) == 0
    assert manager.get_last_primary_lap() is None
    assert manager.get_last_valid_primary_lap() is None
    assert manager.get_last_valid_record() is None
    assert manager.get_total_time_ms() == 0
    assert manager.get_average_lap_time() is None
    assert manager.get_fastest_time() is None
    assert manager.get_fastest_consecutive_metric() is None
    assert manager.get_combined_metrics() is None


def test_solo_laps_manager_exact_race_time_boundary_is_main_time() -> None:
    """Lap at exact race_time_sec * 1000 is main-time; strictly greater is overtime."""
    ruleset = _DummySoloRuleset(_fmt(race_time_sec=10, overtime_sec=0))
    exact_lap = _lap(10_000)

    ruleset.add_lap_record(0, exact_lap)

    assert ruleset.is_slot_done(0) is False
    result = ruleset.get_slot_result(0)
    assert result is not None
    assert result.data is not None
    assert result.data.total_laps == 1

    # Strictly past race duration is overtime (and marks slot done)
    ruleset.add_lap_record(0, _lap(10_001))
    assert ruleset.is_slot_done(0) is True
    # Because overtime_sec == 0, the overtime lap is not counted in valid laps
    result_after = ruleset.get_slot_result(0)
    assert result_after is not None
    assert result_after.data is not None
    assert result_after.data.total_laps == 1


def test_solo_laps_manager_routes_primary_split_and_overtime_records() -> None:
    """Laps route across primary/split and main/overtime buckets with single OT cap."""
    manager = _ScoreManager(_fmt(race_time_sec=10))

    p1 = _lap(2000)
    s1 = _lap(5000, timer_index=1)
    manager.add_lap(0, p1)
    assert manager.get_last_valid_record() == p1

    manager.add_lap(1, s1)
    assert len(manager) == 2
    assert manager.get_last_valid_record() == s1
    assert manager.get_last_primary_lap() == p1
    assert manager.get_last_valid_primary_lap() == p1

    s_over = _lap(11000, timer_index=1)
    manager.add_lap(2, s_over)
    assert manager.get_last_valid_record() == s_over

    p_over1 = _lap(12000)
    p_over2 = _lap(15000)
    manager.add_lap(3, p_over1)
    manager.add_lap(4, p_over2)

    assert manager.get_last_primary_lap() == p_over2
    assert manager.get_last_valid_primary_lap() == p_over1
    assert manager.get_last_valid_record() == p_over1
    assert list(manager.primary_laps_iter()) == [p1, p_over1]
    assert len(manager.get_all_laps()) == 5


def test_solo_laps_manager_metrics_caching_and_invalidation_on_remove() -> None:
    """Removing a counted lap invalidates cached metrics and score."""
    manager = _ScoreManager(_fmt(race_time_sec=10))
    manager.add_lap(0, _lap(2000))
    manager.add_lap(1, _lap(12000))

    assert manager.get_total_time_ms(holeshot=False) == 12000
    assert manager.get_total_time_ms(holeshot=True) == 10000
    assert manager.get_average_lap_time(holeshot=False) == 6000
    assert manager.get_average_lap_time(holeshot=True) == 10000
    assert manager.get_fastest_time(holeshot=False) == 2000
    assert manager.get_fastest_consecutive_metric(
        holeshot=False, consec_laps=2
    ) == ConsecutiveMetric(2, 12000)
    assert manager.get_combined_metrics(
        holeshot=False, consec_laps=2
    ) == CombinedMetrics(2, 12000, 6000, 2000, 2, 12000)
    assert manager.get_score() == 2

    # Remove the counted overtime lap and confirm cached metrics & score recompute
    manager.remove_lap(1)
    assert manager.get_score() == 1
    assert manager.get_total_time_ms(holeshot=False) == 2000
    assert manager.get_combined_metrics(
        holeshot=False, consec_laps=2
    ) == CombinedMetrics(1, 2000, 2000, 2000, 1, 2000)


def test_solo_laps_manager_remove_missing_key_raises() -> None:
    """Removing an unknown lap key raises KeyError."""
    manager = _ScoreManager(_fmt())

    with pytest.raises(KeyError, match="Key not stored in collection"):
        manager.remove_lap(99)


def test_solo_laps_manager_overtime_disabled() -> None:
    """Overtime laps are excluded from valid laps when overtime_sec == 0."""
    manager = _ScoreManager(_fmt(race_time_sec=10, overtime_sec=0))
    p_over = _lap(12000)
    manager.add_lap(0, p_over)

    assert manager.get_last_primary_lap() == p_over
    assert manager.get_last_valid_primary_lap() is None
    assert manager.get_last_valid_record() is None
    assert list(manager.primary_laps_iter()) == []


def test_solo_laps_manager_comparisons() -> None:
    """SoloLapsManager compares by score and handles non-manager operands."""
    low = _ScoreManager(_fmt())
    also_low = _ScoreManager(_fmt())
    high = _ScoreManager(_fmt())

    low.add_lap(0, _lap(1000))
    also_low.add_lap(0, _lap(2000))
    high.add_lap(0, _lap(1000))
    high.add_lap(1, _lap(2000))

    assert low == also_low
    assert (low != also_low) is False
    assert low != high
    assert low < high
    assert not (high < low)
    assert low <= also_low
    assert not (high <= low)
    assert high > low
    assert not (low > high)
    assert high >= also_low
    assert not (low >= high)
    assert (low == "other") is False
    assert (low != "other") is True
    assert low in {low, high}


def test_solo_ruleset_ranking_ties_empty_slot_and_completion() -> None:
    """SoloRuleset shares tie positions, ranks empty slots last, and tracks done."""
    ruleset = _DummySoloRuleset(_fmt(race_time_sec=4))
    assert ruleset.all_slots_finished() is True

    # Access empty slot 2 so it exists with no laps
    assert ruleset.is_slot_done(2) is False
    ruleset.add_lap_record(0, _lap(1000, slot=0))
    ruleset.add_lap_record(1, _lap(1500, slot=1))
    assert ruleset.all_slots_finished() is False

    results = ruleset.get_race_results()
    assert len(results) == 3
    assert [r.position for r in results] == [1, 1, 3]
    assert {r.slots for r in results[:2]} == {(0,), (1,)}
    assert results[2].slots == (2,)
    assert results[2].data is None

    slot0_result = ruleset.get_slot_result(0)
    assert slot0_result is not None
    assert slot0_result.data == SoloResultData(1, 1000, 1000, 1000, 1, 1000)
    assert ruleset.get_slot_result(99) is None

    # Finish all slots past race_time_sec * 1000
    ruleset.add_lap_record(0, _lap(5000, slot=0))
    ruleset.add_lap_record(1, _lap(5000, slot=1))
    ruleset.add_lap_record(2, _lap(5000, slot=2))
    assert ruleset.all_slots_finished() is True


def test_lap_data_collection_mapping_protocol() -> None:
    """_LapDataCollection satisfies Mapping protocol (len, in, [], iter)."""
    collection = _LapDataCollection()
    lap_a = _lap(1000)
    lap_b = _lap(2000, timer_index=1)
    collection.primary_main[1] = lap_a
    collection.split_main[2] = lap_b

    assert len(collection) == 2
    assert 1 in collection
    assert 99 not in collection
    assert collection[1] == lap_a
    assert set(iter(collection)) == {1, 2}
    assert set(collection.laps_iter()) == {lap_a, lap_b}


def test_solo_ruleset_remove_lap_record_invalidates_cached_results() -> None:
    """Removing a lap record invalidates cached results and raises for missing keys."""
    ruleset = _DummySoloRuleset(_fmt(race_time_sec=10))
    key = ruleset.add_lap_record(0, _lap(1000, slot=0))
    assert key is not None
    ruleset.add_lap_record(0, _lap(2000, slot=0))
    ruleset.add_lap_record(1, _lap(1500, slot=1))

    assert [(r.slots, r.position) for r in ruleset.get_race_results()] == [
        ((0,), 1),
        ((1,), 2),
    ]

    ruleset.remove_lap_record(0, key)
    results = ruleset.get_race_results()
    assert [r.position for r in results] == [1, 1]
    assert {r.slots for r in results} == {(0,), (1,)}

    with pytest.raises(KeyError, match="Key not stored in collection"):
        ruleset.remove_lap_record(0, 999)
