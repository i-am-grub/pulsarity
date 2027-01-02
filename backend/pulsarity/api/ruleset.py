"""Custom race ruleset building blocks and lap metrics helpers.

Implement ``RaceRuleset`` or ``SoloRuleset`` subclasses decorated with
``@register_ruleset`` and compute standard statistics using the
``calculate_*`` helpers.

Lifecycle & Performance Invariants:
    - Exact lifecycle call order per race: ``__init__(race_format)`` ->
      ``add_lap_record(...)`` / ``remove_lap_record(...)`` ->
      ``is_slot_done(...)`` / ``all_slots_finished()`` ->
      ``get_slot_result(...)`` / ``get_race_results()``.
    - Ruleset methods run on the main ``asyncio`` event loop during live
      timing; keep lap evaluation fast and non-blocking.
    - Attach custom per-race fields via ``RulesetMeta(..., fields=...)`` using
      a ``@field_schema`` subclass of ``RulesetCustomFields``.

Example:
    ```python
    from pulsarity.api.localization import LocalizationNamespace
    from pulsarity.api.ruleset import (
        RulesetMeta,
        SoloRuleset,
        SoloRulesetFields,
        register_ruleset,
    )

    l10n = LocalizationNamespace("my_ruleset")


    @register_ruleset
    class MyRuleset(SoloRuleset[SoloRulesetFields]):
        __meta__ = RulesetMeta(
            uid="my_ruleset",
            display_name_key=l10n.key("ruleset_name"),
            fields=SoloRulesetFields,
        )
    ```

Documentation:
    Run ``pulsarity docs ruleset`` for the full guide.
"""

from abc import ABC, abstractmethod
from collections import ChainMap
from collections.abc import Mapping, Sized
from itertools import count
from typing import TYPE_CHECKING, ClassVar, NamedTuple, Self, final, override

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
from pulsarity._core.timing_interface.timer_interface import FullLapData, TimerMode
from pulsarity._core.utils.collections import ValueSortedDict
from pulsarity.api.fields import (
    bool_field as _bool_field,
)
from pulsarity.api.fields import (
    field_schema as _field_schema,
)
from pulsarity.api.fields import (
    int_field as _int_field,
)
from pulsarity.api.localization import LocalizationKey as _LocalizationKey

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from _typeshed import SupportsAllComparisons, SupportsBool


