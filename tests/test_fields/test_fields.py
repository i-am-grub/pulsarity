"""Requirement-based unit tests for typed dataclass field schemas."""

import datetime as dt
from dataclasses import FrozenInstanceError, replace
from enum import Enum, IntEnum, StrEnum, auto
from typing import Annotated, Any

import pytest
from pulsarity._core.fields import (
    BoolFieldSpec,
    ChoiceFieldSpec,
    DateFieldSpec,
    DatetimeFieldSpec,
    EnumFieldSpec,
    FieldChoice,
    FieldSchema,
    FloatFieldSpec,
    IntFieldSpec,
    StrFieldSpec,
    TextFormat,
    TimeFieldSpec,
    apply_schema_updates,
    bool_field,
    build_schema_instance,
    choice_field,
    date_field,
    datetime_field,
    deserialize_field_value,
    deserialize_schema_values,
    enum_field,
    field_schema,
    float_field,
    get_field_specs,
    has_dynamic_choices,
    int_field,
    is_field_schema,
    resolve_field_choices,
    resolve_schema_choices,
    serialize_field_value,
    serialize_schema_values,
    str_field,
    time_field,
    validate_field_value,
    validate_schema_values,
)
from pulsarity._core.localization import LocalizationKey
from pulsarity.api.fields import bool_field as api_bool_field
from pulsarity.api.fields import field_schema as api_field_schema
from pulsarity.api.fields import int_field as api_int_field
from pulsarity.api.ruleset import RulesetCustomFields


class _Band(Enum):
    RACE = "R"
    FATSHARK = "F"


class _OtherEnum(Enum):
    ONE = auto()


def _sync_ports() -> tuple[FieldChoice[str], ...]:
    return (
        FieldChoice("USB 0", "/dev/ttyUSB0"),
        FieldChoice("USB 1", "/dev/ttyUSB1"),
    )


async def _async_ports() -> tuple[FieldChoice[str], ...]:
    return (
        FieldChoice("ACM 0", "/dev/ttyACM0"),
        FieldChoice("ACM 1", "/dev/ttyACM1"),
    )


@field_schema
class _BaseSchema(FieldSchema):
    enabled: bool = bool_field(
        default=True, display_name_key=LocalizationKey("enabled")
    )


@field_schema
class _FullSchema(_BaseSchema):
    port: str = str_field(display_name_key=LocalizationKey("port"), max_length=32)
    baud: int = choice_field(
        default=115200,
        display_name_key=LocalizationKey("baud_rate"),
        choices=(
            FieldChoice("57600", 57600),
            FieldChoice("115200", 115200),
        ),
    )
    retries: int = int_field(
        default=2, display_name_key=LocalizationKey("retries"), min=0, max=10, step=2
    )
    gain: float = float_field(
        default=1.5,
        display_name_key=LocalizationKey("gain"),
        min=0.0,
        max=5.0,
        step=0.5,
    )
    band: _Band = enum_field(
        default=_Band.RACE, display_name_key=LocalizationKey("band")
    )


def test_field_schema_frozen_slotted_kw_only_and_inheritance() -> None:
    """@field_schema builds frozen, slotted, kw_only dataclasses with inheritance."""
    assert is_field_schema(_FullSchema) is True
    assert is_field_schema(object) is False
    assert is_field_schema("not-a-class") is False

    raw_schema: Any = _FullSchema
    with pytest.raises(TypeError):
        raw_schema(True, "/dev/ttyUSB0")

    instance = _FullSchema(port="/dev/ttyUSB0")
    assert instance.enabled is True
    assert instance.port == "/dev/ttyUSB0"
    assert instance.baud == 115200
    assert instance.retries == 2
    assert instance.gain == 1.5
    assert instance.band is _Band.RACE

    updated = replace(instance, retries=4)
    assert updated.retries == 4
    assert instance.retries == 2

    with pytest.raises(FrozenInstanceError):
        instance.retries = 6  # type: ignore[misc]  # ty: ignore[invalid-assignment]


