"""Fist to Lap ruleset implementation."""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import final, override

from pulsarity.api.ruleset import (
    RulesetMeta,
    SafeRaceFormat,
    SoloLapsManager,
    SoloRuleset,
    SoloRulesetFields,
    register_ruleset,
)


@final
@dataclass(frozen=True, slots=True)
class _FirstToLapFields(SoloRulesetFields):
    """Fields for first to lap ruleset."""

    goal_lap_count: int = field(default=3, metadata={"display_name": "Lap Number"})


@final
class _FirstToLapManager(SoloLapsManager):
    """Lap data manager with scoring based on number of laps completed.

    This manager makes use of caching for calculated scores.
    """

    __slots__ = (
        "_goal_lap_count",
        "_holeshot",
        "_laps",
        "_metrics_cache",
        "_overtime_enabled",
        "_race_time_millis",
        "_score",
    )

    def __init__(self, format_: SafeRaceFormat[_FirstToLapFields]):
        super().__init__(format_)
        self._holeshot = format_.fields.holeshot
        self._goal_lap_count = format_.fields.goal_lap_count

    @override
    def build_score(self):
        """Build the score for the first to lap ruleset.

        The score is based on the following order:
        - Primary laps completed. Capped at the goal lap.
        - The timestamp of the last recorded lap
        (inverted to make smaller timestamps ranked higher).
        """
        primary_laps = self.get_num_laps(self._holeshot)

        last_timestamp = float("inf")
        laps_needed = self._goal_lap_count

        if primary_laps >= laps_needed:
            count_needed = laps_needed + self._holeshot

            if len(self._laps.primary_main) >= count_needed:
                lap_index = count_needed - 1
                target_lap = self._laps.primary_main.values()[lap_index]
            else:
                target_lap = self._laps.primary_over.values()[0]

            return (laps_needed, -target_lap.millis)

        last_record = self.get_last_valid_record()
        if last_record is not None:
            last_timestamp = last_record.millis

        return (primary_laps, -last_timestamp)

    def is_slot_done(self) -> bool:
        """Checks if a slot is done.

        Slot is done if the goal number of laps has been met or exceeded.
        """
        return self.get_num_laps(self._holeshot) >= self._goal_lap_count


@register_ruleset
@final
class FirstToLapRuleset(SoloRuleset[_FirstToLapFields, _FirstToLapManager]):
    """Ruleset to enforce first to lap ranking."""

    __slots__ = ("_cache", "_count", "_format", "_lap_data")

    __meta__ = RulesetMeta(uid="first_to_lap", fields=_FirstToLapFields)

    def __init__(self, race_format: SafeRaceFormat[_FirstToLapFields]) -> None:
        self._lap_data: dict[int, _FirstToLapManager] = defaultdict(
            lambda: _FirstToLapManager(race_format)
        )
        super().__init__(race_format)

    @override
    def is_slot_done(self, slot_num: int):
        """Checks if a slot is done.

        Slot is done if the goal number of laps has been met or exceeded.
        """
        return self._lap_data[slot_num].is_slot_done()
