"""Unit tests for core ruleset abstractions and registration."""

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, ClassVar, Protocol

import pytest
from pulsarity._core import ctx
from pulsarity._core.database.event.raceformat import RaceFormat, RulesetField
from pulsarity._core.fields import (
    FieldSchema,
    bool_field,
    enum_field,
    field_schema,
    int_field,
    str_field,
)
from pulsarity._core.localization import LocalizationKey
from pulsarity._core.race.manager import RaceManager
from pulsarity._core.race.ruleset import (
    RaceRuleset,
    RulesetCustomFields,
    RulesetMeta,
    RulesetRegistry,
    SafeRaceFormat,
    SlotResult,
    register_ruleset,
)
from pulsarity.api.ruleset import SoloRuleset

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from pulsarity._core.timing_interface.timer_interface import FullLapData


class _SampleRuleMode(Enum):
    """Sample enum for testing EnumFieldSpec ruleset round-trips."""

    STANDARD = "standard"
    PRO = "pro"


@field_schema
class _CustomFields(RulesetCustomFields):
    """Sample custom ruleset fields for SafeRaceFormat.from_format tests."""

    goal: int = int_field(
        default=3, display_name_key=LocalizationKey("goal", "test_base"), min=1
    )
    enabled: bool = bool_field(
        default=False, display_name_key=LocalizationKey("enabled", "test_base")
    )
    label: str = str_field(
        default="default",
        display_name_key=LocalizationKey("label", "test_base"),
        max_length=20,
    )
    mode: _SampleRuleMode = enum_field(
        default=_SampleRuleMode.STANDARD,
        display_name_key=LocalizationKey("mode", "test_base"),
    )


class _AbstractRuleset(ABC):
    """Abstract class used to test abstract registration rejection."""

    __meta__: ClassVar[RulesetMeta] = RulesetMeta(
        uid="abs",
        display_name_key=LocalizationKey("abs_name"),
        fields=_CustomFields,
    )

    @abstractmethod
    def add_lap_record(self, slot: int, record: FullLapData) -> int | None:
        """Abstract lap addition."""


class _StructuralRuleset:
    """Minimal structural RaceRuleset (does not inherit RaceRuleset or SoloRuleset)."""

    __meta__: ClassVar[RulesetMeta] = RulesetMeta(
        uid="foo",
        display_name_key=LocalizationKey("foo_name"),
        fields=_CustomFields,
    )
    concrete_marker: ClassVar[str] = "structural"

    def __init__(self, race_format: SafeRaceFormat[_CustomFields]) -> None:
        """Store format reference."""
        self.race_format = race_format
        self._laps: dict[tuple[int, int], FullLapData] = {}

    def add_lap_record(self, slot: int, record: FullLapData) -> int | None:
        """Store lap and return dummy key."""
        key = len(self._laps)
        self._laps[(slot, key)] = record
        return key

    def remove_lap_record(self, slot: int, key: int) -> None:
        """Remove a stored lap."""
        del self._laps[(slot, key)]

    def is_slot_done(self, slot_num: int) -> bool:
        """Return whether the slot has recorded any lap."""
        return any(slot == slot_num for slot, _ in self._laps)

    def all_slots_finished(self) -> bool:
        """Return unfinished status."""
        return False

    def get_race_results(self) -> Sequence[SlotResult[None]]:
        """Return empty results."""
        return ()

    def get_slot_result(self, slot_num: int) -> SlotResult[None] | None:
        """Return a placeholder result when the slot has recorded laps."""
        if self.is_slot_done(slot_num):
            return SlotResult(position=1, slots=(slot_num,), data=None)
        return None

    def get_laps_iterable(self) -> Iterable[FullLapData]:
        """Return stored lap iterable."""
        return self._laps.values()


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


