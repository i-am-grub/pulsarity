# Race Rulesets

Pulsarity plugins can define custom race scoring and completion logic using
{py:mod}`pulsarity.api.ruleset`. Rulesets follow the structural
{py:class}`~pulsarity.api.ruleset.RaceRuleset` protocol—no base-class
inheritance is required—while {py:class}`~pulsarity.api.ruleset.SoloRuleset`
and {py:class}`~pulsarity.api.ruleset.SoloLapsManager` provide an optional
convenience base for single-pilot scoring rulesets.

## Core Building Blocks

1.  **Custom Field Schemas ({py:mod}`pulsarity.api.fields`):** Declare
    configurable race format options as a
    {py:func}`~pulsarity.api.fields.field_schema` subclass of
    {py:class}`~pulsarity.api.ruleset.RulesetCustomFields` (or
    {py:class}`~pulsarity.api.ruleset.SoloRulesetFields` for solo rulesets)
    using typed field specifiers (`bool_field`, `int_field`, `float_field`,
    `str_field`, `enum_field`, `choice_field`, etc.) from
    {py:mod}`pulsarity.api.fields`. Every field should define a default so
    formats fall back safely when persisted values are missing or out of date.
2.  **Metadata ({py:class}`~pulsarity.api.ruleset.RulesetMeta`):** Attach
    `__meta__: ClassVar[RulesetMeta]` on the ruleset class with a unique `uid`,
    its `fields` schema class (defaults to
    {py:class}`~pulsarity.api.ruleset.RulesetCustomFields`), and an optional
    human-readable `display_name` shown in the UI (falling back to `uid` when
    omitted). The ruleset class docstring is surfaced as the ruleset description
    in the UI.
3.  **Registration ({py:func}`~pulsarity.api.ruleset.register_ruleset`):**
    Decorate the concrete ruleset class with `@register_ruleset`. Registration
    validates `RulesetMeta`, the `@field_schema` fields type, and required
    protocol methods at registration time while preserving the concrete class
    type.
4.  **Results ({py:class}`~pulsarity.api.ruleset.SlotResult`):** Return ranked
    `SlotResult(position, slots, data)` records ordered by `position`.

## Solo Ruleset Example

For individual-slot scoring, subclass
{py:class}`~pulsarity.api.ruleset.SoloLapsManager` and
{py:class}`~pulsarity.api.ruleset.SoloRuleset` to reuse lap bucketing,
overtime handling, metric caching, and tie-aware ranking:

```python
from collections import defaultdict
from typing import ClassVar, override

from pulsarity.api.fields import field_schema, int_field
from pulsarity.api.ruleset import (
    RulesetMeta,
    SafeRaceFormat,
    SoloLapsManager,
    SoloRuleset,
    SoloRulesetFields,
    register_ruleset,
)


@field_schema
class TargetLapFields(SoloRulesetFields):
    target_laps: int = int_field(default=5, display_name="Target Laps", min=1)


class TargetLapManager(SoloLapsManager):
    def __init__(self, format_: SafeRaceFormat[TargetLapFields]) -> None:
        super().__init__(format_)
        self._holeshot = format_.fields.holeshot
        self._target_laps = format_.fields.target_laps

    @override
    def build_score(self) -> tuple[int, float]:
        laps = min(self.get_num_laps(self._holeshot), self._target_laps)
        last = self.get_last_valid_primary_lap()
        timestamp = last.millis if last is not None else float("inf")
        return (laps, -timestamp)


@register_ruleset
class TargetLapRuleset(SoloRuleset[TargetLapFields, TargetLapManager]):
    """Rank pilots by fastest completion of the target lap count."""

    __meta__ = RulesetMeta(
        uid="example_target_lap",
        fields=TargetLapFields,
        display_name="Target Lap",
    )

    def __init__(self, race_format: SafeRaceFormat[TargetLapFields]) -> None:
        self._lap_data: dict[int, TargetLapManager] = defaultdict(
            lambda: TargetLapManager(race_format)
        )
        super().__init__(race_format)
```

## Structural Protocol Example

For team, relay, or custom multi-slot formats, implement the
{py:class}`~pulsarity.api.ruleset.RaceRuleset` protocol directly without
inheriting from {py:class}`~pulsarity.api.ruleset.SoloRuleset`:

```python
from collections.abc import Iterable, Sequence
from itertools import count
from typing import ClassVar

from pulsarity.api.fields import bool_field, field_schema
from pulsarity.api.ruleset import (
    FullLapData,
    RulesetCustomFields,
    RulesetMeta,
    SafeRaceFormat,
    SlotResult,
    register_ruleset,
)


@field_schema
class TeamRulesetFields(RulesetCustomFields):
    count_splits: bool = bool_field(default=False, display_name="Count Splits")


@register_ruleset
class TeamRuleset:
    """Custom multi-slot team scoring ruleset."""

    __meta__: ClassVar[RulesetMeta] = RulesetMeta(
        uid="example_team",
        fields=TeamRulesetFields,
        display_name="Team Ruleset",
    )

    def __init__(self, race_format: SafeRaceFormat[TeamRulesetFields]) -> None:
        self._format = race_format
        self._laps: dict[tuple[int, int], FullLapData] = {}
        self._keys = count()

    def add_lap_record(self, slot: int, record: FullLapData) -> int | None:
        key = next(self._keys)
        self._laps[(slot, key)] = record
        return key

    def remove_lap_record(self, slot: int, key: int) -> None:
        del self._laps[(slot, key)]

    def is_slot_done(self, slot_num: int) -> bool:
        return False

    def all_slots_finished(self) -> bool:
        return False

    def get_race_results(self) -> Sequence[SlotResult[int]]:
        counts: dict[int, int] = {}
        for slot, _ in self._laps:
            counts[slot] = counts.get(slot, 0) + 1
        ranked = sorted(counts.items(), key=lambda item: item[1], reverse=True)
        return tuple(
            SlotResult(position=idx, slots=(slot,), data=laps)
            for idx, (slot, laps) in enumerate(ranked, start=1)
        )

    def get_slot_result(self, slot_num: int) -> SlotResult[int] | None:
        for result in self.get_race_results():
            if slot_num in result.slots:
                return result
        return None

    def get_laps_iterable(self) -> Iterable[FullLapData]:
        return self._laps.values()
```
