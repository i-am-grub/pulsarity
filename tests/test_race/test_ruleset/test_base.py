"""100%-coverage unit tests for core ruleset abstractions and registration."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

import pytest
from pulsarity._core.database.raceformat import RaceFormat, RulesetField
from pulsarity._core.race.ruleset import (
    RaceRuleset,
    RaceRulesetManager,
    RulesetCustomFields,
    RulesetMeta,
    SafeRaceFormat,
    SlotResult,
    register_ruleset,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from pulsarity._core.timing_interface.timer_manager import FullLapData


@dataclass(frozen=True, slots=True)
class _CustomFields(RulesetCustomFields):
    """Sample custom ruleset fields for SafeRaceFormat.from_format tests."""

    goal: int = 3
    label: str = "default"


class _AbstractRuleset(RaceRuleset[RulesetCustomFields, None]):
    """Incomplete RaceRuleset used to test abstract registration rejection."""


class _ConcreteRuleset(RaceRuleset[_CustomFields, None]):
    """Minimal concrete RaceRuleset for registration and lookup tests."""

    __meta__ = RulesetMeta(uid="foo", fields=_CustomFields)

    def __init__(self, race_format: SafeRaceFormat[_CustomFields]) -> None:
        """Store format reference."""
        self.race_format = race_format

    @override
    def add_lap_record(self, slot: int, record: FullLapData) -> int | None:
        """Return dummy lap key."""
        return 0

    @override
    def remove_lap_record(self, slot: int, key: int) -> None:
        """No-op removal."""

    @override
    def is_slot_done(self, slot_num: int) -> bool:
        """Return unfinished status."""
        return False

    @override
    def all_slots_finished(self) -> bool:
        """Return unfinished status."""
        return False

    @override
    def get_race_results(self) -> Sequence[SlotResult[None]]:
        """Return empty results."""
        return ()

    @override
    def get_slot_result(self, slot_num: int) -> SlotResult[None] | None:
        """Return no slot result."""
        return None

    @override
    def get_laps_iterable(self) -> Iterable[FullLapData]:
        """Return empty lap iterable."""
        return ()


def test_slot_result_comparisons_and_hash() -> None:
    """Verify SlotResult ordering, equality, NotImplemented fallback, and hashing."""
    first = SlotResult(position=1, slots=(0,))
    also_first = SlotResult(position=1, slots=(1,))
    second = SlotResult(position=2, slots=(2,))

    assert first == also_first
    assert (first != also_first) is False
    assert first != second
    assert first < second
    assert first <= also_first
    assert first <= second
    assert second > first
    assert second >= first
    assert first >= also_first

    assert first.__eq__("not-a-result") is NotImplemented
    assert first.__ne__("not-a-result") is NotImplemented
    assert hash(first) != hash(also_first)


@pytest.mark.parametrize(
    ("unlimited_time", "overtime_sec", "expected"),
    [
        pytest.param(False, 0, False, id="limited-overtime-disabled"),
        pytest.param(False, 5, True, id="limited-timed-overtime"),
        pytest.param(False, -1, True, id="limited-unlimited-overtime"),
        pytest.param(True, 5, False, id="unlimited-race-ignores-overtime"),
        pytest.param(True, -1, False, id="unlimited-race-ignores-negative-overtime"),
    ],
)
def test_safe_race_format_overtime_enabled(
    unlimited_time: bool, overtime_sec: int, expected: bool
) -> None:
    """Verify SafeRaceFormat.overtime_enabled follows Convention 1."""
    fmt = SafeRaceFormat(
        stage_time_sec=1,
        random_stage_delay=0,
        unlimited_time=unlimited_time,
        race_time_sec=60,
        overtime_sec=overtime_sec,
        fields=RulesetCustomFields(),
    )
    assert fmt.overtime_enabled is expected


async def test_safe_race_format_from_format_filters_fields() -> None:
    """Verify SafeRaceFormat.from_format keeps valid fields and ignores others."""
    RaceRulesetManager.register(_ConcreteRuleset)

    db_format = await RaceFormat.create(
        name="custom-fmt",
        stage_time_sec=2,
        random_stage_delay=1,
        unlimited_time=False,
        race_time_sec=60,
        overtime_sec=10,
        ruleset_id="foo",
    )
    await RulesetField.create(raceformat=db_format, name="goal", value=5)
    await RulesetField.create(raceformat=db_format, name="label", value=123)
    await RulesetField.create(raceformat=db_format, name="obsolete", value=99)
    await db_format.fetch_related("ruleset_fields")

    safe_fmt: SafeRaceFormat[_CustomFields] = SafeRaceFormat.from_format(db_format)

    assert safe_fmt.stage_time_sec == 2
    assert safe_fmt.random_stage_delay == 1
    assert safe_fmt.unlimited_time is False
    assert safe_fmt.race_time_sec == 60
    assert safe_fmt.overtime_sec == 10
    assert safe_fmt.fields == _CustomFields(goal=5, label="default")


def test_register_ruleset_abstract_raises() -> None:
    """Verify registering an abstract RaceRuleset raises TypeError."""
    with pytest.raises(
        TypeError, match="Attempted to register an abstract race ruleset"
    ):
        RaceRulesetManager.register(_AbstractRuleset)


def test_register_ruleset_non_subclass_raises() -> None:
    """Verify registering a non-RaceRuleset class raises TypeError."""

    class _NotARuleset:
        pass

    not_a_ruleset: Any = _NotARuleset
    with pytest.raises(
        TypeError, match="Attempted to register an invalid race ruleset"
    ):
        RaceRulesetManager.register(not_a_ruleset)


def test_register_ruleset_duplicate_raises() -> None:
    """Verify registering two rulesets with the same UID raises RuntimeError."""
    register_ruleset(_ConcreteRuleset)
    with pytest.raises(
        RuntimeError, match="Interface type with matching identifier already registered"
    ):
        RaceRulesetManager.register(_ConcreteRuleset)


def test_get_ruleset_missing_and_registered() -> None:
    """Verify get_ruleset raises when missing and returns class once registered."""
    with pytest.raises(KeyError, match="foo"):
        RaceRulesetManager.get_ruleset("foo")

    register_ruleset(_ConcreteRuleset)
    assert RaceRulesetManager.get_ruleset("foo") is _ConcreteRuleset
