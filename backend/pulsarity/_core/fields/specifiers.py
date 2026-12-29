"""Typed dataclass field specifiers for `@field_schema` declarations."""

from dataclasses import MISSING, field
from enum import Enum
from typing import TYPE_CHECKING, Any, overload

from pulsarity._core.fields.specs import (
    BoolFieldSpec,
    ChoiceFieldSpec,
    ChoiceProvider,
    ChoiceValue,
    DateFieldSpec,
    DatetimeFieldSpec,
    EnumFieldSpec,
    FieldChoice,
    FloatFieldSpec,
    IntFieldSpec,
    StrFieldSpec,
    TextFormat,
    TimeFieldSpec,
    validate_field_value,
)

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Sequence

FIELD_SPEC_KEY = "_pulsarity_field_spec"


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
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def int_field(
    *,
    display_name: str,
    description: str | None = None,
    min: int | None = None,
    max: int | None = None,
    step: int | None = None,
    use_slider: bool = False,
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
    use_slider: bool = False,
) -> int: ...
def int_field(  # noqa: PLR0913
    *,
    default: Any = MISSING,
    display_name: str,
    description: str | None = None,
    min: int | None = None,  # noqa: A002
    max: int | None = None,  # noqa: A002
    step: int | None = None,
    use_slider: bool = False,
) -> Any:
    """Declare a typed integer field on a `@field_schema` dataclass.

    Args:
        default: Optional default integer value.
        display_name: Human-readable label shown in UIs.
        description: Optional help text describing the field.
        min: Optional inclusive minimum value.
        max: Optional inclusive maximum value.
        step: Optional positive step increment.
        use_slider: When `True`, hint UIs to render a range slider (requires
            both `min` and `max`).

    Returns:
        A dataclass field descriptor carrying an `IntFieldSpec`.
    """
    spec = IntFieldSpec(
        display_name=display_name,
        description=description,
        min=min,
        max=max,
        step=step,
        use_slider=use_slider,
    )
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def float_field(
    *,
    display_name: str,
    description: str | None = None,
    min: float | None = None,
    max: float | None = None,
    step: float | None = None,
    use_slider: bool = False,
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
    use_slider: bool = False,
) -> float: ...
def float_field(  # noqa: PLR0913
    *,
    default: Any = MISSING,
    display_name: str,
    description: str | None = None,
    min: float | None = None,  # noqa: A002
    max: float | None = None,  # noqa: A002
    step: float | None = None,
    use_slider: bool = False,
) -> Any:
    """Declare a typed floating-point field on a `@field_schema` dataclass.

    Args:
        default: Optional default floating-point value.
        display_name: Human-readable label shown in UIs.
        description: Optional help text describing the field.
        min: Optional inclusive minimum value.
        max: Optional inclusive maximum value.
        step: Optional positive step increment.
        use_slider: When `True`, hint UIs to render a range slider (requires
            both `min` and `max`).

    Returns:
        A dataclass field descriptor carrying a `FloatFieldSpec`.
    """
    spec = FloatFieldSpec(
        display_name=display_name,
        description=description,
        min=min,
        max=max,
        step=step,
        use_slider=use_slider,
    )
    if default is not MISSING:
        default = validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def str_field(
    *,
    display_name: str,
    description: str | None = None,
    max_length: int | None = None,
    text_format: TextFormat = TextFormat.PLAIN,
) -> str: ...
@overload
def str_field(
    *,
    default: str,
    display_name: str,
    description: str | None = None,
    max_length: int | None = None,
    text_format: TextFormat = TextFormat.PLAIN,
) -> str: ...
def str_field(
    *,
    default: Any = MISSING,
    display_name: str,
    description: str | None = None,
    max_length: int | None = None,
    text_format: TextFormat = TextFormat.PLAIN,
) -> Any:
    """Declare a typed string field on a `@field_schema` dataclass.

    Args:
        default: Optional default string value.
        display_name: Human-readable label shown in UIs.
        description: Optional help text describing the field.
        max_length: Optional maximum allowed character length.
        text_format: Semantic text format hint (`PLAIN`, `PASSWORD`, `EMAIL`,
            `URL`, or `TEL`).

    Returns:
        A dataclass field descriptor carrying a `StrFieldSpec`.
    """
    spec = StrFieldSpec(
        display_name=display_name,
        description=description,
        max_length=max_length,
        text_format=text_format,
    )
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def date_field(
    *,
    display_name: str,
    description: str | None = None,
) -> dt.date: ...
@overload
def date_field(
    *,
    default: dt.date,
    display_name: str,
    description: str | None = None,
) -> dt.date: ...
def date_field(
    *,
    default: Any = MISSING,
    display_name: str,
    description: str | None = None,
) -> Any:
    """Declare a typed `datetime.date` field on a `@field_schema` dataclass.

    Args:
        default: Optional default calendar date value (rejects `datetime`).
        display_name: Human-readable label shown in UIs.
        description: Optional help text describing the field.

    Returns:
        A dataclass field descriptor carrying a `DateFieldSpec`.
    """
    spec = DateFieldSpec(display_name=display_name, description=description)
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def time_field(
    *,
    display_name: str,
    description: str | None = None,
) -> dt.time: ...
@overload
def time_field(
    *,
    default: dt.time,
    display_name: str,
    description: str | None = None,
) -> dt.time: ...
def time_field(
    *,
    default: Any = MISSING,
    display_name: str,
    description: str | None = None,
) -> Any:
    """Declare a typed `datetime.time` field on a `@field_schema` dataclass.

    Args:
        default: Optional default time-of-day value.
        display_name: Human-readable label shown in UIs.
        description: Optional help text describing the field.

    Returns:
        A dataclass field descriptor carrying a `TimeFieldSpec`.
    """
    spec = TimeFieldSpec(display_name=display_name, description=description)
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def datetime_field(
    *,
    display_name: str,
    description: str | None = None,
) -> dt.datetime: ...
@overload
def datetime_field(
    *,
    default: dt.datetime,
    display_name: str,
    description: str | None = None,
) -> dt.datetime: ...
def datetime_field(
    *,
    default: Any = MISSING,
    display_name: str,
    description: str | None = None,
) -> Any:
    """Declare a typed `datetime.datetime` field on a `@field_schema` dataclass.

    Args:
        default: Optional default datetime value.
        display_name: Human-readable label shown in UIs.
        description: Optional help text describing the field.

    Returns:
        A dataclass field descriptor carrying a `DatetimeFieldSpec`.
    """
    spec = DatetimeFieldSpec(display_name=display_name, description=description)
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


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
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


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
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})
