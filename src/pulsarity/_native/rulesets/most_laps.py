"""Most laps implementation."""

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import count
from typing import TYPE_CHECKING, final, override

from pulsarity.api.ruleset import (
    CombinedMetrics,
    LapsManager,
    RaceRuleset,
    RulesetCustomFields,
    RulesetMeta,
    SafeRaceFormat,
    SlotResult,
    SoloResultData,
    register_ruleset,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pulsarity._core.timing_interface.timer_manager import FullLapData


@final
class _MostLapsManager(LapsManager):
    """Lap data manager for a single slot."""

    __slots__ = ("_all_laps", "_metrics", "_primary_laps", "_score", "_split_laps")

    def __init__(self):
        super().__init__()
        self._score = None
        self._metrics = None

    @override
    def add_lap_cb(self, *_) -> None:  # ty: ignore[incompatible-method-override]
        self._score = None
        self._metrics = None

    @override
    def remove_lap_cb(self, *_) -> None:  # ty: ignore[incompatible-method-override]
        self._score = None
        self._metrics = None

    def get_metrics(
        self,
        holeshot: bool = False,
        consec_laps: int = 3,
    ) -> CombinedMetrics | None:
        """Gets the combined metrics.

        Args:
            holeshot: Holeshot active, defaults to False
            consec_laps: The max consecutive laps, defaults to 3

        Returns:
            The calculated metrics
        """
        if self._metrics is None:
            self._metrics = self.get_combined_metrics(holeshot, consec_laps)
        return self._metrics

    @override
    def get_score(self):
        """Return from cache or build slot score.

        The score is based on the following order:
        - Primary laps completed
        - Index of the timer who recorded the last split lap that proceeds
        the last recorded primary lap
        - The timestamp of the last recorded lap
        (inverted to make smaller timestamps ranked higher).

        Returns:
            The tuple containing the score
        """
        if self._score is not None:
            return self._score

        primary_laps = 0
        last_index = 0
        last_timestamp = float("inf")

        if self._primary_laps:
            primary_laps = len(self._primary_laps)
            last_lap = self._primary_laps.values()[-1]
            last_timestamp = last_lap.millis

        if self._split_laps:
            last_split = self._split_laps.values()[-1]

            if last_split.millis > last_timestamp:
                last_index = last_split.timer_index
                last_timestamp = last_split.millis

        self._score = (primary_laps, last_index, -last_timestamp)

        return self._score


@final
@dataclass(frozen=True, slots=True)
class _MostLapsFields(RulesetCustomFields):
    """Fields for MostLapsRuleset."""

    holeshot: bool = field(default=False, metadata={"display_name": "Holeshot"})
    consecutive: int = field(default=3, metadata={"display_name": "Consecutive Laps"})


@register_ruleset
@final
class MostLapsRuleset(RaceRuleset[_MostLapsFields, SoloResultData]):
    """Ruleset to enforce the most laps ruleset."""

    __slots__ = ("_cache", "_count", "_format", "_lap_data", "_race_time_millis")

    __meta__ = RulesetMeta(uid="most_laps", fields=_MostLapsFields)

    def __init__(self, race_format: SafeRaceFormat[_MostLapsFields]) -> None:
        self._format = race_format
        self._lap_data: dict[int, _MostLapsManager] = defaultdict(_MostLapsManager)
        self._cache: dict[int, SlotResult[SoloResultData]] = {}
        self._count = count()
        self._race_time_millis = self._format.race_time_sec * 1000

    @override
    def add_lap_record(self, slot: int, record: FullLapData):
        if self._format.overtime_sec == 0 and record.millis >= self._race_time_millis:
            return None

        id_ = next(self._count)
        self._lap_data[slot].add_lap(id_, record)
        self._cache.clear()
        return id_

    @override
    def remove_lap_record(self, slot: int, key: int) -> None:
        self._lap_data[slot].remove_lap(key)
        self._cache.clear()

    @override
    def is_slot_done(self, slot_num: int):
        slot_data = self._lap_data[slot_num]
        last_lap = slot_data.get_last_primary_lap()
        if last_lap is not None:
            return last_lap.millis > self._race_time_millis
        return False

    @override
    def all_slots_finished(self):
        return all(self.is_slot_done(slot) for slot in self._lap_data)

    def _get_cache(self) -> dict[int, SlotResult[SoloResultData]]:
        """Reads from the cache. If it doesn't exist, build it first.

        Makes use of the `_MostLapsManager`'s ability to be sorted
        against itself by each instance's current score.
        """
        if self._cache:
            return self._cache

        sorted_slots = sorted(
            self._lap_data.items(), key=lambda pair: pair[1], reverse=True
        )

        pos, step = 0, 1
        prev_manager: _MostLapsManager | None = None

        for slot_id, manager in sorted_slots:
            if manager == prev_manager:
                step += 1
            else:
                pos += step
                step = 1

            metrics = manager.get_metrics(
                self._format.fields.holeshot, self._format.fields.consecutive
            )

            if metrics:
                self._cache[slot_id] = SlotResult(
                    pos, (slot_id,), SoloResultData(*metrics)
                )
            else:
                self._cache[slot_id] = SlotResult(pos, (slot_id,), None)

            prev_manager = manager

        return self._cache

    @override
    def get_race_results(self):
        return tuple(self._get_cache().values())

    @override
    def get_slot_result(self, slot_num: int):
        return self._get_cache().get(slot_num, None)

    @override
    def get_laps_iterable(self) -> Iterable[FullLapData]:
        for slot in self._lap_data.values():
            yield from slot.get_all_laps_iterable()