@pytest.mark.usefixtures("database_init")
async def test_safe_race_format_from_format_filters_and_applies_fields() -> None:
    """SafeRaceFormat.from_format keeps valid typed fields and ignores others."""
    ctx.ruleset_registry.register(_StructuralRuleset)

    db_format = await RaceFormat.create(
        name="custom-fmt",
        stage_time_sec=2,
        random_stage_delay=1,
        unlimited_time=False,
        race_time_sec=60,
        overtime_sec=10,
        ruleset_id="foo",
    )
    await RulesetField.create(
        raceformat=db_format, name="goal", **RulesetField.encode_value_columns(5)
    )
    await RulesetField.create(
        raceformat=db_format, name="label", **RulesetField.encode_value_columns(123)
    )
    await RulesetField.create(
        raceformat=db_format, name="mode", **RulesetField.encode_value_columns("pro")
    )
    await RulesetField.create(
        raceformat=db_format, name="obsolete", **RulesetField.encode_value_columns(99)
    )
    await db_format.fetch_related("ruleset_fields")

    safe_fmt = SafeRaceFormat.from_format(db_format)

    assert safe_fmt.stage_time_sec == 2
    assert safe_fmt.random_stage_delay == 1
    assert safe_fmt.unlimited_time is False
    assert safe_fmt.race_time_sec == 60
    assert safe_fmt.overtime_sec == 10
    assert safe_fmt.fields == _CustomFields(
        goal=5, label="default", mode=_SampleRuleMode.PRO
    )


@pytest.mark.usefixtures("database_init")
async def test_safe_race_format_from_format_ignores_invalid_enum_value() -> None:
    """SafeRaceFormat.from_format falls back to default for invalid stored enums."""
    ctx.ruleset_registry.register(_StructuralRuleset)

    db_format = await RaceFormat.create(
        name="bad-enum-fmt",
        stage_time_sec=2,
        random_stage_delay=1,
        unlimited_time=False,
        race_time_sec=60,
        overtime_sec=10,
        ruleset_id="foo",
    )
    await RulesetField.create(
        raceformat=db_format,
        name="mode",
        **RulesetField.encode_value_columns("nonexistent"),
    )
    await db_format.fetch_related("ruleset_fields")

    safe_fmt = SafeRaceFormat.from_format(db_format)

    assert safe_fmt.fields == _CustomFields(mode=_SampleRuleMode.STANDARD)


@pytest.mark.usefixtures("database_init")
async def test_safe_race_format_from_format_rejects_bool_as_int_and_out_of_bounds() -> (
    None
):
    """SafeRaceFormat.from_format rejects bool values for int fields and bad bounds."""
    ctx.ruleset_registry.register(_StructuralRuleset)

    bool_as_int_format = await RaceFormat.create(
        name="bool-as-int-fmt",
        stage_time_sec=1,
        random_stage_delay=0,
        unlimited_time=False,
        race_time_sec=30,
        overtime_sec=0,
        ruleset_id="foo",
    )
    await RulesetField.create(
        raceformat=bool_as_int_format,
        name="goal",
        **RulesetField.encode_value_columns(True),
    )
    await RulesetField.create(
        raceformat=bool_as_int_format,
        name="enabled",
        **RulesetField.encode_value_columns(1),
    )
    await bool_as_int_format.fetch_related("ruleset_fields")

    safe_fmt = SafeRaceFormat.from_format(bool_as_int_format)
    assert safe_fmt.fields == _CustomFields(goal=3, enabled=False, label="default")

    below_min_format = await RaceFormat.create(
        name="below-min-fmt",
        stage_time_sec=1,
        random_stage_delay=0,
        unlimited_time=False,
        race_time_sec=30,
        overtime_sec=0,
        ruleset_id="foo",
    )
    await RulesetField.create(
        raceformat=below_min_format,
        name="goal",
        **RulesetField.encode_value_columns(0),
    )
    await RulesetField.create(
        raceformat=below_min_format,
        name="enabled",
        **RulesetField.encode_value_columns(True),
    )
    await below_min_format.fetch_related("ruleset_fields")

    safe_below_min = SafeRaceFormat.from_format(below_min_format)
    assert safe_below_min.fields == _CustomFields(goal=3, enabled=True, label="default")


@pytest.mark.usefixtures("database_init")
async def test_safe_race_format_from_format_defaults_when_no_fields() -> None:
    """SafeRaceFormat.from_format uses field defaults when ruleset_fields is empty."""
    ctx.ruleset_registry.register(_StructuralRuleset)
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

    safe_fmt = SafeRaceFormat.from_format(db_format)

    assert safe_fmt.fields == _CustomFields(goal=3, label="default")


@pytest.mark.usefixtures("database_init")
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