def test_get_field_specs_returns_bound_specs_and_rejects_non_schema() -> None:
    """get_field_specs returns immutable specs and rejects un-decorated types."""
    specs = get_field_specs(_FullSchema)
    assert isinstance(specs["enabled"], BoolFieldSpec)
    assert isinstance(specs["port"], StrFieldSpec)
    assert isinstance(specs["baud"], ChoiceFieldSpec)
    assert specs["baud"].value_type is int
    assert isinstance(specs["retries"], IntFieldSpec)
    assert isinstance(specs["gain"], FloatFieldSpec)
    assert isinstance(specs["band"], EnumFieldSpec)
    assert specs["band"].enum_type is _Band

    assert get_field_specs(_FullSchema(port="/dev/ttyUSB0")) == specs

    class _Plain:
        pass

    class _UndecoratedSub(_BaseSchema):
        extra: int = 1

    plain_cls: Any = _Plain
    with pytest.raises(TypeError, match="not decorated with @field_schema"):
        get_field_specs(plain_cls)

    assert is_field_schema(_UndecoratedSub) is False
    with pytest.raises(TypeError, match="not decorated with @field_schema"):
        get_field_specs(_UndecoratedSub)


def test_field_schema_rejects_plain_field_without_specifier() -> None:
    """@field_schema rejects fields declared without a typed *_field() specifier."""
    with pytest.raises(TypeError, match="typed \\*_field\\(\\) specifier"):

        @field_schema
        class _MissingSpec(FieldSchema):
            raw: int = 5


def _untyped(value: object) -> Any:
    return value


@pytest.mark.parametrize(
    "bad_factory",
    [
        pytest.param(
            lambda: FieldChoice("", "val"),
            id="empty-choice-label",
        ),
        pytest.param(
            lambda: BoolFieldSpec(display_name="   "),
            id="blank-display-name",
        ),
        pytest.param(
            lambda: bool_field(display_name_key=_untyped("plain")),
            id="non-localization-key-display-name",
        ),
        pytest.param(
            lambda: bool_field(
                display_name_key=LocalizationKey("flag"), default=_untyped(1)
            ),
            id="bool-default-int",
        ),
        pytest.param(
            lambda: int_field(display_name_key=LocalizationKey("count"), min=True),
            id="int-min-bool",
        ),
        pytest.param(
            lambda: int_field(display_name_key=LocalizationKey("count"), min=10, max=5),
            id="int-min-gt-max",
        ),
        pytest.param(
            lambda: int_field(display_name_key=LocalizationKey("count"), step=0),
            id="int-step-zero",
        ),
        pytest.param(
            lambda: int_field(
                display_name_key=LocalizationKey("count"), default=11, max=10
            ),
            id="int-default-gt-max",
        ),
        pytest.param(
            lambda: float_field(
                display_name_key=LocalizationKey("gain"), min=float("nan")
            ),
            id="float-nan-min",
        ),
        pytest.param(
            lambda: float_field(
                display_name_key=LocalizationKey("gain"), min=2.0, max=1.0
            ),
            id="float-min-gt-max",
        ),
        pytest.param(
            lambda: float_field(display_name_key=LocalizationKey("gain"), step=-0.5),
            id="float-negative-step",
        ),
        pytest.param(
            lambda: float_field(
                display_name_key=LocalizationKey("gain"), default=float("inf")
            ),
            id="float-inf-default",
        ),
        pytest.param(
            lambda: str_field(display_name_key=LocalizationKey("name"), max_length=-1),
            id="str-negative-max-length",
        ),
        pytest.param(
            lambda: str_field(
                display_name_key=LocalizationKey("name"), max_length=True
            ),
            id="str-bool-max-length",
        ),
        pytest.param(
            lambda: str_field(
                display_name_key=LocalizationKey("name"), default="abcd", max_length=3
            ),
            id="str-default-too-long",
        ),
        pytest.param(
            lambda: enum_field(
                display_name_key=LocalizationKey("band"), default=_untyped("R")
            ),
            id="enum-default-not-enum",
        ),
        pytest.param(
            lambda: ChoiceFieldSpec(display_name="Opt", choices=_untyped("abc")),
            id="choice-str-not-sequence",
        ),
        pytest.param(
            lambda: ChoiceFieldSpec(display_name="Opt", choices=_untyped(("bad",))),
            id="choice-non-fieldchoice-item",
        ),
        pytest.param(
            lambda: ChoiceFieldSpec(
                display_name="Opt",
                choices=(FieldChoice("A", 1), FieldChoice("B", 1)),
            ),
            id="choice-duplicate-values",
        ),
        pytest.param(
            lambda: ChoiceFieldSpec(
                display_name="Opt",
                choices=(),
                allow_custom=_untyped("yes"),
            ),
            id="choice-non-bool-allow-custom",
        ),
        pytest.param(
            lambda: int_field(
                display_name_key=LocalizationKey("level"), min=0, use_slider=True
            ),
            id="int-slider-missing-max",
        ),
        pytest.param(
            lambda: int_field(
                display_name_key=LocalizationKey("level"), max=10, use_slider=True
            ),
            id="int-slider-missing-min",
        ),
        pytest.param(
            lambda: int_field(
                display_name_key=LocalizationKey("level"),
                min=0,
                max=10,
                use_slider=_untyped(1),
            ),
            id="int-slider-non-bool",
        ),
        pytest.param(
            lambda: float_field(
                display_name_key=LocalizationKey("gain"), min=0.0, use_slider=True
            ),
            id="float-slider-missing-max",
        ),
        pytest.param(
            lambda: float_field(
                display_name_key=LocalizationKey("gain"), max=1.0, use_slider=True
            ),
            id="float-slider-missing-min",
        ),
        pytest.param(
            lambda: str_field(
                display_name_key=LocalizationKey("email"),
                text_format=_untyped("email"),
            ),
            id="str-invalid-text-format",
        ),
        pytest.param(
            lambda: date_field(
                display_name_key=LocalizationKey("day"),
                default=dt.datetime(2026, 6, 15, tzinfo=dt.UTC),
            ),
            id="date-default-rejects-datetime",
        ),
        pytest.param(
            lambda: time_field(
                display_name_key=LocalizationKey("start"),
                default=_untyped("12:00"),
            ),
            id="time-default-rejects-str",
        ),
        pytest.param(
            lambda: datetime_field(
                display_name_key=LocalizationKey("when"),
                default=_untyped(dt.date(2026, 6, 15)),
            ),
            id="datetime-default-rejects-date",
        ),
    ],
)
def test_field_spec_and_constructor_reject_invalid_definitions(
    bad_factory: Any,
) -> None:
    """Field specs and constructors reject invalid bounds, defaults, and types."""
    with pytest.raises((TypeError, ValueError)):
        bad_factory()


