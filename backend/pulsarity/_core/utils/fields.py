"""Typed dataclass field schemas and validation helpers."""

import math
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import MISSING, dataclass, field, fields, is_dataclass, replace
from enum import Enum
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    TypeIs,
    dataclass_transform,
    get_type_hints,
    overload,
)

if TYPE_CHECKING:
    from dataclasses import Field

type ChoiceValue = str | int | float
type FieldValue = bool | int | float | str | Enum

_FIELD_SPEC_KEY = "_pulsarity_field_spec"
_SCHEMA_SPECS_ATTR = "_pulsarity_field_specs"
_STEP_REL_TOL = 1e-9
_STEP_ABS_TOL = 1e-12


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


def _validate_display_name(display_name: str) -> None:
    if not isinstance(display_name, str) or not display_name.strip():
        msg = "display_name must be a non-empty string"
        raise ValueError(msg)


def _check_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{name} must be an int"
        raise TypeError(msg)
    return value


def _check_finite_float(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        msg = f"{name} must be a real number"
        raise TypeError(msg)
    result = float(value)
    if not math.isfinite(result):
        msg = f"{name} must be finite"
        raise ValueError(msg)
    return result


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


def _validate_static_choices[T: ChoiceValue](
    choices: Sequence[FieldChoice[T]], value_type: type[Any] | None = None
) -> tuple[FieldChoice[T], ...]:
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


@dataclass(frozen=True, slots=True, kw_only=True)
class BoolFieldSpec:
    """Metadata specification for a boolean field."""

    display_name: str
    description: str | None = None

    def __post_init__(self) -> None:
        _validate_display_name(self.display_name)


@dataclass(frozen=True, slots=True, kw_only=True)
class IntFieldSpec:
    """Metadata specification for an integer field."""

    display_name: str
    description: str | None = None
    min: int | None = None
    max: int | None = None
    step: int | None = None

    def __post_init__(self) -> None:
        _validate_display_name(self.display_name)
        if self.min is not None:
            _check_int(self.min, "min")
        if self.max is not None:
            _check_int(self.max, "max")
        if self.min is not None and self.max is not None and self.min > self.max:
            msg = "min must be less than or equal to max"
            raise ValueError(msg)
        if self.step is not None:
            step = _check_int(self.step, "step")
            if step <= 0:
                msg = "step must be greater than 0"
                raise ValueError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class FloatFieldSpec:
    """Metadata specification for a floating-point field."""

    display_name: str
    description: str | None = None
    min: float | None = None
    max: float | None = None
    step: float | None = None

    def __post_init__(self) -> None:
        _validate_display_name(self.display_name)
        min_val = _check_finite_float(self.min, "min") if self.min is not None else None
        max_val = _check_finite_float(self.max, "max") if self.max is not None else None
        if min_val is not None and max_val is not None and min_val > max_val:
            msg = "min must be less than or equal to max"
            raise ValueError(msg)
        if self.step is not None:
            step_val = _check_finite_float(self.step, "step")
            if step_val <= 0:
                msg = "step must be greater than 0"
                raise ValueError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class StrFieldSpec:
    """Metadata specification for a string field."""

    display_name: str
    description: str | None = None
    max_length: int | None = None

    def __post_init__(self) -> None:
        _validate_display_name(self.display_name)
        if self.max_length is not None:
            max_len = _check_int(self.max_length, "max_length")
            if max_len < 0:
                msg = "max_length must be non-negative"
                raise ValueError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class EnumFieldSpec:
    """Metadata specification for an Enum field."""

    display_name: str
    enum_type: type[Enum] | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        _validate_display_name(self.display_name)


@dataclass(frozen=True, slots=True, kw_only=True)
class ChoiceFieldSpec[T: ChoiceValue]:
    """Metadata specification for a static or dynamic choice field."""

    display_name: str
    choices: Sequence[FieldChoice[T]] | ChoiceProvider[T]
    value_type: type[Any] | None = None
    description: str | None = None
    allow_custom: bool = False

    def __post_init__(self) -> None:
        _validate_display_name(self.display_name)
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
            _validate_static_choices(self.choices, self.value_type),
        )


type FieldSpec = (
    BoolFieldSpec
    | IntFieldSpec
    | FloatFieldSpec
    | StrFieldSpec
    | EnumFieldSpec
    | ChoiceFieldSpec[Any]
)