def test_register_ruleset_rejects_invalid_classes() -> None:
    """Registration rejects non-classes, protocols, and invalid metadata."""
    non_class: Any = "not-a-class"
    with pytest.raises(TypeError, match="non-class"):
        ctx.ruleset_registry.register(non_class)

    abstract_cls: Any = _AbstractRuleset
    with pytest.raises(
        TypeError, match="Attempted to register an abstract race ruleset"
    ):
        ctx.ruleset_registry.register(abstract_cls)

    class _CustomProtocol(Protocol):
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="proto", display_name_key=LocalizationKey("proto_name")
        )

    proto_cls: Any = _CustomProtocol
    with pytest.raises(
        TypeError, match="Attempted to register an abstract race ruleset"
    ):
        ctx.ruleset_registry.register(proto_cls)

    race_ruleset_cls: Any = RaceRuleset
    with pytest.raises(
        TypeError, match="Attempted to register an abstract race ruleset"
    ):
        ctx.ruleset_registry.register(race_ruleset_cls)

    solo_cls: Any = SoloRuleset
    with pytest.raises(TypeError, match="RulesetMeta"):
        ctx.ruleset_registry.register(solo_cls)

    class _MissingMeta:
        pass

    missing_meta_cls: Any = _MissingMeta
    with pytest.raises(TypeError, match="RulesetMeta"):
        ctx.ruleset_registry.register(missing_meta_cls)

    class _EmptyUid(_StructuralRuleset):
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="   ",
            display_name_key=LocalizationKey("empty_uid_name"),
            fields=_CustomFields,
        )

    with pytest.raises(ValueError, match="non-empty string"):
        ctx.ruleset_registry.register(_EmptyUid)

    class _InvalidDisplayKey(_StructuralRuleset):
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="invalid_display",
            fields=_CustomFields,
            display_name_key="raw_string",  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        )

    with pytest.raises(TypeError, match=r"RulesetMeta\.display_name_key"):
        ctx.ruleset_registry.register(_InvalidDisplayKey)

    class _InvalidDescriptionKey(_StructuralRuleset):
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="invalid_desc",
            fields=_CustomFields,
            display_name_key=LocalizationKey("valid_name"),
            description_key="raw_desc",  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        )

    with pytest.raises(TypeError, match=r"RulesetMeta\.description_key"):
        ctx.ruleset_registry.register(_InvalidDescriptionKey)


def test_register_ruleset_rejects_invalid_fields_and_missing_methods() -> None:
    """Registration rejects non-schema fields, non-RulesetCustomFields, and stubs."""

    @field_schema
    class _UnrelatedFields(FieldSchema):
        pass

    @dataclass(frozen=True, slots=True)
    class _UndecoratedSubFields(RulesetCustomFields):
        extra: int = 1

    class _NonTypeFields(_StructuralRuleset):
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="non_type_fields",
            display_name_key=LocalizationKey("non_type_fields_name"),
            fields="not-a-type",  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        )

    with pytest.raises(TypeError, match="RulesetCustomFields"):
        ctx.ruleset_registry.register(_NonTypeFields)

    class _WrongBaseFields(_StructuralRuleset):
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="wrong_base_fields",
            display_name_key=LocalizationKey("wrong_base_fields_name"),
            fields=_UnrelatedFields,  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        )

    with pytest.raises(TypeError, match="RulesetCustomFields"):
        ctx.ruleset_registry.register(_WrongBaseFields)

    class _UndecoratedFieldsRuleset(_StructuralRuleset):
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="undecorated_fields",
            display_name_key=LocalizationKey("undecorated_fields_name"),
            fields=_UndecoratedSubFields,
        )

    with pytest.raises(TypeError, match="RulesetCustomFields"):
        ctx.ruleset_registry.register(_UndecoratedFieldsRuleset)

    class _MissingMethod:
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="missing_method",
            display_name_key=LocalizationKey("missing_method_name"),
            fields=_CustomFields,
        )

        def __init__(self, race_format: SafeRaceFormat[_CustomFields]) -> None:
            self.race_format = race_format

        def add_lap_record(self, slot: int, record: FullLapData) -> int | None:
            return slot + record.millis

    missing_method_cls: Any = _MissingMethod
    with pytest.raises(TypeError, match="remove_lap_record"):
        ctx.ruleset_registry.register(missing_method_cls)

    class _NonCallableMethod(_StructuralRuleset):
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="non_callable",
            display_name_key=LocalizationKey("non_callable_name"),
            fields=_CustomFields,
        )
        add_lap_record: Any = "not-callable"

    non_callable_cls: Any = _NonCallableMethod
    with pytest.raises(TypeError, match="add_lap_record"):
        ctx.ruleset_registry.register(non_callable_cls)

    class _UnimplementedProtocolSubclass(RaceRuleset[_CustomFields, None]):
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="unimplemented_proto_sub",
            display_name_key=LocalizationKey("unimplemented_proto_sub_name"),
            fields=_CustomFields,
        )

        def __init__(self, race_format: SafeRaceFormat[_CustomFields]) -> None:
            self.race_format = race_format

    with pytest.raises(TypeError, match="add_lap_record"):
        ctx.ruleset_registry.register(_UnimplementedProtocolSubclass)