def test_field_schema_rejects_annotation_mismatches_and_bad_choice_types() -> None:
    """@field_schema rejects spec/annotation mismatches at class definition time."""
    with pytest.raises(TypeError, match="annotated as int"):

        @field_schema
        class _WrongInt(FieldSchema):
            x: str = int_field(display_name_key=LocalizationKey("x"))  # type: ignore[assignment]

    with pytest.raises(TypeError, match="Enum subclass"):

        @field_schema
        class _WrongEnum(FieldSchema):
            x: str = enum_field(display_name_key=LocalizationKey("x"))  # type: ignore[assignment]

    with pytest.raises(TypeError, match="str, int, or float"):

        @field_schema
        class _WrongChoiceAnn(FieldSchema):
            x: bool = choice_field(  # type: ignore[type-var]
                display_name_key=LocalizationKey("x"),
                choices=(FieldChoice("Yes", True),),  # type: ignore[arg-type]
            )

    with pytest.raises(TypeError, match="does not match int"):

        @field_schema
        class _WrongStaticChoiceValue(FieldSchema):
            x: int = choice_field(
                display_name_key=LocalizationKey("x"),
                choices=(FieldChoice("Bad", True),),  # type: ignore[arg-type]
            )

    with pytest.raises(ValueError, match="not a valid choice"):

        @field_schema
        class _DefaultNotInChoices(FieldSchema):
            x: int = choice_field(
                default=99,
                display_name_key=LocalizationKey("x"),
                choices=(FieldChoice("One", 1),),
            )


def _untyped(value: object) -> Any:
    return value


