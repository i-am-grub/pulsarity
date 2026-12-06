"""Most laps implementation."""

from collections import defaultdict
from typing import final, override

from pulsarity.api.ruleset import (
    LapsManager,
    RulesetMeta,
    SafeRaceFormat,
    SoloRuleset,
    SoloRulsetFields,
    register_ruleset,
)


@final
class _MostProgressManager(LapsManager):
    """Lap data manager with scoring based on laps completed in fastest time.

    This manager makes use of caching for calculated scores.
    """

    __slots__ = (
        "_all_laps",
        "_metrics_cache",
        "_primary_laps",
        "_score",
        "_split_laps",
    )

    def __init__(self):
        super().__init__()
        self._score = None

    @override
    def add_lap(self, key, lap) -> None:
        super().add_lap(key, lap)
        self._score = None

    @override
    def remove_lap(self, key) -> None:
        super().remove_lap(key)
        self._score = None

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
class MostProgressRuleset(SoloRuleset[SoloRulsetFields, _MostProgressManager]):
    """Ruleset to enforce the most laps in fastest time ruleset."""

    __slots__ = ("_cache", "_count", "_format", "_lap_data", "_race_time_millis")

    __meta__ = RulesetMeta(uid="most_laps_in_time", fields=SoloRulsetFields)

    def __init__(self, race_format: SafeRaceFormat[SoloRulsetFields]) -> None:
        self._lap_data: dict[int, _MostProgressManager] = defaultdict(
            _MostProgressManager
        )
        super().__init__(race_format)
