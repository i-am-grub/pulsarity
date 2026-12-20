"""Most Laps ruleset implementation."""

from collections import defaultdict
from typing import final, override

from pulsarity.api.ruleset import (
    RulesetMeta,
    SafeRaceFormat,
    SoloLapsManager,
    SoloRuleset,
    SoloRulsetFields,
    register_ruleset,
)


@final
class _MostProgressManager(SoloLapsManager):
    """Lap data manager with scoring based on number of laps completed.

    This manager makes use of caching for calculated scores.
    """

    __slots__ = (
        "_laps",
        "_metrics_cache",
        "_overtime_enabled",
        "_race_time_millis",
        "_score",
    )

    @override
    def build_score(self):
        """Build the score for the most progress ruleset.

        The score is based on the following order:
        - Primary laps completed. Even with holeshot is active,
        get the number of laps as if it wasn't active to rank pilots
        who have captured a holeshot above those who didn't.
        """
        return self.get_num_laps(False)


@register_ruleset
@final
class MostProgressRuleset(SoloRuleset[SoloRulsetFields, _MostProgressManager]):
    """Ruleset to enforce the most laps."""

    __slots__ = ("_cache", "_count", "_format", "_lap_data")

    __meta__ = RulesetMeta(uid="most_laps", fields=SoloRulsetFields)

    def __init__(self, race_format: SafeRaceFormat[SoloRulsetFields]) -> None:
        self._lap_data: dict[int, _MostProgressManager] = defaultdict(
            lambda: _MostProgressManager(race_format)
        )
        super().__init__(race_format)