@pytest.mark.parametrize(
    ("spec", "value", "expected"),
    [
        pytest.param(BoolFieldSpec(display_name="B"), True, True, id="bool-true"),
        pytest.param(BoolFieldSpec(display_name="B"), False, False, id="bool-false"),
        pytest.param(
            IntFieldSpec(display_name="I"),
            5,
            5,
            id="int-no-step",
        ),
        pytest.param(
            IntFieldSpec(display_name="I", min=0, max=10, step=2),
            0,
            0,
            id="int-min",
        ),
        pytest.param(
            IntFieldSpec(display_name="I", min=0, max=10, step=2),
            10,
            10,
            id="int-max",
        ),
        pytest.param(
            FloatFieldSpec(display_name="F", min=0.0, max=1.0, step=0.1),
            0.3,
            0.3,
            id="float-step-tolerance",
        ),
        pytest.param(
            FloatFieldSpec(display_name="F", min=0.0, max=5.0),
            2,
            2.0,
            id="float-accepts-int",
        ),
        pytest.param(
            StrFieldSpec(display_name="S", max_length=3),
            "",
            "",
            id="str-empty",
        ),
        pytest.param(
            StrFieldSpec(display_name="S", max_length=3),
            "abc",
            "abc",
            id="str-exact-max-len",
        ),
        pytest.param(
            EnumFieldSpec(display_name="E", enum_type=_Band),
            _Band.FATSHARK,
            _Band.FATSHARK,
            id="enum-member",
        ),
        pytest.param(
            ChoiceFieldSpec(
                display_name="C",
                choices=(FieldChoice("A", "a"),),
                value_type=str,
            ),
            "a",
            "a",
            id="choice-static-str",
        ),
        pytest.param(
            ChoiceFieldSpec(
                display_name="C",
                choices=(FieldChoice("A", 1.0),),
                value_type=float,
                allow_custom=True,
            ),
            2,
            2.0,
            id="choice-custom-float-from-int",
        ),
        pytest.param(
            DateFieldSpec(display_name="D"),
            dt.date(2026, 6, 15),
            dt.date(2026, 6, 15),
            id="date-valid",
        ),
        pytest.param(
            TimeFieldSpec(display_name="T"),
            dt.time(9, 30, 0),
            dt.time(9, 30, 0),
            id="time-valid",
        ),
        pytest.param(
            DatetimeFieldSpec(display_name="DT"),
            dt.datetime(2026, 6, 15, 9, 30, tzinfo=dt.UTC),
            dt.datetime(2026, 6, 15, 9, 30, tzinfo=dt.UTC),
            id="datetime-valid",
        ),
    ],
)
def test_validate_field_value_accepts_valid_inputs(
    spec: Any, value: object, expected: object
) -> None:
    """validate_field_value accepts valid values across all spec types."""
    assert validate_field_value(spec, value) == expected


def _untyped(value: object) -> Any:
    return value


@pytest.mark.parametrize(
    ("spec", "value", "exc_type"),
    [
        pytest.param(BoolFieldSpec(display_name="B"), 1, TypeError, id="bool-int"),
        pytest.param(
            IntFieldSpec(display_name="I"), True, TypeError, id="int-rejects-bool"
        ),
        pytest.param(
            IntFieldSpec(display_name="I"), 1.5, TypeError, id="int-rejects-float"
        ),
        pytest.param(
            IntFieldSpec(display_name="I", min=1), 0, ValueError, id="int-below-min"
        ),
        pytest.param(
            IntFieldSpec(display_name="I", max=5), 6, ValueError, id="int-above-max"
        ),
        pytest.param(
            IntFieldSpec(display_name="I", min=1, step=2),
            2,
            ValueError,
            id="int-off-step",
        ),
        pytest.param(
            FloatFieldSpec(display_name="F"),
            False,
            TypeError,
            id="float-rejects-bool",
        ),
        pytest.param(
            FloatFieldSpec(display_name="F"),
            float("nan"),
            ValueError,
            id="float-rejects-nan",
        ),
        pytest.param(
            FloatFieldSpec(display_name="F", min=0.0),
            -0.1,
            ValueError,
            id="float-below-min",
        ),
        pytest.param(
            FloatFieldSpec(display_name="F", max=1.0),
            1.1,
            ValueError,
            id="float-above-max",
        ),
        pytest.param(
            FloatFieldSpec(display_name="F", min=0.0, step=0.5),
            0.3,
            ValueError,
            id="float-off-step",
        ),
        pytest.param(StrFieldSpec(display_name="S"), 123, TypeError, id="str-int"),
        pytest.param(
            StrFieldSpec(display_name="S", max_length=2),
            "abc",
            ValueError,
            id="str-too-long",
        ),
        pytest.param(
            EnumFieldSpec(display_name="E", enum_type=_Band),
            _OtherEnum.ONE,
            TypeError,
            id="enum-wrong-enum",
        ),
        pytest.param(
            EnumFieldSpec(display_name="E", enum_type=None),
            _Band.RACE,
            TypeError,
            id="enum-unbound",
        ),
        pytest.param(
            ChoiceFieldSpec(display_name="C", choices=(), value_type=None),
            "a",
            TypeError,
            id="choice-unbound",
        ),
        pytest.param(
            ChoiceFieldSpec(
                display_name="C",
                choices=(FieldChoice("One", 1),),
                value_type=int,
            ),
            True,
            TypeError,
            id="choice-int-rejects-bool",
        ),
        pytest.param(
            ChoiceFieldSpec(
                display_name="C",
                choices=(FieldChoice("One", 1),),
                value_type=int,
            ),
            2,
            ValueError,
            id="choice-not-in-static-list",
        ),
        pytest.param(
            DateFieldSpec(display_name="D"),
            dt.datetime(2026, 6, 15, 12, 0, tzinfo=dt.UTC),
            TypeError,
            id="date-rejects-datetime",
        ),
        pytest.param(
            DateFieldSpec(display_name="D"),
            "2026-06-15",
            TypeError,
            id="date-rejects-str",
        ),
        pytest.param(
            TimeFieldSpec(display_name="T"),
            "09:30",
            TypeError,
            id="time-rejects-str",
        ),
        pytest.param(
            DatetimeFieldSpec(display_name="DT"),
            dt.date(2026, 6, 15),
            TypeError,
            id="datetime-rejects-date",
        ),
    ],
)
def test_validate_field_value_rejects_invalid_inputs(
    spec: Any, value: object, exc_type: type[Exception]
) -> None:
    """validate_field_value rejects type mismatches and constraint violations."""
    with pytest.raises(exc_type):
        validate_field_value(spec, value)


