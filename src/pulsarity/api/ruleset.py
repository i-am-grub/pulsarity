"""Custom ruleset building blocks."""

from abc import ABC, abstractmethod
from collections import ChainMap
from dataclasses import dataclass, field
from itertools import count
from typing import TYPE_CHECKING, NamedTuple, Self, override

from pulsarity._core.race import metrics
from pulsarity._core.race.metrics import (
    CombinedMetrics,
    ConsecutiveMetric,
    calculate_average_lap_time_ms,
    calculate_combined_metrics,
    calculate_fastest_consecutive_metric,
    calculate_fastest_time_ms,
    calculate_num_laps,
    calculate_total_time_ms,
)
from pulsarity._core.race.ruleset import (
    RaceRuleset,
    RulesetCustomFields,
    RulesetMeta,
    SafeRaceFormat,
    SlotResult,
    register_ruleset,
)
from pulsarity._core.timing_interface.timer_manager import FullLapData, TimerMode
from pulsarity._core.utils.collections import ValueSortedDict

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from _typeshed import SupportsAllComparisons, SupportsBool


__all__ = (
    "CombinedMetrics",
    "ConsecutiveMetric",
    "LapsManager",
    "RaceRuleset",
    "RulesetCustomFields",
    "RulesetMeta",
    "SafeRaceFormat",
    "SlotResult",
    "SoloResultData",
    "SoloRulsetFields",
    "calculate_average_lap_time_ms",
    "calculate_combined_metrics",
    "calculate_fastest_consecutive_metric",
    "calculate_fastest_time_ms",
    "calculate_num_laps",
    "calculate_total_time_ms",
    "register_ruleset",
)


class SoloResultData(NamedTuple):
    """Basic class for representing individual pilot race data."""

    total_laps: int
    total_time_ms: int
    average_lap_time_ms: int
    fastest_time_ms: int
    fastest_consec_base: int
    fastest_consec_time_ms: int


class LapsManager(ABC):
    """Helper abstract class to assist with storing lap data.

    This class automatically sorts lap data based on the `TimerMode` and
    implements convience comparsion methods to enable sorting based on the
    returned value by the `get_score` method (defined by the child inheriting
    from this class).
    """

    def __init__(self) -> None:
        """Class initalization."""
        self._primary_laps: ValueSortedDict[int, FullLapData] = ValueSortedDict()
        self._split_laps: ValueSortedDict[int, FullLapData] = ValueSortedDict()
        self._all_laps: ChainMap[int, FullLapData] = ChainMap(
            self._primary_laps,
            self._split_laps,
        )
        self._metrics_cache: dict[tuple[bool, int], CombinedMetrics | None] = {}

    def __len__(self) -> int:
        """The number of **primary** laps registered to the manager.

        This also enables the `__bool__` evaluation.
        """
        return self._primary_laps.__len__()

    def add_lap(self, key: int, lap: FullLapData) -> None:
        """Save a lap into the manager.

        Args:
            key: The key to save the lap with
            lap: The lap data
        """
        if lap.timer_mode is TimerMode.PRIMARY:
            self._primary_laps[key] = lap
        else:
            self._split_laps[key] = lap

        self._metrics_cache.clear()

    def remove_lap(self, key: int) -> None:
        """Removes a saved lap.

        Args:
            key: The lap key

        Raises:
            KeyError: When key not found
        """
        for map_ in self._all_laps.maps:
            try:
                map_.pop(key)
            except KeyError:
                continue
            break
        else:
            msg = "Key not stored in manager"
            raise KeyError(msg)

        self._metrics_cache.clear()

    def get_all_laps(self) -> Sequence[FullLapData]:
        """Gets all lap data.

        When planning to only iterate over the data,
        consider using `get_all_laps_iterable` for
        computational efficency instead.

        Returns:
            A sequence of lap data
        """
        return tuple(self._all_laps.values())

    def get_all_laps_iterable(self) -> Iterable[FullLapData]:
        """Gets an iterable that provides all lap data.

        Yields:
            The lap data
        """
        yield from self._all_laps.values()

    def get_last_primary_lap(self) -> FullLapData | None:
        """Get the lap data from the last primary lap.

        Returns:
            The lap data
        """
        if self._primary_laps:
            return self._primary_laps.values()[-1]
        return None

    def get_num_laps(self, holeshot: bool = False) -> int:
        """Get number of laps completed.

        Args:
            holeshot: Holeshot active, defaults to False

        Returns:
            _descriThe number of laps completedption_
        """
        return metrics.calculate_num_laps(self._primary_laps.values(), holeshot)

    def get_total_time_ms(self, holeshot: bool = False) -> int:
        """Get the total time.

        Args:
            holeshot: Holeshot active, defaults to False

        Returns:
            The total time
        """
        return metrics.calculate_total_time_ms(self._primary_laps.values(), holeshot)

    def get_average_lap_time(self, holeshot: bool = False) -> int | None:
        """Get the average lap time.

        Args:
            holeshot: Holeshot active, defaults to False

        Returns:
            The average time
        """
        return metrics.calculate_average_lap_time_ms(
            self._primary_laps.values(), holeshot
        )

    def get_fastest_time(self, holeshot: bool = False) -> int | None:
        """Get the fastest lap time.

        Args:
            holeshot: Holeshot active, defaults to False

        Returns:
            The time associated with the fastest lap
        """
        return metrics.calculate_fastest_time_ms(self._primary_laps.values(), holeshot)

    def get_fastest_consecutive_metric(
        self,
        holeshot: bool = False,
        consec_laps: int = 3,
    ) -> metrics.ConsecutiveMetric | None:
        """Get the fastest consecutive lap times.

        Uses `get_combined_metrics` to generate the metrics
        due to most of its logic is allocated to efficiently
        calculate fastest consecutive time.

        Args:
            holeshot: Holeshot active, defaults to False
            consec_laps: The max consecutive laps, defaults to 3

        Returns:
            A tuple of number of laps and the time associated with the laps
        """
        return metrics.calculate_fastest_consecutive_metric(
            self._primary_laps.values(), holeshot, consec_laps
        )

    def get_combined_metrics(
        self,
        holeshot: bool = False,
        consec_laps: int = 3,
    ) -> CombinedMetrics | None:
        """Generate multiple metrics at once.

        This function will cache metrics until a lap is added or
        removed from the manager.

        Includes the following:
        - number of laps completed
        - total time
        - average lap time
        - fastest lap time
        - consecutive lap base
        - fastest consecutive lap time

        Args:
            holeshot: Holeshot active, defaults to False
            consec_laps: The max consecutive laps, defaults to 3

        Returns:
            The calculated metrics
        """
        key = (holeshot, consec_laps)

        if key in self._metrics_cache:
            return self._metrics_cache[key]

        self._metrics_cache[key] = metrics.calculate_combined_metrics(
            self._primary_laps.values(), holeshot, consec_laps
        )

        return self._metrics_cache[key]

    @abstractmethod
    def get_score(self) -> SupportsAllComparisons:
        """Get the score of the manager based on the currently stored lap data.

        It is recommended to return a tuple to allow for scoring
        across multiple parameters in an order of significance
        (See tuple comparsions in Python)
        """

    @override
    def __eq__(self, other: object):
        if isinstance(other, LapsManager):
            return self.get_score() == other.get_score()
        return NotImplemented

    @override
    def __ne__(self, other: object):
        if isinstance(other, LapsManager):
            return self.get_score() != other.get_score()
        return NotImplemented

    def __lt__(self, other: Self) -> SupportsBool:
        """Less than operation."""
        return self.get_score() < other.get_score()

    def __le__(self, other: Self) -> SupportsBool:
        """Less than or equal operation."""
        return self.get_score() <= other.get_score()

    def __gt__(self, other: Self) -> SupportsBool:
        """Greater than operation."""
        return self.get_score() > other.get_score()

    def __ge__(self, other: Self) -> SupportsBool:
        """Greater than or equal operation."""
        return self.get_score() >= other.get_score()

    @override
    def __hash__(self):
        return object.__hash__(self)


