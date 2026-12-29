"""Field metadata specifications, choice types, and single-value validation."""

import datetime as dt
import math
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from enum import Enum, auto, unique
from typing import Any, TypeIs

from pulsarity._core.fields.validators import (
    validate_bool_value,
    validate_date_value,
    validate_datetime_value,
    validate_display_name,
    validate_float_constraints,
    validate_float_value,
    validate_int_constraints,
    validate_int_value,
    validate_str_constraints,
    validate_str_value,
    validate_time_value,
)

type ChoiceValue = str | int | float
type FieldValue = bool | int | float | str | dt.date | dt.time | dt.datetime | Enum


@unique
class TextFormat(Enum):
    """Semantic input format hint for string fields."""

    PLAIN = auto()
    PASSWORD = auto()
    EMAIL = auto()
    URL = auto()
    TEL = auto()


@dataclass(frozen=True, slots=True)
class FieldChoice[T: ChoiceValue]:
    """Selectable option for a choice field."""

    label: str
    value: T

    def __post_init__(self) -> None:
        if not isinstance(self.label, str) or not self.label.strip():
            msg = "Choice label must be a non-empty string"
            raise ValueError(msg)


type ChoiceProvider[T: ChoiceValue] = Callable[
    [], Sequence[FieldChoice[T]] | Awaitable[Sequence[FieldChoice[T]]]
]


