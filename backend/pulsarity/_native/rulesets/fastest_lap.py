"""Fastest Lap ruleset implementation."""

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
class _FastestLapManager(SoloLapsManager):
    """Lap data manager with scoring based on number of laps completed.

    This manager makes use of caching for calculated scores.
    """

    __slots__ = (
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

    @override
    def build_score(self):
        """Build the score for the fastest lap ruleset.

        The score is based on the following order:
        - The lap fastest lap time
        (inverted to make smaller timestamps ranked higher).
        """
        lap_time = self.get_fastest_time(self._holeshot)
        if lap_time is None:
            lap_time = float("inf")
        return -lap_time


@register_ruleset
@final
class FastestLapRuleset(SoloRuleset[SoloRulesetFields, _FastestLapManager]):
    """Ranks pilots by their single fastest lap time."""

    __slots__ = ("_cache", "_count", "_format", "_lap_data")

    __meta__ = RulesetMeta(
        uid="fastest_lap",
        fields=SoloRulesetFields,
        display_name_key=LocalizationKey("ruleset_fastest_lap_name"),
        description_key=LocalizationKey("ruleset_fastest_lap_description"),
    )

    def __init__(self, race_format: SafeRaceFormat[SoloRulesetFields]) -> None:
        self._lap_data: dict[int, _FastestLapManager] = defaultdict(
            lambda: _FastestLapManager(race_format)
        )
        super().__init__(race_format)