@overload
def bool_field(
    *,
    display_name: str,
    description: str | None = None,
) -> bool: ...
@overload
def bool_field(
    *,
    default: bool,
    display_name: str,
    description: str | None = None,
) -> bool: ...
def bool_field(
    *,
    default: Any = MISSING,
    display_name: str,
    description: str | None = None,
) -> Any:
    """Declare a typed boolean field on a `@field_schema` dataclass.

    Args:
        default: Optional default boolean value.
        display_name: Human-readable label shown in UIs.
        description: Optional help text describing the field.

    Returns:
        A dataclass field descriptor carrying a `BoolFieldSpec`.
    """
    spec = BoolFieldSpec(display_name=display_name, description=description)
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={_FIELD_SPEC_KEY: spec})


@overload
def int_field(
    *,
    display_name: str,
    description: str | None = None,
    min: int | None = None,
    max: int | None = None,
    step: int | None = None,
) -> int: ...
@overload
def int_field(
    *,
    default: int,
    display_name: str,
    description: str | None = None,
    min: int | None = None,
    max: int | None = None,
    step: int | None = None,
) -> int: ...
def int_field(  # noqa: PLR0913
    *,
    default: Any = MISSING,
    display_name: str,
    description: str | None = None,
    min: int | None = None,  # noqa: A002
    max: int | None = None,  # noqa: A002
    step: int | None = None,
) -> Any:
    """Declare a typed integer field on a `@field_schema` dataclass.

    Args:
        default: Optional default integer value.
        display_name: Human-readable label shown in UIs.
        description: Optional help text describing the field.
        min: Optional inclusive minimum value.
        max: Optional inclusive maximum value.
        step: Optional positive step increment.

    Returns:
        A dataclass field descriptor carrying an `IntFieldSpec`.
    """
    spec = IntFieldSpec(
        display_name=display_name,
        description=description,
        min=min,
        max=max,
        step=step,
    )
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={_FIELD_SPEC_KEY: spec})


@overload
def float_field(
    *,
    display_name: str,
    description: str | None = None,
    min: float | None = None,
    max: float | None = None,
    step: float | None = None,
) -> float: ...
@overload
def float_field(
    *,
    default: float,
    display_name: str,
    description: str | None = None,
    min: float | None = None,
    max: float | None = None,
    step: float | None = None,
) -> float: ...
def float_field(  # noqa: PLR0913
    *,
    default: Any = MISSING,
    display_name: str,
    description: str | None = None,
    min: float | None = None,  # noqa: A002
    max: float | None = None,  # noqa: A002
    step: float | None = None,
) -> Any:
    """Declare a typed floating-point field on a `@field_schema` dataclass.

    Args:
        default: Optional default floating-point value.
        display_name: Human-readable label shown in UIs.
        description: Optional help text describing the field.
        min: Optional inclusive minimum value.
        max: Optional inclusive maximum value.
        step: Optional positive step increment.

    Returns:
        A dataclass field descriptor carrying a `FloatFieldSpec`.
    """
    spec = FloatFieldSpec(
        display_name=display_name,
        description=description,
        min=min,
        max=max,
        step=step,
    )
    if default is not MISSING:
        default = validate_field_value(spec, default)
    return field(default=default, metadata={_FIELD_SPEC_KEY: spec})


@overload
def str_field(
    *,
    display_name: str,
    description: str | None = None,
    max_length: int | None = None,
) -> str: ...
@overload
def str_field(
    *,
    default: str,
    display_name: str,
    description: str | None = None,
    max_length: int | None = None,
) -> str: ...
def str_field(
    *,
    default: Any = MISSING,
    display_name: str,
    description: str | None = None,
    max_length: int | None = None,
) -> Any:
    """Declare a typed string field on a `@field_schema` dataclass.

    Args:
        default: Optional default string value.
        display_name: Human-readable label shown in UIs.
        description: Optional help text describing the field.
        max_length: Optional maximum allowed character length.

    Returns:
        A dataclass field descriptor carrying a `StrFieldSpec`.
    """
    spec = StrFieldSpec(
        display_name=display_name,
        description=description,
        max_length=max_length,
    )
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={_FIELD_SPEC_KEY: spec})