def test_register_ruleset_duplicate_raises() -> None:
    """Registering two rulesets with the same UID raises RuntimeError."""
    returned = register_ruleset(_StructuralRuleset)
    assert returned is _StructuralRuleset

    with pytest.raises(
        RuntimeError, match="Interface type with matching identifier already registered"
    ):
        ctx.ruleset_registry.register(_StructuralRuleset)


def test_get_ruleset_missing_raises() -> None:
    """RulesetRegistry.get raises KeyError when UID is not registered."""
    with pytest.raises(KeyError, match="foo"):
        ctx.ruleset_registry.get("foo")


def test_register_ruleset_structural_protocol_preserves_concrete_type() -> None:
    """register_ruleset accepts structural Protocols and preserves concrete type."""
    returned = register_ruleset(_StructuralRuleset)

    assert returned is _StructuralRuleset
    assert returned.concrete_marker == "structural"
    assert ctx.ruleset_registry.get("foo") is _StructuralRuleset
    assert ctx.ruleset_registry.list_registered() == (_StructuralRuleset,)


def test_ruleset_registry_instances_isolate_and_clear() -> None:
    """Separate RulesetRegistry instances stay isolated and clear resets entries."""
    reg_a = RulesetRegistry()
    reg_b = RulesetRegistry()

    reg_a.register(_StructuralRuleset)
    assert reg_a.list_registered() == (_StructuralRuleset,)
    assert reg_b.list_registered() == ()
    assert ctx.ruleset_registry.list_registered() == ()

    reg_a.clear()
    assert reg_a.list_registered() == ()
    with pytest.raises(KeyError, match="foo"):
        reg_a.get("foo")


def test_ruleset_meta_defaults_to_empty_ruleset_custom_fields() -> None:
    """RulesetMeta defaults fields to RulesetCustomFields and description to None."""

    class _DefaultFieldsRuleset(_StructuralRuleset):
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="default_fields",
            display_name_key=LocalizationKey("default_fields_name", "my_plugin"),
        )

    returned = register_ruleset(_DefaultFieldsRuleset)

    assert returned is _DefaultFieldsRuleset
    assert returned.__meta__.fields is RulesetCustomFields
    assert returned.__meta__.description_key is None
    assert ctx.ruleset_registry.get("default_fields") is _DefaultFieldsRuleset


@pytest.mark.usefixtures("database_init")
async def test_structural_ruleset_schedules_via_race_manager() -> None:
    """A structural Protocol ruleset instantiates and runs through RaceManager."""
    register_ruleset(_StructuralRuleset)
    db_format = await RaceFormat.create(
        name="structural-mgr-fmt",
        stage_time_sec=1,
        random_stage_delay=0,
        unlimited_time=True,
        race_time_sec=30,
        overtime_sec=0,
        ruleset_id="foo",
    )
    await RulesetField.create(
        raceformat=db_format, name="goal", **RulesetField.encode_value_columns(7)
    )
    await db_format.fetch_related("ruleset_fields")

    manager = RaceManager()
    manager.schedule_race(db_format, assigned_start=time.monotonic() + 1.0)
    try:
        assert isinstance(manager._ruleset, _StructuralRuleset)
        assert manager._ruleset.race_format.fields == _CustomFields(
            goal=7, label="default"
        )
    finally:
        manager.stop_race()