@dataclass(frozen=True, slots=True)
class SoloRulsetFields(RulesetCustomFields):
    """Basic fields for solo racing."""

    holeshot: bool = field(default=False, metadata={"display_name": "Holeshot"})
    consecutive: int = field(default=3, metadata={"display_name": "Consecutive Laps"})


class SoloRuleset[T: SoloRulsetFields, U: LapsManager](
    RaceRuleset[T, SoloResultData], ABC
):
    """Abstract ruleset provided a baseline for solo race results.

    This ABC builds in automatic caching of calculated race results.
    """

    _lap_data: dict[int, U]

    def __init__(self, race_format: SafeRaceFormat[T]) -> None:
        self._format = race_format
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
        """Checks if a slot is done.

        Currently checks to see if the last primary laps is greater
        than the race time (overtime condition logic).
        """
        slot_data = self._lap_data[slot_num]
        last_lap = slot_data.get_last_primary_lap()
        if last_lap is not None:
            return last_lap.millis > self._race_time_millis
        return False

    @override
    def all_slots_finished(self):
        return all(self.is_slot_done(slot) for slot in self._lap_data)

    def _build_cache(self) -> None:
        """Builds the results cache.

        Makes use of the `_MostLapsManager`'s ability to be sorted
        against itself by each instance's current score.
        """
        sorted_slots = sorted(
            self._lap_data.items(), key=lambda pair: pair[1], reverse=True
        )

        pos, step = 0, 1
        prev_manager: U | None = None

        for slot_id, manager in sorted_slots:
            if manager == prev_manager:
                step += 1
            else:
                pos += step
                step = 1

            metrics = manager.get_combined_metrics(
                self._format.fields.holeshot, self._format.fields.consecutive
            )

            if metrics is None:
                self._cache[slot_id] = SlotResult(pos, (slot_id,), None)
            else:
                self._cache[slot_id] = SlotResult(
                    pos, (slot_id,), SoloResultData(*metrics)
                )

            prev_manager = manager

    def get_built_results(self) -> dict[int, SlotResult[SoloResultData]]:
        """Gets the results from the cache. If it doesn't exist, build it first."""
        if self._cache:
            return self._cache

        self._build_cache()

        return self._cache

    @override
    def get_race_results(self):
        return tuple(self.get_built_results().values())

    @override
    def get_slot_result(self, slot_num: int):
        return self.get_built_results().get(slot_num, None)

    @override
    def get_laps_iterable(self) -> Iterable[FullLapData]:
        for slot in self._lap_data.values():
            yield from slot.get_all_laps_iterable()