async def test_resolve_and_validate_dynamic_choices() -> None:
    """Static, sync, and async choice providers resolve and validate properly."""

    @field_schema
    class _PortSchema(FieldSchema):
        sync_port: str = choice_field(
            display_name_key=LocalizationKey("sync_port"), choices=_sync_ports
        )
        async_port: str = choice_field(
            display_name_key=LocalizationKey("async_port"), choices=_async_ports
        )
        custom_port: str = choice_field(
            display_name_key=LocalizationKey("custom_port"),
            choices=_async_ports,
            allow_custom=True,
        )

    specs = get_field_specs(_PortSchema)
    assert (
        await resolve_field_choices(
            specs["sync_port"]  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        )
        == _sync_ports()
    )
    assert (
        await resolve_field_choices(
            specs["async_port"]  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        )
        == await _async_ports()
    )
    assert await resolve_field_choices(
        get_field_specs(_FullSchema)["baud"]  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
    ) == (
        FieldChoice("57600", 57600),
        FieldChoice("115200", 115200),
    )

    assert has_dynamic_choices(_FullSchema) is False
    assert has_dynamic_choices(_PortSchema) is True
    assert await resolve_schema_choices(_FullSchema) == {}

    resolved_ports = await resolve_schema_choices(_PortSchema)
    assert resolved_ports == {
        "sync_port": _sync_ports(),
        "async_port": await _async_ports(),
        "custom_port": await _async_ports(),
    }

    with pytest.raises(RuntimeError, match="must be pre-resolved"):
        validate_schema_values(_PortSchema, {"async_port": "/dev/ttyACM1"})

    # allow_custom=True dynamic fields validate synchronously without pre-resolution.
    assert validate_schema_values(_PortSchema, {"custom_port": "/dev/my-symlink"}) == {
        "custom_port": "/dev/my-symlink"
    }

    valid = validate_schema_values(
        _PortSchema,
        {
            "sync_port": "/dev/ttyUSB0",
            "async_port": "/dev/ttyACM1",
            "custom_port": "/dev/my-symlink",
        },
        resolved_choices=resolved_ports,
    )
    assert valid == {
        "sync_port": "/dev/ttyUSB0",
        "async_port": "/dev/ttyACM1",
        "custom_port": "/dev/my-symlink",
    }

    with pytest.raises(ValueError, match="not a valid choice"):
        validate_schema_values(
            _PortSchema,
            {"async_port": "/dev/ttyUSB9"},
            resolved_choices=resolved_ports,
        )

    with pytest.raises(ValueError, match="Unknown field"):
        validate_schema_values(_PortSchema, {"unknown": "x"})


def test_build_schema_instance_strict_and_ignore_invalid() -> None:
    """build_schema_instance enforces strict mode and tolerates stale keys."""
    strict = build_schema_instance(
        _FullSchema,
        {"port": "/dev/ttyUSB0", "retries": 6},
    )
    assert strict == _FullSchema(port="/dev/ttyUSB0", retries=6)

    with pytest.raises(ValueError, match="Unknown field"):
        build_schema_instance(_FullSchema, {"port": "/dev/ttyUSB0", "stale": 1})

    with pytest.raises(ValueError, match="<= 10"):
        build_schema_instance(_FullSchema, {"port": "/dev/ttyUSB0", "retries": 999})

    with pytest.raises(TypeError):
        build_schema_instance(_FullSchema, {})

    tolerant = build_schema_instance(
        _FullSchema,
        {
            "port": "/dev/ttyUSB0",
            "retries": 999,
            "enabled": "not-bool",
            "obsolete": "ignored",
        },
        ignore_invalid=True,
    )
    assert tolerant == _FullSchema(port="/dev/ttyUSB0")