@overload
def enum_field[E: Enum](
    *,
    display_name: str,
    description: str | None = None,
) -> E: ...
@overload
def enum_field[E: Enum](
    *,
    default: E,
    display_name: str,
    description: str | None = None,
) -> E: ...
def enum_field(
    *,
    default: Any = MISSING,
    display_name: str,
    description: str | None = None,
) -> Any:
    """Declare a typed Enum field on a `@field_schema` dataclass.

    Args:
        default: Optional default Enum member.
        display_name: Human-readable label shown in UIs.
        description: Optional help text describing the field.

    Returns:
        A dataclass field descriptor carrying an `EnumFieldSpec`.
    """
    spec = EnumFieldSpec(display_name=display_name, description=description)
    if default is not MISSING and not isinstance(default, Enum):
        msg = "enum_field default must be an Enum member"
        raise TypeError(msg)
    return field(default=default, metadata={_FIELD_SPEC_KEY: spec})


@overload
def choice_field[T: ChoiceValue](
    *,
    display_name: str,
    choices: Sequence[FieldChoice[T]] | ChoiceProvider[T],
    description: str | None = None,
    allow_custom: bool = False,
) -> T: ...
@overload
def choice_field[T: ChoiceValue](
    *,
    default: T,
    display_name: str,
    choices: Sequence[FieldChoice[T]] | ChoiceProvider[T],
    description: str | None = None,
    allow_custom: bool = False,
) -> T: ...
def choice_field[T: ChoiceValue](
    *,
    default: Any = MISSING,
    display_name: str,
    choices: Sequence[FieldChoice[T]] | ChoiceProvider[T],
    description: str | None = None,
    allow_custom: bool = False,
) -> Any:
    """Declare a typed static or dynamic choice field on a `@field_schema` dataclass.

    Args:
        default: Optional default choice value.
        display_name: Human-readable label shown in UIs.
        choices: Static sequence of `FieldChoice` items or a sync/async provider.
        description: Optional help text describing the field.
        allow_custom: Whether values outside the provided choices are allowed.

    Returns:
        A dataclass field descriptor carrying a `ChoiceFieldSpec`.
    """
    spec = ChoiceFieldSpec(
        display_name=display_name,
        choices=choices,
        description=description,
        allow_custom=allow_custom,
    )
    return field(default=default, metadata={_FIELD_SPEC_KEY: spec})


class FieldSchema:
    """Base marker class for typed field-schema dataclasses."""

    __slots__ = ()

    if TYPE_CHECKING:
        __dataclass_fields__: ClassVar[dict[str, Field[Any]]]


_SIMPLE_SPEC_TYPES: dict[type[FieldSpec], type[Any]] = {
    BoolFieldSpec: bool,
    IntFieldSpec: int,
    FloatFieldSpec: float,
    StrFieldSpec: str,
}


def _bind_and_validate_spec(
    field_name: str, raw_spec: FieldSpec, ann: Any
) -> FieldSpec:
    if isinstance(raw_spec, EnumFieldSpec):
        if not (isinstance(ann, type) and issubclass(ann, Enum)):
            msg = (
                f"Field '{field_name}' uses enum_field() and must be annotated "
                "with an Enum subclass"
            )
            raise TypeError(msg)
        return replace(raw_spec, enum_type=ann)

    if isinstance(raw_spec, ChoiceFieldSpec):
        if ann not in (str, int, float):
            msg = (
                f"Field '{field_name}' uses choice_field() and must be annotated as "
                "str, int, or float"
            )
            raise TypeError(msg)
        if not _is_choice_provider(raw_spec.choices):
            _validate_static_choices(raw_spec.choices, ann)
        return replace(raw_spec, value_type=ann)

    expected = _SIMPLE_SPEC_TYPES[type(raw_spec)]
    if ann is not expected:
        msg = f"Field '{field_name}' must be annotated as {expected.__name__}"
        raise TypeError(msg)
    return raw_spec


