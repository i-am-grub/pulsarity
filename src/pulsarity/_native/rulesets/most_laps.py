"""Most laps implementation."""

from collections import defaultdict
from typing import final, override

from pulsarity.api.ruleset import (
    CombinedMetrics,
    LapsManager,
    RulesetMeta,
    SafeRaceFormat,
    SoloRuleset,
    SoloRulsetFields,
    register_ruleset,
)


@final
class _MostLapsManager(LapsManager):
    """Lap data manager with scoring based on number of laps completed.

    This manager makes use of caching for calculated metrics and scores.
    """

    __slots__ = ("_all_laps", "_metrics", "_primary_laps", "_score", "_split_laps")

    def __init__(self):
        super().__init__()
        self._score = None
        self._metrics = None

    @override
    def add_lap(self, key, lap) -> None:
        super().add_lap(key, lap)
        self._score = None
        self._metrics = None

    @override
    def remove_lap(self, key) -> None:
        super().remove_lap(key)
        self._score = None
        self._metrics = None

    @override
    def get_combined_metrics(
        self,
        holeshot: bool = False,
        consec_laps: int = 3,
    ) -> CombinedMetrics | None:
        """Gets the combined metrics.

        Overrides the base implementation to take advantage of caching.

        Args:
            holeshot: Holeshot active, defaults to False
            consec_laps: The max consecutive laps, defaults to 3

        Returns:
            The calculated metrics
        """
        if self._metrics is None:
            self._metrics = super().get_combined_metrics(holeshot, consec_laps)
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


@register_ruleset
@final
class MostLapsRuleset(SoloRuleset[SoloRulsetFields, _MostLapsManager]):
    """Ruleset to enforce the most laps ruleset."""

    __slots__ = ("_cache", "_count", "_format", "_lap_data", "_race_time_millis")

    __meta__ = RulesetMeta(uid="most_laps", fields=SoloRulsetFields)

    def __init__(self, race_format: SafeRaceFormat[SoloRulsetFields]) -> None:
        self._lap_data: dict[int, _MostLapsManager] = defaultdict(_MostLapsManager)
        super().__init__(race_format)

    @override
    def is_slot_done(self, slot_num: int):
        slot_data = self._lap_data[slot_num]
        last_lap = slot_data.get_last_primary_lap()
        if last_lap is not None:
            return last_lap.millis > self._race_time_millis
        return False