def test_field_schema_local_enum_and_explicit_defaults() -> None:
    """@field_schema resolves local Enum hints and validates bool/str defaults."""

    class _LocalMode(Enum):
        FAST = 1
        SAFE = 2

    @field_schema
    class _LocalSchema(FieldSchema):
        req_flag: bool = bool_field(display_name_key=LocalizationKey("req_flag"))
        req_label: str = str_field(display_name_key=LocalizationKey("req_label"))
        req_gain: float = float_field(display_name_key=LocalizationKey("req_gain"))
        flag: bool = bool_field(default=False, display_name_key=LocalizationKey("flag"))
        label: str = str_field(
            default="ok", display_name_key=LocalizationKey("label"), max_length=4
        )
        mode: _LocalMode = enum_field(
            default=_LocalMode.FAST, display_name_key=LocalizationKey("mode")
        )

    inst = _LocalSchema(req_flag=True, req_label="hi", req_gain=1.2)
    assert inst.req_flag is True
    assert inst.req_label == "hi"
    assert inst.req_gain == 1.2
    assert inst.flag is False
    assert inst.label == "ok"
    assert inst.mode is _LocalMode.FAST


def test_apply_schema_updates_atomic_and_tracks_changed_fields() -> None:
    """apply_schema_updates returns exact changed fields and rejects bad updates."""
    current = _FullSchema(port="/dev/ttyUSB0")

    same, changed_none = apply_schema_updates(current, {"retries": 2, "enabled": True})
    assert same is current
    assert changed_none == frozenset()

    updated, changed = apply_schema_updates(
        current, {"retries": 2, "gain": 3.0, "band": _Band.FATSHARK}
    )
    assert updated.gain == 3.0
    assert updated.band is _Band.FATSHARK
    assert changed == frozenset({"gain", "band"})

    with pytest.raises(ValueError, match="Unknown field"):
        apply_schema_updates(current, {"missing": 1})

    with pytest.raises(ValueError, match="<= 10"):
        apply_schema_updates(current, {"gain": 2.0, "retries": 99})


def test_temporal_slider_and_text_format_field_schema() -> None:
    """@field_schema supports date, time, datetime, TextFormat, and use_slider."""

    @field_schema
    class _EventMetaSchema(FieldSchema):
        req_date: dt.date = date_field(
            display_name_key=LocalizationKey("required_date")
        )
        req_time: dt.time = time_field(
            display_name_key=LocalizationKey("required_time")
        )
        req_datetime: dt.datetime = datetime_field(
            display_name_key=LocalizationKey("required_datetime")
        )
        event_date: dt.date = date_field(
            default=dt.date(2026, 7, 4), display_name_key=LocalizationKey("event_date")
        )
        start_time: dt.time = time_field(
            default=dt.time(8, 30, 0), display_name_key=LocalizationKey("start_time")
        )
        published_at: dt.datetime = datetime_field(
            default=dt.datetime(2026, 7, 4, 8, 30, tzinfo=dt.UTC),
            display_name_key=LocalizationKey("published_at"),
        )
        contact_email: str = str_field(
            default="race@example.com",
            display_name_key=LocalizationKey("contact_email"),
            text_format=TextFormat.EMAIL,
        )
        volume: int = int_field(
            default=50,
            display_name_key=LocalizationKey("volume"),
            min=0,
            max=100,
            step=5,
            use_slider=True,
        )
        sensitivity: float = float_field(
            default=0.5,
            display_name_key=LocalizationKey("sensitivity"),
            min=0.0,
            max=1.0,
            step=0.1,
            use_slider=True,
        )

    specs = get_field_specs(_EventMetaSchema)
    assert isinstance(specs["req_date"], DateFieldSpec)
    assert isinstance(specs["req_time"], TimeFieldSpec)
    assert isinstance(specs["req_datetime"], DatetimeFieldSpec)
    assert isinstance(specs["event_date"], DateFieldSpec)
    assert isinstance(specs["start_time"], TimeFieldSpec)
    assert isinstance(specs["published_at"], DatetimeFieldSpec)
    assert isinstance(specs["contact_email"], StrFieldSpec)
    assert specs["contact_email"].text_format is TextFormat.EMAIL
    assert isinstance(specs["volume"], IntFieldSpec)
    assert specs["volume"].use_slider is True
    assert isinstance(specs["sensitivity"], FloatFieldSpec)
    assert specs["sensitivity"].use_slider is True

    inst = _EventMetaSchema(
        req_date=dt.date(2026, 7, 5),
        req_time=dt.time(10, 0, 0),
        req_datetime=dt.datetime(2026, 7, 5, 10, 0, tzinfo=dt.UTC),
    )
    assert inst.event_date == dt.date(2026, 7, 4)
    assert inst.start_time == dt.time(8, 30, 0)

    with pytest.raises(TypeError, match="annotated as date"):

        @field_schema
        class _BadDateAnn(FieldSchema):
            day: str = date_field(display_name_key=LocalizationKey("day"))  # type: ignore[assignment]


