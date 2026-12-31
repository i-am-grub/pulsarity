"""Typed dataclass field specifiers for `@field_schema` declarations."""

from dataclasses import MISSING, field
from enum import Enum
from typing import TYPE_CHECKING, Any, Literal, overload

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
from pulsarity._core.fields.validators import validate_localization_key

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Sequence

    from pulsarity._core.localization import LocalizationKey

FIELD_SPEC_KEY = "_pulsarity_field_spec"


def _validate_field_keys(
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None,
) -> tuple[LocalizationKey, LocalizationKey | None]:
    """Validate `display_name_key` and optional `description_key`."""
    validated_name = validate_localization_key(
        display_name_key, name="display_name_key"
    )
    validated_desc = (
        validate_localization_key(description_key, name="description_key")
        if description_key is not None
        else None
    )
    return validated_name, validated_desc


@overload
def bool_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[False] = False,
) -> bool: ...
@overload
def bool_field(
    *,
    default: bool,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[False] = False,
) -> bool: ...
@overload
def bool_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[True],
) -> bool | None: ...
@overload
def bool_field(
    *,
    default: bool | None,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[True],
) -> bool | None: ...
def bool_field(
    *,
    default: Any = MISSING,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: bool = False,
) -> Any:
    """Declare a typed boolean field on a `@field_schema` dataclass.

    Args:
        default: Optional default boolean value (or `None` when `nullable=True`).
        display_name_key: Localization key for the label shown in UIs.
        description_key: Optional localization key for help text.
        nullable: Whether `None` is a valid value for this field.

    Returns:
        A dataclass field descriptor carrying a `BoolFieldSpec`.
    """
    name_key, desc_key = _validate_field_keys(display_name_key, description_key)
    spec = BoolFieldSpec(display_name=name_key, description=desc_key, nullable=nullable)
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def int_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    min: int | None = None,
    max: int | None = None,
    step: int | None = None,
    use_slider: bool = False,
    nullable: Literal[False] = False,
) -> int: ...
@overload
def int_field(
    *,
    default: int,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    min: int | None = None,
    max: int | None = None,
    step: int | None = None,
    use_slider: bool = False,
    nullable: Literal[False] = False,
) -> int: ...
@overload
def int_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    min: int | None = None,
    max: int | None = None,
    step: int | None = None,
    use_slider: bool = False,
    nullable: Literal[True],
) -> int | None: ...
@overload
def int_field(
    *,
    default: int | None,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    min: int | None = None,
    max: int | None = None,
    step: int | None = None,
    use_slider: bool = False,
    nullable: Literal[True],
) -> int | None: ...
def int_field(  # noqa: PLR0913
    *,
    default: Any = MISSING,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    min: int | None = None,  # noqa: A002
    max: int | None = None,  # noqa: A002
    step: int | None = None,
    use_slider: bool = False,
    nullable: bool = False,
) -> Any:
    """Declare a typed integer field on a `@field_schema` dataclass.

    Args:
        default: Optional default integer value (or `None` when `nullable=True`).
        display_name_key: Localization key for the label shown in UIs.
        description_key: Optional localization key for help text.
        min: Optional inclusive minimum value.
        max: Optional inclusive maximum value.
        step: Optional positive step increment.
        use_slider: When `True`, hint UIs to render a range slider (requires
            both `min` and `max`).
        nullable: Whether `None` is a valid value for this field.

    Returns:
        A dataclass field descriptor carrying an `IntFieldSpec`.
    """
    name_key, desc_key = _validate_field_keys(display_name_key, description_key)
    spec = IntFieldSpec(
        display_name=name_key,
        description=desc_key,
        min=min,
        max=max,
        step=step,
        use_slider=use_slider,
        nullable=nullable,
    )
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def float_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    min: float | None = None,
    max: float | None = None,
    step: float | None = None,
    use_slider: bool = False,
    nullable: Literal[False] = False,
) -> float: ...
@overload
def float_field(
    *,
    default: float,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    min: float | None = None,
    max: float | None = None,
    step: float | None = None,
    use_slider: bool = False,
    nullable: Literal[False] = False,
) -> float: ...
@overload
def float_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    min: float | None = None,
    max: float | None = None,
    step: float | None = None,
    use_slider: bool = False,
    nullable: Literal[True],
) -> float | None: ...
@overload
def float_field(
    *,
    default: float | None,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    min: float | None = None,
    max: float | None = None,
    step: float | None = None,
    use_slider: bool = False,
    nullable: Literal[True],
) -> float | None: ...
def float_field(  # noqa: PLR0913
    *,
    default: Any = MISSING,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    min: float | None = None,  # noqa: A002
    max: float | None = None,  # noqa: A002
    step: float | None = None,
    use_slider: bool = False,
    nullable: bool = False,
) -> Any:
    """Declare a typed floating-point field on a `@field_schema` dataclass.

    Args:
        default: Optional default floating-point value (or `None` when
            `nullable=True`).
        display_name_key: Localization key for the label shown in UIs.
        description_key: Optional localization key for help text.
        min: Optional inclusive minimum value.
        max: Optional inclusive maximum value.
        step: Optional positive step increment.
        use_slider: When `True`, hint UIs to render a range slider (requires
            both `min` and `max`).
        nullable: Whether `None` is a valid value for this field.

    Returns:
        A dataclass field descriptor carrying a `FloatFieldSpec`.
    """
    name_key, desc_key = _validate_field_keys(display_name_key, description_key)
    spec = FloatFieldSpec(
        display_name=name_key,
        description=desc_key,
        min=min,
        max=max,
        step=step,
        use_slider=use_slider,
        nullable=nullable,
    )
    if default is not MISSING:
        default = validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def str_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    max_length: int | None = None,
    text_format: TextFormat = TextFormat.PLAIN,
    nullable: Literal[False] = False,
) -> str: ...
@overload
def str_field(
    *,
    default: str,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    max_length: int | None = None,
    text_format: TextFormat = TextFormat.PLAIN,
    nullable: Literal[False] = False,
) -> str: ...
@overload
def str_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    max_length: int | None = None,
    text_format: TextFormat = TextFormat.PLAIN,
    nullable: Literal[True],
) -> str | None: ...
@overload
def str_field(
    *,
    default: str | None,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    max_length: int | None = None,
    text_format: TextFormat = TextFormat.PLAIN,
    nullable: Literal[True],
) -> str | None: ...
def str_field(  # noqa: PLR0913
    *,
    default: Any = MISSING,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    max_length: int | None = None,
    text_format: TextFormat = TextFormat.PLAIN,
    nullable: bool = False,
) -> Any:
    """Declare a typed string field on a `@field_schema` dataclass.

    Args:
        default: Optional default string value (or `None` when `nullable=True`).
        display_name_key: Localization key for the label shown in UIs.
        description_key: Optional localization key for help text.
        max_length: Optional maximum allowed character length.
        text_format: Semantic text format hint (`PLAIN`, `PASSWORD`, `EMAIL`,
            `URL`, or `TEL`).
        nullable: Whether `None` is a valid value for this field.

    Returns:
        A dataclass field descriptor carrying a `StrFieldSpec`.
    """
    name_key, desc_key = _validate_field_keys(display_name_key, description_key)
    spec = StrFieldSpec(
        display_name=name_key,
        description=desc_key,
        max_length=max_length,
        text_format=text_format,
        nullable=nullable,
    )
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def date_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[False] = False,
) -> dt.date: ...
@overload
def date_field(
    *,
    default: dt.date,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[False] = False,
) -> dt.date: ...
@overload
def date_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[True],
) -> dt.date | None: ...
@overload
def date_field(
    *,
    default: dt.date | None,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[True],
) -> dt.date | None: ...
def date_field(
    *,
    default: Any = MISSING,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: bool = False,
) -> Any:
    """Declare a typed `datetime.date` field on a `@field_schema` dataclass.

    Args:
        default: Optional default calendar date value (rejects `datetime`).
        display_name_key: Localization key for the label shown in UIs.
        description_key: Optional localization key for help text.
        nullable: Whether `None` is a valid value for this field.

    Returns:
        A dataclass field descriptor carrying a `DateFieldSpec`.
    """
    name_key, desc_key = _validate_field_keys(display_name_key, description_key)
    spec = DateFieldSpec(display_name=name_key, description=desc_key, nullable=nullable)
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def time_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[False] = False,
) -> dt.time: ...
@overload
def time_field(
    *,
    default: dt.time,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[False] = False,
) -> dt.time: ...
@overload
def time_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[True],
) -> dt.time | None: ...
@overload
def time_field(
    *,
    default: dt.time | None,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[True],
) -> dt.time | None: ...
def time_field(
    *,
    default: Any = MISSING,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: bool = False,
) -> Any:
    """Declare a typed `datetime.time` field on a `@field_schema` dataclass.

    Args:
        default: Optional default time-of-day value (or `None` when
            `nullable=True`).
        display_name_key: Localization key for the label shown in UIs.
        description_key: Optional localization key for help text.
        nullable: Whether `None` is a valid value for this field.

    Returns:
        A dataclass field descriptor carrying a `TimeFieldSpec`.
    """
    name_key, desc_key = _validate_field_keys(display_name_key, description_key)
    spec = TimeFieldSpec(display_name=name_key, description=desc_key, nullable=nullable)
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def datetime_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[False] = False,
) -> dt.datetime: ...
@overload
def datetime_field(
    *,
    default: dt.datetime,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[False] = False,
) -> dt.datetime: ...
@overload
def datetime_field(
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[True],
) -> dt.datetime | None: ...
@overload
def datetime_field(
    *,
    default: dt.datetime | None,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[True],
) -> dt.datetime | None: ...
def datetime_field(
    *,
    default: Any = MISSING,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: bool = False,
) -> Any:
    """Declare a typed `datetime.datetime` field on a `@field_schema` dataclass.

    Args:
        default: Optional default datetime value (or `None` when
            `nullable=True`).
        display_name_key: Localization key for the label shown in UIs.
        description_key: Optional localization key for help text.
        nullable: Whether `None` is a valid value for this field.

    Returns:
        A dataclass field descriptor carrying a `DatetimeFieldSpec`.
    """
    name_key, desc_key = _validate_field_keys(display_name_key, description_key)
    spec = DatetimeFieldSpec(
        display_name=name_key, description=desc_key, nullable=nullable
    )
    if default is not MISSING:
        validate_field_value(spec, default)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def enum_field[E: Enum](
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[False] = False,
) -> E: ...
@overload
def enum_field[E: Enum](
    *,
    default: E,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[False] = False,
) -> E: ...
@overload
def enum_field[E: Enum](
    *,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[True],
) -> E | None: ...
@overload
def enum_field[E: Enum](
    *,
    default: E | None,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: Literal[True],
) -> E | None: ...
def enum_field(
    *,
    default: Any = MISSING,
    display_name_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    nullable: bool = False,
) -> Any:
    """Declare a typed Enum field on a `@field_schema` dataclass.

    Args:
        default: Optional default Enum member (or `None` when `nullable=True`).
        display_name_key: Localization key for the label shown in UIs.
        description_key: Optional localization key for help text.
        nullable: Whether `None` is a valid value for this field.

    Returns:
        A dataclass field descriptor carrying an `EnumFieldSpec`.
    """
    name_key, desc_key = _validate_field_keys(display_name_key, description_key)
    spec = EnumFieldSpec(display_name=name_key, description=desc_key, nullable=nullable)
    if default is not MISSING:
        if default is None:
            if not spec.nullable:
                msg = f"{spec.display_name} cannot be None"
                raise TypeError(msg)
        elif not isinstance(default, Enum):
            msg = "enum_field default must be an Enum member"
            raise TypeError(msg)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})


