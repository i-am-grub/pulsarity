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
class _FastestConsecLapsManager(LapsManager):
    """Lap data manager with scoring based on fastest concecutive laps.

    This manager makes use of caching for calculated scores.
    """

    __slots__ = (
        "_all_laps",
        "_consec_laps",
        "_holeshot",
        "_metrics_cache",
        "_primary_laps",
        "_score",
        "_split_laps",
    )

    def __init__(self, holeshot: bool = False, consec_laps: int = 3):
        super().__init__()
        self._score = None
        self._holeshot = holeshot
        self._consec_laps = consec_laps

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
        - The number of number of consecutive laps scored against
        - The consecutive lap time (inverted to make smaller timestamps ranked higher)

        Returns:
            The tuple containing the score
        """
        if self._score is not None:
            return self._score

        consec_base = 0
        consec_time = float("inf")

        metrics = self.get_combined_metrics(self._holeshot, self._consec_laps)
        if metrics is not None:
            consec_base = metrics.fastest_consec_base
            consec_time = metrics.fastest_consec_time_ms

        self._score = (consec_base, -consec_time)

        return self._score


@register_ruleset
@final
class FastestConsecRuleset(SoloRuleset[SoloRulsetFields, _FastestConsecLapsManager]):
    """Ruleset to enforce the fastest consecutive ruleset."""

    __slots__ = ("_cache", "_count", "_format", "_lap_data", "_race_time_millis")

    __meta__ = RulesetMeta(uid="most_laps", fields=SoloRulsetFields)

    def __init__(self, race_format: SafeRaceFormat[SoloRulsetFields]) -> None:
        self._lap_data: dict[int, _FastestConsecLapsManager] = defaultdict(
            _FastestConsecLapsManager
        )
        super().__init__(race_format)
