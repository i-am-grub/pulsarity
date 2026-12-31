"""Fastest Consecutive ruleset implementation."""

from collections import defaultdict
from typing import final, override

from pulsarity.api.localization import LocalizationKey
from pulsarity.api.ruleset import (
    RulesetMeta,
    SafeRaceFormat,
    SoloLapsManager,
    SoloRuleset,
    SoloRulesetFields,
    register_ruleset,
)


@final
class _FastestConsecLapsManager(SoloLapsManager):
    """Lap data manager with scoring based on fastest concecutive laps.

    This manager makes use of caching for calculated scores.
    """

    __slots__ = (
        "_consec_laps",
        "_holeshot",
        "_laps",
        "_metrics_cache",
        "_overtime_enabled",
        "_race_time_millis",
        "_score",
    )

    def __init__(self, format_: SafeRaceFormat[SoloRulesetFields]):
        super().__init__(format_)
        self._holeshot = format_.fields.holeshot
        self._consec_laps = format_.fields.consecutive

    @override
    def build_score(self):
        """Build the score for the fastest consecutive ruleset.

        The score is based on the following order:
        - The calculated consecutive base.
        - The time of the fastest consecutive laps.
        (inverted to make smaller timestamps ranked higher).
        """
        consec_base = 0
        consec_time = float("inf")

        metrics = self.get_combined_metrics(self._holeshot, self._consec_laps)
        if metrics is not None:
            consec_base = metrics.fastest_consec_base
            consec_time = metrics.fastest_consec_time_ms

        return (consec_base, -consec_time)


@register_ruleset
@final
class FastestConsecRuleset(SoloRuleset[SoloRulesetFields, _FastestConsecLapsManager]):
    """Ranks pilots by their fastest set of consecutive laps.

    Prioritizes pilots who complete the configured consecutive lap count,
    ordered by the shortest total time across those laps.
    """

    __slots__ = ("_cache", "_count", "_format", "_lap_data")

    __meta__ = RulesetMeta(
        uid="fastest_consec",
        fields=SoloRulesetFields,
        display_name_key=LocalizationKey("ruleset_fastest_consec_name"),
        description_key=LocalizationKey("ruleset_fastest_consec_description"),
    )

    def __init__(self, race_format: SafeRaceFormat[SoloRulesetFields]) -> None:
        self._lap_data: dict[int, _FastestConsecLapsManager] = defaultdict(
            lambda: _FastestConsecLapsManager(race_format)
        )
        super().__init__(race_format)