@dataclass_transform(
    frozen_default=True,
    kw_only_default=True,
    field_specifiers=(
        bool_field,
        int_field,
        float_field,
        str_field,
        enum_field,
        choice_field,
    ),
)
def field_schema[T](cls: type[T]) -> type[T]:
    """Decorate a class as a frozen, slotted, keyword-only typed field schema.

    Validates at class-definition time that every field uses one of the typed
    `*_field()` specifiers, matches its declared annotation, and has a valid
    default value when provided.

    Args:
        cls: The schema class to transform into a dataclass.

    Returns:
        The frozen, slotted, keyword-only dataclass.

    Raises:
        TypeError: If any field lacks a typed specifier or mismatches its annotation.
        ValueError: If any field default violates its specification constraints.
    """
    dc = dataclass(frozen=True, slots=True, kw_only=True)(cls)
    annotations = get_type_hints(dc)
    specs: dict[str, FieldSpec] = {}

    for f in fields(dc):
        raw_spec = f.metadata.get(_FIELD_SPEC_KEY)
        if not isinstance(
            raw_spec,
            (
                BoolFieldSpec,
                IntFieldSpec,
                FloatFieldSpec,
                StrFieldSpec,
                EnumFieldSpec,
                ChoiceFieldSpec,
            ),
        ):
            msg = f"Field '{f.name}' must be defined using a typed *_field() specifier"
            raise TypeError(msg)

        bound_spec = _bind_and_validate_spec(f.name, raw_spec, annotations.get(f.name))
        if f.default is not MISSING:
            validate_field_value(bound_spec, f.default)
        specs[f.name] = bound_spec

    setattr(dc, _SCHEMA_SPECS_ATTR, MappingProxyType(specs))
    return dc


def is_field_schema(cls: object) -> bool:
    """Return whether `cls` is a `@field_schema`-decorated dataclass."""
    return (
        isinstance(cls, type)
        and is_dataclass(cls)
        and _SCHEMA_SPECS_ATTR in cls.__dict__
    )


def get_field_specs(
    schema: type[FieldSchema] | FieldSchema,
) -> Mapping[str, FieldSpec]:
    """Return the immutable mapping of field names to specs for a schema.

    Args:
        schema: A `@field_schema` class or instance.

    Returns:
        An immutable mapping of field name to `FieldSpec`.

    Raises:
        TypeError: If `schema` is not a `@field_schema`-decorated class or instance.
    """
    schema_cls = schema if isinstance(schema, type) else type(schema)
    specs = schema_cls.__dict__.get(_SCHEMA_SPECS_ATTR)
    if specs is None:
        msg = f"{schema_cls.__name__} is not decorated with @field_schema"
        raise TypeError(msg)
    return specs


def _validate_int_value(spec: IntFieldSpec, value: object) -> int:
    val = _check_int(value, spec.display_name)
    if spec.min is not None and val < spec.min:
        msg = f"{spec.display_name} must be >= {spec.min}"
        raise ValueError(msg)
    if spec.max is not None and val > spec.max:
        msg = f"{spec.display_name} must be <= {spec.max}"
        raise ValueError(msg)
    if spec.step is not None:
        base = spec.min if spec.min is not None else 0
        if (val - base) % spec.step != 0:
            msg = f"{spec.display_name} must align with step {spec.step}"
            raise ValueError(msg)
    return val


def _validate_float_value(spec: FloatFieldSpec, value: object) -> float:
    val = _check_finite_float(value, spec.display_name)
    if spec.min is not None and val < spec.min:
        msg = f"{spec.display_name} must be >= {spec.min}"
        raise ValueError(msg)
    if spec.max is not None and val > spec.max:
        msg = f"{spec.display_name} must be <= {spec.max}"
        raise ValueError(msg)
    if spec.step is not None:
        base = spec.min if spec.min is not None else 0.0
        steps = (val - base) / spec.step
        if not math.isclose(
            steps, round(steps), rel_tol=_STEP_REL_TOL, abs_tol=_STEP_ABS_TOL
        ):
            msg = f"{spec.display_name} must align with step {spec.step}"
            raise ValueError(msg)
    return val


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
    if isinstance(spec, BoolFieldSpec):
        if not isinstance(value, bool):
            msg = f"{spec.display_name} must be a bool"
            raise TypeError(msg)
        return value

    if isinstance(spec, IntFieldSpec):
        return _validate_int_value(spec, value)

    if isinstance(spec, FloatFieldSpec):
        return _validate_float_value(spec, value)

    if isinstance(spec, StrFieldSpec):
        if not isinstance(value, str):
            msg = f"{spec.display_name} must be a str"
            raise TypeError(msg)
        if spec.max_length is not None and len(value) > spec.max_length:
            msg = f"{spec.display_name} must be at most {spec.max_length} characters"
            raise ValueError(msg)
        return value

    if isinstance(spec, EnumFieldSpec):
        if spec.enum_type is None or not isinstance(value, spec.enum_type):
            enum_name = (
                spec.enum_type.__name__ if spec.enum_type is not None else "Enum"
            )
            msg = f"{spec.display_name} must be an instance of {enum_name}"
            raise TypeError(msg)
        return value

    return _validate_choice_value(spec, value)


