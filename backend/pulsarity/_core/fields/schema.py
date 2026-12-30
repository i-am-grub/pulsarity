"""Schema base class, `@field_schema` decorator, and spec introspection."""

import datetime as dt
from dataclasses import MISSING, dataclass, fields, is_dataclass, replace
from enum import Enum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, dataclass_transform, get_type_hints

from pulsarity._core.fields.specifiers import (
    FIELD_SPEC_KEY,
    bool_field,
    choice_field,
    date_field,
    datetime_field,
    enum_field,
    float_field,
    int_field,
    str_field,
    time_field,
)
from pulsarity._core.fields.specs import (
    BoolFieldSpec,
    ChoiceFieldSpec,
    DateFieldSpec,
    DatetimeFieldSpec,
    EnumFieldSpec,
    FieldSpec,
    FloatFieldSpec,
    IntFieldSpec,
    StrFieldSpec,
    TimeFieldSpec,
    is_choice_provider,
    validate_field_value,
    validate_static_choices,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from dataclasses import Field

_SCHEMA_SPECS_ATTR = "_pulsarity_field_specs"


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
    DateFieldSpec: dt.date,
    TimeFieldSpec: dt.time,
    DatetimeFieldSpec: dt.datetime,
}


def _bind_and_validate_spec(
    field_name: str, raw_spec: FieldSpec, ann: Any
) -> FieldSpec:
    """Validate a field's type annotation against its specifier and bind metadata.

    Args:
        field_name: Name of the schema field being validated.
        raw_spec: Unbound `FieldSpec` attached via `*_field()` metadata.
        ann: Resolved type annotation for `field_name`.

    Returns:
        The validated (and bound, for enum/choice specs) `FieldSpec`.

    Raises:
        TypeError: If the annotation does not match `raw_spec` or static
            choices have incompatible types.
        ValueError: If static choices contain duplicates or empty labels.
    """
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

        if not is_choice_provider(raw_spec.choices):
            validate_static_choices(raw_spec.choices, ann)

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
        date_field,
        time_field,
        datetime_field,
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
        raw_spec = f.metadata.get(FIELD_SPEC_KEY)

        if not isinstance(
            raw_spec,
            (
                BoolFieldSpec,
                IntFieldSpec,
                FloatFieldSpec,
                StrFieldSpec,
                DateFieldSpec,
                TimeFieldSpec,
                DatetimeFieldSpec,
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
