"""100%-coverage unit tests for SoloLapsManager, _LapDataCollection, and SoloRuleset."""

from collections import defaultdict
from typing import override

import pytest
from pulsarity._core.race.metrics import CombinedMetrics, ConsecutiveMetric
from pulsarity._core.timing_interface.timer_manager import FullLapData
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
    return FullLapData(millis, slot, "timer", timer_index)


def _fmt(
    *,
    race_time_sec: int = 10,
    overtime_sec: int = 5,
    holeshot: bool = False,
    consecutive: int = 3,
) -> SafeRaceFormat[SoloRulesetFields]:
    """Create a SafeRaceFormat with SoloRulesetFields."""
    return SafeRaceFormat(
        stage_time_sec=1,
        random_stage_delay=0,
        unlimited_time=False,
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

    __meta__ = RulesetMeta(uid="dummy_solo", fields=SoloRulesetFields)

    def __init__(self, race_format: SafeRaceFormat[SoloRulesetFields]) -> None:
        """Initialize lap data defaultdict and base ruleset."""
        self._lap_data: dict[int, _ScoreManager] = defaultdict(
            lambda: _ScoreManager(race_format)
        )
        super().__init__(race_format)


def test_lap_data_collection_mapping_interface_and_removal() -> None:
    """Verify _LapDataCollection Mapping operations and KeyError on missing removal."""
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

    collection.remove_lap(2)
    assert len(collection) == 1

    with pytest.raises(KeyError, match="Key not stored in collection"):
        collection.remove_lap(99)


def test_solo_laps_manager_routing_overtime_and_split_records() -> None:
    """Verify lap routing across primary/split and main/overtime buckets."""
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

    # Main primary & split laps
    p1 = _lap(2000)
    s1 = _lap(5000, timer_index=1)
    manager.add_lap(0, p1)
    assert manager.get_last_valid_record() == p1

    manager.add_lap(1, s1)
    assert len(manager) == 2
    assert manager.get_last_valid_record() == s1
    assert manager.get_last_primary_lap() == p1
    assert manager.get_last_valid_primary_lap() == p1

    # Overtime split lap (before primary overtime)
    s_over = _lap(11000, timer_index=1)
    manager.add_lap(2, s_over)
    assert manager.get_last_valid_record() == s_over

    # Two overtime primary laps: only first counts as valid
    p_over1 = _lap(12000)
    p_over2 = _lap(15000)
    manager.add_lap(3, p_over1)
    manager.add_lap(4, p_over2)

    assert manager.get_last_primary_lap() == p_over2
    assert manager.get_last_valid_primary_lap() == p_over1
    assert manager.get_last_valid_record() == p_over1
    assert list(manager.primary_laps_iter()) == [p1, p_over1]
    assert len(manager.get_all_laps()) == 5

    # Metrics with and without holeshot (cached and invalidated on removal)
    assert manager.get_total_time_ms(holeshot=False) == 12000
    assert manager.get_total_time_ms(holeshot=True) == 10000
    assert manager.get_average_lap_time(holeshot=False) == 6000
    assert manager.get_average_lap_time(holeshot=True) == 10000
    assert manager.get_fastest_time(holeshot=False) == 2000
    assert manager.get_fastest_consecutive_metric(
        holeshot=False, consec_laps=2
    ) == ConsecutiveMetric(2, 12000)

    combined = manager.get_combined_metrics(holeshot=False, consec_laps=2)
    assert combined == CombinedMetrics(2, 12000, 6000, 2000, 2, 12000)
    # Second call hits cache
    assert manager.get_combined_metrics(holeshot=False, consec_laps=2) == combined

    # Removing a lap invalidates caches
    manager.remove_lap(4)
    assert len(manager.get_all_laps()) == 4


def test_solo_laps_manager_overtime_disabled() -> None:
    """Verify overtime laps are excluded from valid laps when overtime_sec == 0."""
    manager = _ScoreManager(_fmt(race_time_sec=10, overtime_sec=0))
    p_over = _lap(12000)
    manager.add_lap(0, p_over)

    assert manager.get_last_primary_lap() == p_over
    assert manager.get_last_valid_primary_lap() is None
    assert manager.get_last_valid_record() is None
    assert list(manager.primary_laps_iter()) == []


def test_solo_laps_manager_comparisons_and_hash() -> None:
    """Verify SoloLapsManager comparison dunders, NotImplemented, and hash."""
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
    assert low <= also_low
    assert high > low
    assert high >= also_low
    assert low.__eq__("other") is NotImplemented
    assert low.__ne__("other") is NotImplemented
    assert hash(low) != hash(also_low)


def test_solo_ruleset_ranking_ties_empty_slot_and_completion() -> None:
    """Verify SoloRuleset handles ties, empty slots, caching, and all_slots_finished."""
    ruleset = _DummySoloRuleset(_fmt(race_time_sec=4))

    # Access empty slot 2 so it exists with no laps
    assert ruleset.is_slot_done(2) is False

    # Slot 0 and slot 1 tie with 1 lap each (neither finished)
    ruleset.add_lap_record(0, _lap(1000, slot=0))
    ruleset.add_lap_record(1, _lap(1500, slot=1))
    assert ruleset.all_slots_finished() is False

    results = ruleset.get_race_results()
    assert len(results) == 3
    # Tied slots share position 1; empty slot 2 gets position 3 with data=None
    assert results[0].position == 1
    assert results[1].position == 1
    assert results[2].position == 3
    assert results[2].slots == (2,)
    assert results[2].data is None

    # Cached get_slot_result for present and absent slots
    slot0_result = ruleset.get_slot_result(0)
    assert slot0_result is not None
    assert slot0_result.data == SoloResultData(1, 1000, 1000, 1000, 1, 1000)
    assert ruleset.get_slot_result(99) is None

    # Finish all slots past race_time_sec * 1000
    ruleset.add_lap_record(0, _lap(5000, slot=0))
    ruleset.add_lap_record(1, _lap(5000, slot=1))
    ruleset.add_lap_record(2, _lap(5000, slot=2))
    assert ruleset.all_slots_finished() is True
