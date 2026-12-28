"""Unit tests for core ruleset abstractions and registration."""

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

    from pulsarity._core.timing_interface.timer_interface import FullLapData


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


def test_slot_result_comparisons_and_hashability() -> None:
    """SlotResult orders by position, handles non-SlotResult, and is hashable."""
    first = SlotResult(position=1, slots=(0,))
    also_first = SlotResult(position=1, slots=(1,))
    second = SlotResult(position=2, slots=(2,))

    assert first == also_first
    assert (first != also_first) is False
    assert first != second
    assert first < second
    assert not (second < first)
    assert first <= also_first
    assert first <= second
    assert not (second <= first)
    assert second > first
    assert not (first > second)
    assert second >= first
    assert first >= also_first
    assert not (first >= second)

    assert (first == "not-a-result") is False
    assert (first != "not-a-result") is True
    assert first in {first, second}
    assert second in {first, second}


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
    """SafeRaceFormat.overtime_enabled follows Convention 1."""
    fmt = SafeRaceFormat(
        stage_time_sec=1,
        random_stage_delay=0,
        unlimited_time=unlimited_time,
        race_time_sec=60,
        overtime_sec=overtime_sec,
        fields=RulesetCustomFields(),
    )
    assert fmt.overtime_enabled is expected


async def test_safe_race_format_from_format_filters_and_applies_fields() -> None:
    """SafeRaceFormat.from_format keeps valid typed fields and ignores others."""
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


async def test_safe_race_format_from_format_defaults_when_no_fields() -> None:
    """SafeRaceFormat.from_format uses field defaults when ruleset_fields is empty."""
    RaceRulesetManager.register(_ConcreteRuleset)
    db_format = await RaceFormat.create(
        name="default-fmt",
        stage_time_sec=1,
        random_stage_delay=0,
        unlimited_time=False,
        race_time_sec=30,
        overtime_sec=0,
        ruleset_id="foo",
    )
    await db_format.fetch_related("ruleset_fields")

    safe_fmt: SafeRaceFormat[_CustomFields] = SafeRaceFormat.from_format(db_format)

    assert safe_fmt.fields == _CustomFields(goal=3, label="default")


async def test_safe_race_format_from_format_unregistered_ruleset_raises() -> None:
    """SafeRaceFormat.from_format raises KeyError for an unregistered ruleset_id."""
    db_format = await RaceFormat.create(
        name="missing-ruleset-fmt",
        stage_time_sec=1,
        random_stage_delay=0,
        unlimited_time=False,
        race_time_sec=30,
        overtime_sec=0,
        ruleset_id="unregistered",
    )
    await db_format.fetch_related("ruleset_fields")

    with pytest.raises(KeyError, match="unregistered"):
        SafeRaceFormat.from_format(db_format)


def test_register_ruleset_abstract_raises() -> None:
    """Registering an abstract RaceRuleset raises TypeError."""
    with pytest.raises(
        TypeError, match="Attempted to register an abstract race ruleset"
    ):
        RaceRulesetManager.register(_AbstractRuleset)


def test_register_ruleset_non_subclass_raises() -> None:
    """Registering a non-RaceRuleset class raises TypeError."""

    class _NotARuleset:
        pass

    not_a_ruleset: Any = _NotARuleset
    with pytest.raises(
        TypeError, match="Attempted to register an invalid race ruleset"
    ):
        RaceRulesetManager.register(not_a_ruleset)


def test_register_ruleset_duplicate_raises() -> None:
    """Registering two rulesets with the same UID raises RuntimeError."""
    returned = register_ruleset(_ConcreteRuleset)
    assert returned is _ConcreteRuleset

    with pytest.raises(
        RuntimeError, match="Interface type with matching identifier already registered"
    ):
        RaceRulesetManager.register(_ConcreteRuleset)


def test_get_ruleset_missing_raises() -> None:
    """get_ruleset raises KeyError when UID is not registered."""
    with pytest.raises(KeyError, match="foo"):
        RaceRulesetManager.get_ruleset("foo")


def test_register_ruleset_returns_class_and_registers_uid() -> None:
    """register_ruleset returns the class and makes it retrievable by UID."""
    returned = register_ruleset(_ConcreteRuleset)

    assert returned is _ConcreteRuleset
    assert RaceRulesetManager.get_ruleset("foo") is _ConcreteRuleset