@overload
def choice_field[T: ChoiceValue](
    *,
    display_name_key: LocalizationKey,
    choices: Sequence[FieldChoice[T]] | ChoiceProvider[T],
    description_key: LocalizationKey | None = None,
    allow_custom: bool = False,
    nullable: Literal[False] = False,
) -> T: ...
@overload
def choice_field[T: ChoiceValue](
    *,
    default: T,
    display_name_key: LocalizationKey,
    choices: Sequence[FieldChoice[T]] | ChoiceProvider[T],
    description_key: LocalizationKey | None = None,
    allow_custom: bool = False,
    nullable: Literal[False] = False,
) -> T: ...
@overload
def choice_field[T: ChoiceValue](
    *,
    display_name_key: LocalizationKey,
    choices: Sequence[FieldChoice[T]] | ChoiceProvider[T],
    description_key: LocalizationKey | None = None,
    allow_custom: bool = False,
    nullable: Literal[True],
) -> T | None: ...
@overload
def choice_field[T: ChoiceValue](
    *,
    default: T | None,
    display_name_key: LocalizationKey,
    choices: Sequence[FieldChoice[T]] | ChoiceProvider[T],
    description_key: LocalizationKey | None = None,
    allow_custom: bool = False,
    nullable: Literal[True],
) -> T | None: ...
def choice_field[T: ChoiceValue](  # noqa: PLR0913
    *,
    default: Any = MISSING,
    display_name_key: LocalizationKey,
    choices: Sequence[FieldChoice[T]] | ChoiceProvider[T],
    description_key: LocalizationKey | None = None,
    allow_custom: bool = False,
    nullable: bool = False,
) -> Any:
    """Declare a typed static or dynamic choice field on a `@field_schema` dataclass.

    Args:
        default: Optional default choice value (or `None` when `nullable=True`).
        display_name_key: Localization key for the label shown in UIs.
        choices: Static sequence of `FieldChoice` items or a sync/async provider.
        description_key: Optional localization key for help text.
        allow_custom: Whether values outside the provided choices are allowed.
        nullable: Whether `None` is a valid value for this field.

    Returns:
        A dataclass field descriptor carrying a `ChoiceFieldSpec`.
    """
    name_key, desc_key = _validate_field_keys(display_name_key, description_key)
    spec = ChoiceFieldSpec(
        display_name=name_key,
        choices=choices,
        description=desc_key,
        allow_custom=allow_custom,
        nullable=nullable,
    )
    if default is not MISSING and default is None and not spec.nullable:
        msg = f"{spec.display_name} cannot be None"
        raise TypeError(msg)
    return field(default=default, metadata={FIELD_SPEC_KEY: spec})