def _is_choice_value_for_type(value: object, value_type: type[Any]) -> bool:
    if value_type is str:
        return isinstance(value, str)
    if value_type is int:
        return isinstance(value, int) and not isinstance(value, bool)
    return (
        value_type is float
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def validate_static_choices[T: ChoiceValue](
    choices: Sequence[FieldChoice[T]], value_type: type[Any] | None = None
) -> tuple[FieldChoice[T], ...]:
    """Validate and materialize a static sequence of `FieldChoice` items."""
    materialized = tuple(choices)
    seen_values: set[ChoiceValue] = set()
    for choice in materialized:
        if not isinstance(choice, FieldChoice):
            msg = "All choices must be FieldChoice instances"
            raise TypeError(msg)
        if value_type is not None and not _is_choice_value_for_type(
            choice.value, value_type
        ):
            msg = f"Choice value {choice.value!r} does not match {value_type.__name__}"
            raise TypeError(msg)
        if choice.value in seen_values:
            msg = f"Duplicate choice value: {choice.value!r}"
            raise ValueError(msg)
        seen_values.add(choice.value)
    return materialized


def is_choice_provider[T: ChoiceValue](
    value: Sequence[FieldChoice[T]] | ChoiceProvider[T],
) -> TypeIs[ChoiceProvider[T]]:
    """Return whether `value` is a callable choice provider."""
    return callable(value)


@dataclass(frozen=True, slots=True, kw_only=True)
class BoolFieldSpec:
    """Metadata specification for a boolean field."""

    display_name: str
    description: str | None = None

    def __post_init__(self) -> None:
        validate_display_name(self.display_name)


@dataclass(frozen=True, slots=True, kw_only=True)
class IntFieldSpec:
    """Metadata specification for an integer field."""

    display_name: str
    description: str | None = None
    min: int | None = None
    max: int | None = None
    step: int | None = None
    use_slider: bool = False

    def __post_init__(self) -> None:
        validate_display_name(self.display_name)
        validate_int_constraints(min=self.min, max=self.max, step=self.step)
        validate_bool_value(self.use_slider, name="use_slider")
        if self.use_slider and (self.min is None or self.max is None):
            msg = "use_slider requires both min and max"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class FloatFieldSpec:
    """Metadata specification for a floating-point field."""

    display_name: str
    description: str | None = None
    min: float | None = None
    max: float | None = None
    step: float | None = None
    use_slider: bool = False

    def __post_init__(self) -> None:
        validate_display_name(self.display_name)
        validate_float_constraints(min=self.min, max=self.max, step=self.step)
        validate_bool_value(self.use_slider, name="use_slider")
        if self.use_slider and (self.min is None or self.max is None):
            msg = "use_slider requires both min and max"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class StrFieldSpec:
    """Metadata specification for a string field."""

    display_name: str
    description: str | None = None
    max_length: int | None = None
    text_format: TextFormat = TextFormat.PLAIN

    def __post_init__(self) -> None:
        validate_display_name(self.display_name)
        validate_str_constraints(max_length=self.max_length)
        if not isinstance(self.text_format, TextFormat):
            msg = "text_format must be a TextFormat member"
            raise TypeError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class DateFieldSpec:
    """Metadata specification for a calendar `datetime.date` field."""

    display_name: str
    description: str | None = None

    def __post_init__(self) -> None:
        validate_display_name(self.display_name)


@dataclass(frozen=True, slots=True, kw_only=True)
class TimeFieldSpec:
    """Metadata specification for a `datetime.time` field."""

    display_name: str
    description: str | None = None

    def __post_init__(self) -> None:
        validate_display_name(self.display_name)


@dataclass(frozen=True, slots=True, kw_only=True)
class DatetimeFieldSpec:
    """Metadata specification for a `datetime.datetime` field."""

    display_name: str
    description: str | None = None

    def __post_init__(self) -> None:
        validate_display_name(self.display_name)


@dataclass(frozen=True, slots=True, kw_only=True)
class EnumFieldSpec:
    """Metadata specification for an Enum field."""

    display_name: str
    enum_type: type[Enum] | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        validate_display_name(self.display_name)


@dataclass(frozen=True, slots=True, kw_only=True)
class ChoiceFieldSpec[T: ChoiceValue]:
    """Metadata specification for a static or dynamic choice field."""

    display_name: str
    choices: Sequence[FieldChoice[T]] | ChoiceProvider[T]
    value_type: type[Any] | None = None
    description: str | None = None
    allow_custom: bool = False

    def __post_init__(self) -> None:
        validate_display_name(self.display_name)
        validate_bool_value(self.allow_custom, name="allow_custom")
        if callable(self.choices):
            return
        if isinstance(self.choices, (str, bytes)) or not isinstance(
            self.choices, Sequence
        ):
            msg = "choices must be a Sequence of FieldChoice or a callable provider"
            raise TypeError(msg)
        object.__setattr__(
            self,
            "choices",
            validate_static_choices(self.choices, self.value_type),
        )


type FieldSpec = (
    BoolFieldSpec
    | IntFieldSpec
    | FloatFieldSpec
    | StrFieldSpec
    | DateFieldSpec
    | TimeFieldSpec
    | DatetimeFieldSpec
    | EnumFieldSpec
    | ChoiceFieldSpec[Any]
)


def _validate_choice_value(spec: ChoiceFieldSpec[Any], value: object) -> ChoiceValue:
    value_type = spec.value_type
    if value_type is None:
        msg = f"{spec.display_name} choice field is not bound to a schema"
        raise TypeError(msg)
    if not _is_choice_value_for_type(value, value_type) or not isinstance(
        value, (str, int, float)
    ):
        msg = f"{spec.display_name} must be of type {value_type.__name__}"
        raise TypeError(msg)
    typed_val: ChoiceValue = float(value) if value_type is float else value
    if (
        not callable(spec.choices)
        and not spec.allow_custom
        and typed_val not in {c.value for c in spec.choices}
    ):
        msg = f"{typed_val!r} is not a valid choice for {spec.display_name}"
        raise ValueError(msg)
    return typed_val


def _validate_bool_spec(spec: BoolFieldSpec, value: object) -> bool:
    return validate_bool_value(value, name=spec.display_name)


def _validate_int_spec(spec: IntFieldSpec, value: object) -> int:
    return validate_int_value(
        value, name=spec.display_name, min=spec.min, max=spec.max, step=spec.step
    )


def _validate_float_spec(spec: FloatFieldSpec, value: object) -> float:
    return validate_float_value(
        value, name=spec.display_name, min=spec.min, max=spec.max, step=spec.step
    )


def _validate_str_spec(spec: StrFieldSpec, value: object) -> str:
    return validate_str_value(value, name=spec.display_name, max_length=spec.max_length)


def _validate_date_spec(spec: DateFieldSpec, value: object) -> dt.date:
    return validate_date_value(value, name=spec.display_name)


def _validate_time_spec(spec: TimeFieldSpec, value: object) -> dt.time:
    return validate_time_value(value, name=spec.display_name)


def _validate_datetime_spec(spec: DatetimeFieldSpec, value: object) -> dt.datetime:
    return validate_datetime_value(value, name=spec.display_name)


def _validate_enum_spec(spec: EnumFieldSpec, value: object) -> Enum:
    if spec.enum_type is None or not isinstance(value, spec.enum_type):
        enum_name = spec.enum_type.__name__ if spec.enum_type is not None else "Enum"
        msg = f"{spec.display_name} must be an instance of {enum_name}"
        raise TypeError(msg)
    return value


_FIELD_VALIDATORS: dict[type[FieldSpec], Callable[[Any, object], FieldValue]] = {
    BoolFieldSpec: _validate_bool_spec,
    IntFieldSpec: _validate_int_spec,
    FloatFieldSpec: _validate_float_spec,
    StrFieldSpec: _validate_str_spec,
    DateFieldSpec: _validate_date_spec,
    TimeFieldSpec: _validate_time_spec,
    DatetimeFieldSpec: _validate_datetime_spec,
    EnumFieldSpec: _validate_enum_spec,
    ChoiceFieldSpec: _validate_choice_value,
}


def validate_field_value(spec: FieldSpec, value: object) -> FieldValue:
    """Validate and normalize a single field value against its specification.

    Note:
        For dynamic `ChoiceFieldSpec` providers with `allow_custom=False`,
        this synchronous check validates the value type; use
        `validate_schema_values` to enforce membership against live provider
        results.

    Args:
        spec: The field specification.
        value: The candidate value.

    Returns:
        The validated (and normalized, for float/int) value.

    Raises:
        TypeError: If the value has an incompatible type.
        ValueError: If the value violates bounds, length, or choice constraints.
    """
    return _FIELD_VALIDATORS[type(spec)](spec, value)