__all__ = (
    "CombinedMetrics",
    "ConsecutiveMetric",
    "FullLapData",
    "RaceRuleset",
    "RulesetCustomFields",
    "RulesetMeta",
    "SafeRaceFormat",
    "SlotResult",
    "SoloLapsManager",
    "SoloResultData",
    "SoloRuleset",
    "SoloRulesetFields",
    "TimerMode",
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


@final
class _LapDataCollection(Mapping[int, FullLapData]):
    """A collection to store different types of lapp data.

    - Primary timer standard laps
    - Primary timer overtime laps
    - Split timer standard laps
    - Split timer overtime laps
    """

    __marker = object()

    __slots__ = ("_lap_map", "primary_main", "primary_over", "split_main", "split_over")

    def __init__(self) -> None:
        self.primary_main: ValueSortedDict[int, FullLapData] = ValueSortedDict()
        self.primary_over: ValueSortedDict[int, FullLapData] = ValueSortedDict()
        self.split_main: ValueSortedDict[int, FullLapData] = ValueSortedDict()
        self.split_over: ValueSortedDict[int, FullLapData] = ValueSortedDict()
        self._lap_map: ChainMap[int, FullLapData] = ChainMap(
            self.primary_main, self.primary_over, self.split_main, self.split_over
        )

    @override
    def __len__(self):
        return self._lap_map.__len__()

    @override
    def __contains__(self, x):
        return self._lap_map.__contains__(x)

    @override
    def __getitem__(self, x):
        return self._lap_map.__getitem__(x)

    @override
    def __iter__(self):
        return self._lap_map.__iter__()

    def remove_lap(self, key: int) -> None:
        """Removes a saved lap.

        Args:
            key: The lap key

        Raises:
            KeyError: When key not found
        """
        for map_ in self._lap_map.maps:
            if map_.pop(key, self.__marker) is not self.__marker:
                break
        else:
            msg = "Key not stored in collection"
            raise KeyError(msg)

    def laps_iter(self) -> Iterable[FullLapData]:
        return self._lap_map.values()


class _MetricsKey(NamedTuple):
    holeshot: bool
    consec_laps: int


class SoloLapsManager(Sized, ABC):
    """Helper abstract class to assist with storing lap data.

    This class automatically sorts lap data based on the `TimerMode` and
    implements convience comparsion methods to enable sorting based on the
    returned value by the `get_score` method (defined by the child inheriting
    from this class).
    """

    def __init__(self, format_: SafeRaceFormat[RulesetCustomFields]) -> None:
        """Class initalization."""
        self._laps = _LapDataCollection()
        self._metrics_cache: dict[_MetricsKey, CombinedMetrics | None] = {}
        self._overtime_enabled = format_.overtime_enabled
        self._race_time_millis = format_.race_time_sec * 1000
        self._score = None

    @override
    def __len__(self):
        """The number of **primary** laps registered to the manager.

        This also enables the `__bool__` evaluation.
        """
        return self._laps.__len__()

    def add_lap(self, key: int, lap: FullLapData) -> None:
        """Save a lap into the lap collection.

        Args:
            key: The key to save the lap with
            lap: The lap data
        """
        primary = lap.timer_mode is TimerMode.PRIMARY
        overtime = lap.millis > self._race_time_millis

        if primary:
            if overtime:
                self._laps.primary_over[key] = lap
            else:
                self._laps.primary_main[key] = lap

        elif overtime:
            self._laps.split_over[key] = lap

        else:
            self._laps.split_main[key] = lap

        self._score = None
        self._metrics_cache.clear()

    def remove_lap(self, key: int) -> None:
        """Removes a saved lap.

        Args:
            key: The lap key

        Raises:
            KeyError: When key not found
        """
        self._laps.remove_lap(key)
        self._score = None
        self._metrics_cache.clear()

    def get_all_laps(self) -> Sequence[FullLapData]:
        """Gets all lap data.

        When planning to only iterate over the data,
        consider using `get_all_laps_iterable` for
        computational efficency instead.

        Returns:
            A sequence of lap data
        """
        return tuple(self._laps.laps_iter())

    def get_all_laps_iterable(self) -> Iterable[FullLapData]:
        """Gets an iterable that provides all lap data.

        Returns:
            The lap data iterator
        """
        return self._laps.laps_iter()

    def primary_laps_iter(self) -> Iterable[FullLapData]:
        """Iterable of FullLapData.

        Note:
            If multiple overtime laps are entered, only the first lap is included
            in the iteration.
        """
        yield from self._laps.primary_main.values()
        if self._overtime_enabled and self._laps.primary_over:
            yield self._laps.primary_over.values()[0]

    def get_last_primary_lap(self) -> FullLapData | None:
        """Get the lap data for the last primary lap.

        Note:
            This function will return overtime laps even if
            overtime is not enabled.

        Returns:
            The lap data
        """
        if self._laps.primary_over:
            return self._laps.primary_over.values()[-1]

        if self._laps.primary_main:
            return self._laps.primary_main.values()[-1]

        return None

    def get_last_valid_primary_lap(self) -> FullLapData | None:
        """Get the lap data for the last valid primary lap.

        Note:
            If multiple overtime laps are entered, only the first overtime
            lap is considered if overtime is enabled.

        Returns:
            The lap data
        """
        if self._overtime_enabled and self._laps.primary_over:
            return self._laps.primary_over.values()[0]

        if self._laps.primary_main:
            return self._laps.primary_main.values()[-1]

        return None

    def get_last_valid_record(self) -> FullLapData | None:
        """Gets the last lap record (primary or split) recorded.

        Note:
            Only records within the race/overtime duration are considered.

        Returns:
            The lap data
        """
        if self._overtime_enabled:
            if self._laps.primary_over:
                return self._laps.primary_over.values()[0]

            if self._laps.split_over:
                return self._laps.split_over.values()[-1]

        if self._laps.primary_main:
            last_primary = self._laps.primary_main.values()[-1]

            if self._laps.split_main:
                last_split = self._laps.split_main.values()[-1]
                return max(last_primary, last_split)

            return last_primary

        return None

    def get_num_laps(self, holeshot: bool = False) -> int:
        """Get number of laps completed.

        Note:
            Only records within the race/overtime duration are considered.

        Args:
            holeshot: Holeshot active, defaults to False

        Returns:
            The number of laps completedption
        """
        num_primary_laps = len(self._laps.primary_main)
        num_primary_laps += self._overtime_enabled and bool(self._laps.primary_over)
        num_primary_laps -= holeshot
        return max(num_primary_laps, 0)

    def get_total_time_ms(self, holeshot: bool = False) -> int:
        """Get the total time.

        Args:
            holeshot: Holeshot active, defaults to False

        Returns:
            The total time
        """
        last_lap = self.get_last_valid_primary_lap()

        if last_lap is not None:
            last_time = last_lap.millis

            if holeshot:
                first_lap = self._laps.primary_main.values()[0]
                return last_time - first_lap.millis

            return last_time

        return 0

    def get_average_lap_time(self, holeshot: bool = False) -> int | None:
        """Get the average lap time.

        Args:
            holeshot: Holeshot active, defaults to False

        Returns:
            The average time
        """
        total_time = self.get_total_time_ms(holeshot)
        num_laps = self.get_num_laps(holeshot)

        if total_time and num_laps:
            return total_time // num_laps

        return None

    def get_fastest_time(self, holeshot: bool = False) -> int | None:
        """Get the fastest lap time.

        Args:
            holeshot: Holeshot active, defaults to False

        Returns:
            The time associated with the fastest lap
        """
        return metrics.calculate_fastest_time_ms(self.primary_laps_iter(), holeshot)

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
            self.primary_laps_iter(), holeshot, consec_laps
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
        key = _MetricsKey(holeshot, consec_laps)

        if key not in self._metrics_cache:
            self._metrics_cache[key] = metrics.calculate_combined_metrics(
                self.primary_laps_iter(), holeshot, consec_laps
            )

        return self._metrics_cache[key]

    def get_score(self) -> SupportsAllComparisons:
        """Get the score of the manager based on the currently stored lap data."""
        if not self._score:
            self._score = self.build_score()
        return self._score

    @abstractmethod
    def build_score(self) -> SupportsAllComparisons:
        """Build the score for the manager based on the stored laps.

        It is recommended to return a tuple to allow for scoring
        across multiple parameters in an order of significance
        (See tuple comparsions in Python)
        """

    @override
    def __eq__(self, other: object):
        if isinstance(other, SoloLapsManager):
            return self.get_score() == other.get_score()
        return NotImplemented

    @override
    def __ne__(self, other: object):
        if isinstance(other, SoloLapsManager):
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


@_field_schema
class SoloRulesetFields(RulesetCustomFields):
    """Basic fields for solo racing."""

    holeshot: bool = _bool_field(
        default=False,
        display_name_key=_LocalizationKey("ruleset_field_holeshot_name"),
    )
    consecutive: int = _int_field(
        default=3,
        display_name_key=_LocalizationKey("ruleset_field_consecutive_name"),
        min=1,
    )


class SoloRuleset[T: SoloRulesetFields, U: SoloLapsManager](
    RaceRuleset[T, SoloResultData], ABC
):
    """Convenience base ruleset providing a baseline for solo race results.

    Subclasses initialize `_lap_data`, define `__meta__: ClassVar[RulesetMeta]`,
    and inherit automatic caching of calculated race results.
    """

    _meta__: ClassVar[RulesetMeta]

    _lap_data: dict[int, U]

    def __init__(self, race_format: SafeRaceFormat[T]) -> None:
        """Initialize solo ruleset state and result cache.

        Args:
            race_format: The active race format.
        """
        self._format = race_format
        self._cache: dict[int, SlotResult[SoloResultData]] = {}
        self._count = count()

    @override
    def add_lap_record(self, slot: int, record: FullLapData):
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
            return last_lap.millis > self._format.race_time_sec * 1000
        return False

    @override
    def all_slots_finished(self):
        return all(self.is_slot_done(slot) for slot in self._lap_data)

    def _build_cache(self) -> None:
        """Builds the results cache.

        Exploits `SoloLapsManager`'s ability to be sorted
        based on each instance's score.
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

    def get_generated_results(self) -> dict[int, SlotResult[SoloResultData]]:
        """Gets the results from the cache. If it doesn't exist, build it first."""
        if not self._cache:
            self._build_cache()
        return self._cache

    @override
    def get_race_results(self):
        return tuple(self.get_generated_results().values())

    @override
    def get_slot_result(self, slot_num: int):
        return self.get_generated_results().get(slot_num, None)

    @override
    def get_laps_iterable(self) -> Iterable[FullLapData]:
        for slot in self._lap_data.values():
            yield from slot.get_all_laps_iterable()