def test_public_api_fields_dataclass_transform() -> None:
    """pulsarity.api.fields preserves PEP 681 @dataclass_transform typing."""

    @api_field_schema
    class _ApiSchema(RulesetCustomFields):
        enabled: bool = api_bool_field(
            default=True, display_name_key=LocalizationKey("enabled")
        )
        count: int = api_int_field(display_name_key=LocalizationKey("count"), min=1)

    instance = _ApiSchema(count=3)
    assert instance.enabled is True
    assert instance.count == 3


def test_serialize_and_deserialize_field_and_schema_values() -> None:
    """Serialization unwraps Enums and deserialization coerces and validates."""

    class _NestedInner(Enum):
        INNER = "inner_val"

    class _NestedOuter(Enum):
        OUTER = _NestedInner.INNER

    class _IntMode(IntEnum):
        ONE = 1
        TWO = 2

    class _StrMode(StrEnum):
        FAST = "fast"

    class _BadEnum(Enum):
        BAD = ("not", "serializable")

    @field_schema
    class _PersistSchema(FieldSchema):
        flag: bool = bool_field(default=True, display_name_key=LocalizationKey("flag"))
        count: int = int_field(
            default=5, display_name_key=LocalizationKey("count"), min=1, max=10
        )
        gain: float = float_field(
            default=1.5, display_name_key=LocalizationKey("gain"), min=0.0
        )
        label: str = str_field(
            default="ok", display_name_key=LocalizationKey("label"), max_length=10
        )
        day: dt.date = date_field(
            default=dt.date(2026, 7, 4), display_name_key=LocalizationKey("day")
        )
        at: dt.time = time_field(
            default=dt.time(9, 0), display_name_key=LocalizationKey("at")
        )
        stamp: dt.datetime = datetime_field(
            default=dt.datetime(2026, 7, 4, 9, 0, tzinfo=dt.UTC),
            display_name_key=LocalizationKey("stamp"),
        )
        band: _Band = enum_field(
            default=_Band.RACE, display_name_key=LocalizationKey("band")
        )
        int_mode: _IntMode = enum_field(
            default=_IntMode.ONE, display_name_key=LocalizationKey("int_mode")
        )
        str_mode: _StrMode = enum_field(
            default=_StrMode.FAST, display_name_key=LocalizationKey("str_mode")
        )

    # serialize_field_value handles primitives, Enums, nested Enums, and rejects invalid
    assert serialize_field_value(True) is True
    assert serialize_field_value(42) == 42
    assert serialize_field_value(1.25) == 1.25
    assert serialize_field_value("abc") == "abc"
    assert serialize_field_value(b"raw") == b"raw"
    assert serialize_field_value(_Band.FATSHARK) == "F"
    assert serialize_field_value(_IntMode.TWO) == 2
    assert type(serialize_field_value(_IntMode.TWO)) is int
    assert serialize_field_value(_NestedOuter.OUTER) == "inner_val"

    assert serialize_field_value(None) is None

    with pytest.raises(TypeError, match="Unsupported serialized field value type"):
        serialize_field_value(object())

    with pytest.raises(TypeError, match="Unsupported serialized field value type"):
        serialize_field_value(_BadEnum.BAD)

    with pytest.raises(TypeError, match="requires a @field_schema instance"):
        serialize_schema_values(_PersistSchema)  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]

    instance = _PersistSchema(
        flag=False,
        count=8,
        gain=2.5,
        label="race",
        band=_Band.FATSHARK,
        int_mode=_IntMode.TWO,
    )
    serialized = serialize_schema_values(instance)
    assert serialized == {
        "flag": False,
        "count": 8,
        "gain": 2.5,
        "label": "race",
        "day": dt.date(2026, 7, 4),
        "at": dt.time(9, 0),
        "stamp": dt.datetime(2026, 7, 4, 9, 0, tzinfo=dt.UTC),
        "band": "F",
        "int_mode": 2,
        "str_mode": "fast",
    }

    deserialized = deserialize_schema_values(_PersistSchema, serialized)
    assert build_schema_instance(_PersistSchema, deserialized) == instance

    # deserialize_field_value accepts already-typed Enum, rejects unbound & bool/int
    specs = get_field_specs(_PersistSchema)
    assert deserialize_field_value(specs["band"], _Band.RACE) is _Band.RACE
    assert deserialize_field_value(specs["int_mode"], 2) is _IntMode.TWO

    with pytest.raises(TypeError, match="not bound"):
        deserialize_field_value(EnumFieldSpec(display_name="Unbound"), "x")

    with pytest.raises(TypeError, match="must be an instance of _IntMode"):
        deserialize_field_value(specs["int_mode"], True)

    with pytest.raises(ValueError, match="not a valid _Band"):
        deserialize_field_value(specs["band"], "INVALID")

    with pytest.raises(ValueError, match="not a valid _Band"):
        deserialize_field_value(specs["band"], ["bad"])

    # Strict vs ignore_invalid in deserialize_schema_values
    with pytest.raises(ValueError, match="Unknown field 'stale'"):
        deserialize_schema_values(_PersistSchema, {"stale": 1})

    with pytest.raises(ValueError, match="<= 10"):
        deserialize_schema_values(_PersistSchema, {"count": 99})

    tolerant = deserialize_schema_values(
        _PersistSchema,
        {
            "stale": 1,
            "count": 99,
            "band": "INVALID",
            "int_mode": True,
            "label": "kept",
        },
        ignore_invalid=True,
    )
    assert tolerant == {"label": "kept"}