def _is_choice_provider[T: ChoiceValue](
    value: Sequence[FieldChoice[T]] | ChoiceProvider[T],
) -> TypeIs[ChoiceProvider[T]]:
    return callable(value)


async def resolve_field_choices[T: ChoiceValue](
    spec: ChoiceFieldSpec[T],
) -> tuple[FieldChoice[T], ...]:
    """Resolve static or dynamic (sync/async) choices for a `ChoiceFieldSpec`.

    Args:
        spec: The choice field specification.

    Returns:
        A tuple of `FieldChoice` entries.

    Raises:
        TypeError: If a provider returns invalid choice objects or value types.
        ValueError: If a provider returns duplicate choice values.
    """
    choices = spec.choices
    if not _is_choice_provider(choices):
        return tuple(choices)

    provided = choices()
    if isinstance(provided, Awaitable):
        raw_choices = await provided
        return _validate_static_choices(raw_choices, spec.value_type)

    return _validate_static_choices(provided, spec.value_type)


async def validate_schema_values(
    schema: type[FieldSchema] | FieldSchema,
    values: Mapping[str, object],
) -> dict[str, FieldValue]:
    """Validate a mapping of field values, resolving dynamic choice providers.

    Args:
        schema: The `@field_schema` class or instance.
        values: Mapping of field names to candidate values.

    Returns:
        A new dictionary of validated field values.

    Raises:
        ValueError: If an unknown field name or invalid value is provided.
        TypeError: If a value has an incompatible type.
    """
    specs = get_field_specs(schema)
    validated: dict[str, FieldValue] = {}

    for key, raw_val in values.items():
        if key not in specs:
            msg = f"Unknown field '{key}'"
            raise ValueError(msg)

        spec = specs[key]
        val = validate_field_value(spec, raw_val)
        if (
            isinstance(spec, ChoiceFieldSpec)
            and callable(spec.choices)
            and not spec.allow_custom
        ):
            resolved = await resolve_field_choices(spec)
            if val not in {c.value for c in resolved}:
                msg = f"{val!r} is not a valid choice for {spec.display_name}"
                raise ValueError(msg)
        validated[key] = val

    return validated


def build_schema_instance[T: FieldSchema](
    schema: type[T],
    values: Mapping[str, object],
    *,
    ignore_invalid: bool = False,
) -> T:
    """Build a `@field_schema` instance from a mapping of field values.

    Args:
        schema: The `@field_schema` class to instantiate.
        values: Mapping of field names to candidate values.
        ignore_invalid: When `True`, silently skip unknown keys and invalid
            values so field defaults apply. When `False`, raise on errors.

    Returns:
        An instance of `schema`.

    Raises:
        ValueError: If an unknown field or constraint violation occurs in strict mode.
        TypeError: If a value has the wrong type or a required field is missing.
    """
    specs = get_field_specs(schema)
    validated: dict[str, FieldValue] = {}

    for key, raw_val in values.items():
        spec = specs.get(key)
        if spec is None:
            if ignore_invalid:
                continue
            msg = f"Unknown field '{key}'"
            raise ValueError(msg)

        try:
            validated[key] = validate_field_value(spec, raw_val)
        except TypeError, ValueError:
            if ignore_invalid:
                continue
            raise

    return schema(**validated)


def apply_schema_updates[T: FieldSchema](
    current: T,
    updates: Mapping[str, object],
) -> tuple[T, frozenset[str]]:
    """Validate and apply updates to an existing `@field_schema` instance.

    Args:
        current: The current schema instance.
        updates: Mapping of field names to new candidate values.

    Returns:
        A tuple of `(updated_instance, changed_field_names)`. If no field
        values actually changed, returns `(current, frozenset())`.

    Raises:
        ValueError: If an unknown field name or constraint violation is provided.
        TypeError: If a value has an incompatible type.
    """
    specs = get_field_specs(current)
    validated: dict[str, FieldValue] = {}

    for key, raw_val in updates.items():
        spec = specs.get(key)
        if spec is None:
            msg = f"Unknown field '{key}'"
            raise ValueError(msg)
        validated[key] = validate_field_value(spec, raw_val)

    changed = frozenset(
        key for key, val in validated.items() if getattr(current, key) != val
    )
    if not changed:
        return current, frozenset()

    return replace(current, **validated), changed
