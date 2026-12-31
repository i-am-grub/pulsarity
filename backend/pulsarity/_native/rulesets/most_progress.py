"""Most Progress ruleset implementation."""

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
class _MostProgressManager(SoloLapsManager):
    """Lap data manager with scoring based on laps completed in fastest time.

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
        - Primary laps completed
        - Index of the timer who recorded the last split lap that proceeds
        the last recorded primary lap
        - The timestamp of the last recorded lap
        (inverted to make smaller timestamps ranked higher).
        """
        primary_laps = self.get_num_laps(False)
        last_index = 0
        last_timestamp = float("inf")

        last_record = self.get_last_valid_record()
        if last_record is not None:
            last_index = last_record.timer_index
            last_timestamp = last_record.millis

        return (primary_laps, last_index, -last_timestamp)


@register_ruleset
@final
class MostProgressRuleset(SoloRuleset[SoloRulesetFields, _MostProgressManager]):
    """Ranks pilots by most laps completed, breaking ties by track progress.

    Ties on lap count are ordered by furthest split-timer progress and then by
    earliest recorded lap timestamp.
    """

    __slots__ = ("_cache", "_count", "_format", "_lap_data")

    __meta__ = RulesetMeta(
        uid="most_progress",
        fields=SoloRulesetFields,
        display_name_key=LocalizationKey("ruleset_most_progress_name"),
        description_key=LocalizationKey("ruleset_most_progress_description"),
    )

    def __init__(self, race_format: SafeRaceFormat[SoloRulesetFields]) -> None:
        self._lap_data: dict[int, _MostProgressManager] = defaultdict(
            lambda: _MostProgressManager(race_format)
        )
        super().__init__(race_format)