def test_nullable_fields_across_specifiers_and_runtime() -> None:
    """nullable=True supports None across specifiers, annotations, and codecs."""

    @field_schema
    class _NullableSchema(FieldSchema):
        flag: Annotated[bool | None, "meta"] = bool_field(
            default=None, display_name_key=LocalizationKey("flag"), nullable=True
        )
        count: int | None = int_field(
            default=None,
            display_name_key=LocalizationKey("count"),
            min=1,
            nullable=True,
        )
        gain: float | None = float_field(
            default=None,
            display_name_key=LocalizationKey("gain"),
            min=0.0,
            nullable=True,
        )
        label: str | None = str_field(
            default=None,
            display_name_key=LocalizationKey("label"),
            max_length=10,
            nullable=True,
        )
        day: dt.date | None = date_field(
            default=None, display_name_key=LocalizationKey("day"), nullable=True
        )
        at: dt.time | None = time_field(
            default=None, display_name_key=LocalizationKey("at"), nullable=True
        )
        stamp: dt.datetime | None = datetime_field(
            default=None, display_name_key=LocalizationKey("stamp"), nullable=True
        )
        band: _Band | None = enum_field(
            default=None, display_name_key=LocalizationKey("band"), nullable=True
        )
        choice: str | None = choice_field(
            default=None,
            display_name_key=LocalizationKey("choice"),
            choices=(FieldChoice("A", "a"),),
            nullable=True,
        )

    inst = _NullableSchema()
    assert serialize_schema_values(inst) == {
        "flag": None,
        "count": None,
        "gain": None,
        "label": None,
        "day": None,
        "at": None,
        "stamp": None,
        "band": None,
        "choice": None,
    }

    specs = get_field_specs(_NullableSchema)
    assert deserialize_field_value(specs["band"], None) is None
    assert validate_field_value(specs["count"], None) is None
    assert validate_field_value(specs["count"], 5) == 5

    updated, changed = apply_schema_updates(inst, {"count": 3, "band": _Band.RACE})
    assert changed == frozenset({"count", "band"})
    assert updated.count == 3
    assert updated.band is _Band.RACE

    cleared, changed2 = apply_schema_updates(updated, {"count": None})
    assert changed2 == frozenset({"count"})
    assert cleared.count is None

    rebuilt = build_schema_instance(_NullableSchema, {"count": None, "flag": True})
    assert rebuilt.count is None
    assert rebuilt.flag is True

    with pytest.raises(TypeError, match="cannot be None"):
        validate_field_value(IntFieldSpec(display_name="Strict"), None)

    with pytest.raises(TypeError, match=r"must be annotated as '<type> \| None'"):

        @field_schema
        class _BadNullableAnn(FieldSchema):
            x: int = int_field(
                default=None, display_name_key=LocalizationKey("x"), nullable=True
            )  # ty: ignore[invalid-assignment]

    with pytest.raises(TypeError, match="nullable=False and cannot be annotated"):

        @field_schema
        class _BadNonNullableAnn(FieldSchema):
            x: int | None = int_field(default=1, display_name_key=LocalizationKey("x"))
