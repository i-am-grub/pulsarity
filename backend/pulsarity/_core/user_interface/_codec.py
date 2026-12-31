"""Stateless protobuf encoding and decoding for `FieldSpec` definitions.

Separates wire serialization (`ui_pb2.UIValueField`, `ui_pb2.UIValueUpdateRequest`,
and `ui_pb2.UIFormValue`) from live `UIValueField` control state so both
registered `UIValueField` controls and transient `SchemaFormProjection` forms
share one authoritative codec without instantiating `UIElement`s.
"""

import datetime as dt
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, NamedTuple

from google.protobuf.timestamp_pb2 import Timestamp

from pulsarity._core._protobuf import ui_pb2
from pulsarity._core._protobuf.ui_pb2 import FieldType
from pulsarity._core.fields import (
    BoolFieldSpec,
    ChoiceFieldSpec,
    DateFieldSpec,
    DatetimeFieldSpec,
    EnumFieldSpec,
    FieldChoice,
    FloatFieldSpec,
    IntFieldSpec,
    LocalizedTextValue,
    StrFieldSpec,
    TextFormat,
    TimeFieldSpec,
    format_localized_label,
    validate_field_value,
)
from pulsarity._core.localization import LocalizationKey

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from pulsarity._core.fields import FieldSpec, FieldValue

_NANOS_PER_SECOND: Final = 1_000_000_000
_SECONDS_PER_DAY: Final = 86_400
_SECONDS_PER_HOUR: Final = 3600
_SECONDS_PER_MINUTE: Final = 60
_NANOS_PER_MICROSECOND: Final = 1000

_TEXT_FORMAT_FIELD_TYPES: dict[TextFormat, FieldType] = {
    TextFormat.PLAIN: FieldType.FIELD_TYPE_TEXT,
    TextFormat.PASSWORD: FieldType.FIELD_TYPE_PASSWORD,
    TextFormat.EMAIL: FieldType.FIELD_TYPE_EMAIL,
    TextFormat.URL: FieldType.FIELD_TYPE_URL,
    TextFormat.TEL: FieldType.FIELD_TYPE_TEL,
}

_TEMPORAL_FIELD_TYPES: dict[type[FieldSpec], FieldType] = {
    DateFieldSpec: FieldType.FIELD_TYPE_DATE,
    TimeFieldSpec: FieldType.FIELD_TYPE_TIME,
    DatetimeFieldSpec: FieldType.FIELD_TYPE_DATETIME,
}


class SelectOption(NamedTuple):
    """Immutable select option pairing a display label with its domain value."""

    label: LocalizedTextValue
    value: FieldValue


def encode_localized_text(value: LocalizedTextValue) -> ui_pb2.LocalizedText:
    """Encode a `LocalizationKey` or literal `str` into `ui_pb2.LocalizedText`."""
    if isinstance(value, LocalizationKey):
        return ui_pb2.LocalizedText(key=value.qualified)

    return ui_pb2.LocalizedText(literal=value)


@dataclass(frozen=True, slots=True, kw_only=True)
class WireFieldMetadata:
    """Optional `UIElement` wire metadata for `encode_value_field`."""

    element_id: int = 0
    visible: bool = True
    disabled: bool = False


type _FieldTypeResolver = Callable[[Any], FieldType]
type _ValueEncoder = Callable[
    [ui_pb2.UIValueField, Any, FieldValue | None, Mapping[int, SelectOption]], None
]
type _ValueDecoder = Callable[
    [
        Any,
        str,
        ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
        Mapping[int, SelectOption],
    ],
    FieldValue | None,
]


def values_equal(left: object, right: object) -> bool:
    """Compare two values while treating `bool` and `int` as distinct."""
    if isinstance(left, bool) != isinstance(right, bool):
        return False

    return bool(left == right)


def check_option_id(option_id: object) -> int:
    """Validate that a wire option ID is a non-boolean `int`."""
    if isinstance(option_id, bool) or not isinstance(option_id, int):
        msg = "Option ID must be an int"
        raise TypeError(msg)

    return option_id


def find_selected_option_id(
    options: Mapping[int, SelectOption], value: FieldValue | None
) -> int | None:
    """Return the option ID matching `value`, or `None` if unset or custom."""
    if value is None:
        return None

    for opt_id, opt in options.items():
        if values_equal(opt.value, value):
            return opt_id

    return None


def validate_choice_options(
    spec: ChoiceFieldSpec[Any], choices: Sequence[FieldChoice[Any]]
) -> tuple[SelectOption, ...]:
    """Validate a `FieldChoice` sequence against `spec` and reject duplicates.

    Args:
        spec: Bound `ChoiceFieldSpec` defining value validation rules.
        choices: Ordered sequence of `FieldChoice` items.

    Returns:
        Validated `SelectOption` tuple preserving input order.

    Raises:
        TypeError: If an item is not a `FieldChoice` or fails type validation.
        ValueError: If duplicate choice values or constraint violations occur.
    """
    staged: list[SelectOption] = []

    for item in choices:
        if not isinstance(item, FieldChoice):
            msg = "All choices must be FieldChoice instances"
            raise TypeError(msg)

        validated_val = validate_field_value(spec, item.value)

        if validated_val is None:
            msg = "Choice option value cannot be None"
            raise TypeError(msg)

        if any(values_equal(opt.value, validated_val) for opt in staged):
            msg = f"Duplicate choice value: {validated_val!r}"
            raise ValueError(msg)

        staged.append(SelectOption(item.label, validated_val))

    return tuple(staged)


def resolve_select_options(
    spec: EnumFieldSpec | ChoiceFieldSpec[Any],
    choices: Sequence[FieldChoice[Any]] | None = None,
) -> tuple[SelectOption, ...]:
    """Resolve initial `SelectOption` items for an enum or choice `FieldSpec`.

    Args:
        spec: Bound `EnumFieldSpec` or `ChoiceFieldSpec`.
        choices: Optional pre-resolved `FieldChoice` items for `ChoiceFieldSpec`.

    Returns:
        Tuple of `SelectOption` items (empty for unresolved dynamic providers).

    Raises:
        TypeError: If `spec` is unbound or `choices` is passed for `EnumFieldSpec`.
        ValueError: If `choices` contains invalid or duplicate values.
    """
    if isinstance(spec, ChoiceFieldSpec):
        if spec.value_type is None:
            label = format_localized_label(spec.display_name)
            msg = f"{label} choice field is not bound to a schema"
            raise TypeError(msg)

        if choices is not None:
            return validate_choice_options(spec, choices)

        if not callable(spec.choices):
            return tuple(SelectOption(item.label, item.value) for item in spec.choices)

        return ()

    if choices is not None:
        msg = "choices may only be provided for ChoiceFieldSpec"
        raise TypeError(msg)

    if spec.enum_type is None:
        label = format_localized_label(spec.display_name)
        msg = f"{label} enum field is not bound to a schema"
        raise TypeError(msg)

    return tuple(SelectOption(member.name, member) for member in spec.enum_type)


def _number_field_type(spec: IntFieldSpec | FloatFieldSpec) -> FieldType:
    """Resolve `FieldType` for numeric specs based on `use_slider`."""
    return (
        FieldType.FIELD_TYPE_RANGE if spec.use_slider else FieldType.FIELD_TYPE_NUMBER
    )


def _text_field_type(spec: StrFieldSpec) -> FieldType:
    """Resolve `FieldType` for string specs from `text_format`."""
    return _TEXT_FORMAT_FIELD_TYPES[spec.text_format]


def _temporal_field_type(
    spec: DateFieldSpec | TimeFieldSpec | DatetimeFieldSpec,
) -> FieldType:
    """Resolve `FieldType` for temporal specs from the spec class."""
    return _TEMPORAL_FIELD_TYPES[type(spec)]


_FIELD_TYPE_RESOLVERS: dict[type[FieldSpec], _FieldTypeResolver] = {
    BoolFieldSpec: lambda _spec: FieldType.FIELD_TYPE_CHECKBOX,
    IntFieldSpec: _number_field_type,
    FloatFieldSpec: _number_field_type,
    StrFieldSpec: _text_field_type,
    DateFieldSpec: _temporal_field_type,
    TimeFieldSpec: _temporal_field_type,
    DatetimeFieldSpec: _temporal_field_type,
    EnumFieldSpec: lambda _spec: FieldType.FIELD_TYPE_SELECT,
    ChoiceFieldSpec: lambda _spec: FieldType.FIELD_TYPE_SELECT,
}


def spec_to_field_type(spec: FieldSpec) -> FieldType:
    """Return the wire `FieldType` corresponding to `spec`."""
    resolver = _FIELD_TYPE_RESOLVERS.get(type(spec))

    if resolver is None:
        msg = f"Unsupported FieldSpec type: {type(spec).__name__}"
        raise TypeError(msg)

    return resolver(spec)


def _temporal_to_timestamp(
    spec: DateFieldSpec | TimeFieldSpec | DatetimeFieldSpec,
    value: FieldValue | None,
) -> Timestamp | None:
    """Convert a Python date, time, or datetime value into a protobuf `Timestamp`."""
    if value is None:
        return None

    if isinstance(spec, DatetimeFieldSpec) and isinstance(value, dt.datetime):
        ts = Timestamp()
        ts.FromDatetime(value)
        return ts

    if isinstance(spec, DateFieldSpec) and isinstance(value, dt.date):
        dt_val = dt.datetime(
            year=value.year, month=value.month, day=value.day, tzinfo=dt.UTC
        )
        ts = Timestamp()
        ts.FromDatetime(dt_val)
        return ts

    if isinstance(spec, TimeFieldSpec) and isinstance(value, dt.time):
        seconds = (
            (value.hour * _SECONDS_PER_HOUR)
            + (value.minute * _SECONDS_PER_MINUTE)
            + value.second
        )
        return Timestamp(
            seconds=seconds, nanos=value.microsecond * _NANOS_PER_MICROSECOND
        )

    return None


def _timestamp_to_temporal(
    spec: DateFieldSpec | TimeFieldSpec | DatetimeFieldSpec,
    ts: Timestamp,
) -> dt.date | dt.time | dt.datetime:
    """Decode a protobuf `Timestamp` into a Python temporal value matching `spec`."""
    if ts.nanos < 0 or ts.nanos >= _NANOS_PER_SECOND:
        msg = "Invalid timestamp nanoseconds"
        raise ValueError(msg)

    if isinstance(spec, TimeFieldSpec):
        if ts.seconds < 0 or ts.seconds >= _SECONDS_PER_DAY:
            msg = "Time timestamp out of range"
            raise ValueError(msg)

        hour, rem = divmod(ts.seconds, _SECONDS_PER_HOUR)
        minute, second = divmod(rem, _SECONDS_PER_MINUTE)
        return dt.time(hour, minute, second, ts.nanos // _NANOS_PER_MICROSECOND)

    try:
        dt_val = ts.ToDatetime(tzinfo=dt.UTC)
    except (ValueError, OverflowError, OSError) as exc:
        msg = "Invalid timestamp"
        raise ValueError(msg) from exc

    if isinstance(spec, DateFieldSpec):
        return dt_val.date()

    return dt_val


def _coerce_custom_choice_value(
    spec: ChoiceFieldSpec[Any], raw: str
) -> str | int | float:
    """Coerce a custom choice string into `spec.value_type`."""
    value_type = spec.value_type

    if value_type is str:
        return raw

    if value_type is int:
        try:
            return int(raw.strip())
        except ValueError as exc:
            msg = f"{format_localized_label(spec.display_name)} must be an integer"
            raise ValueError(msg) from exc

    if value_type is float:
        try:
            val = float(raw.strip())
        except ValueError as exc:
            msg = f"{format_localized_label(spec.display_name)} must be a finite number"
            raise ValueError(msg) from exc

        if not math.isfinite(val):
            msg = f"{format_localized_label(spec.display_name)} must be a finite number"
            raise ValueError(msg)

        return val

    msg = (
        f"Unsupported custom value type for {format_localized_label(spec.display_name)}"
    )
    raise TypeError(msg)


def _encode_bool(
    message: ui_pb2.UIValueField,
    spec: BoolFieldSpec,
    value: FieldValue | None,
    _options: Mapping[int, SelectOption],
) -> None:
    """Populate `message.boolean` from `value`, leaving unset when nullable `None`."""
    if spec.nullable and value is None:
        return

    message.boolean = bool(value)


def _encode_number(
    message: ui_pb2.UIValueField,
    spec: IntFieldSpec | FloatFieldSpec,
    value: FieldValue | None,
    _options: Mapping[int, SelectOption],
) -> None:
    """Populate `message.number` from numeric `spec` constraints and `value`."""
    num_val = (
        value
        if isinstance(value, (int, float)) and not isinstance(value, bool)
        else None
    )
    message.number.CopyFrom(
        ui_pb2.NumberFieldData(
            value=num_val,
            min=spec.min,
            max=spec.max,
            step=spec.step,
            integer_only=isinstance(spec, IntFieldSpec),
        )
    )


def _encode_text(
    message: ui_pb2.UIValueField,
    spec: StrFieldSpec,
    value: FieldValue | None,
    _options: Mapping[int, SelectOption],
) -> None:
    """Populate `message.text` from `StrFieldSpec` constraints and `value`."""
    text_val = value if isinstance(value, str) else None
    message.text.CopyFrom(
        ui_pb2.TextFieldData(value=text_val, max_length=spec.max_length)
    )


def _encode_temporal(
    message: ui_pb2.UIValueField,
    spec: DateFieldSpec | TimeFieldSpec | DatetimeFieldSpec,
    value: FieldValue | None,
    _options: Mapping[int, SelectOption],
) -> None:
    """Populate `message.datetime` when `value` encodes to a valid `Timestamp`."""
    ts = _temporal_to_timestamp(spec, value)

    if ts is not None:
        message.datetime.CopyFrom(ts)


def _encode_select(
    message: ui_pb2.UIValueField,
    spec: EnumFieldSpec | ChoiceFieldSpec[Any],
    value: FieldValue | None,
    options: Mapping[int, SelectOption],
) -> None:
    """Populate `message.select` from `options`, `spec`, and `value`."""
    allow_custom = isinstance(spec, ChoiceFieldSpec) and spec.allow_custom
    selected_id = find_selected_option_id(options, value)
    custom_value: str | None = None

    if allow_custom and value is not None and selected_id is None:
        custom_value = str(value)

    option_values: dict[int, str] = (
        {opt_id: str(opt.value) for opt_id, opt in options.items()}
        if allow_custom
        else {}
    )

    message.select.CopyFrom(
        ui_pb2.SelectFieldData(
            mapping={
                opt_id: encode_localized_text(opt.label)
                for opt_id, opt in options.items()
            },
            selected=selected_id,
            allow_custom=allow_custom,
            custom_value=custom_value,
            option_values=option_values,
        )
    )


_VALUE_ENCODERS: dict[type[FieldSpec], _ValueEncoder] = {
    BoolFieldSpec: _encode_bool,
    IntFieldSpec: _encode_number,
    FloatFieldSpec: _encode_number,
    StrFieldSpec: _encode_text,
    DateFieldSpec: _encode_temporal,
    TimeFieldSpec: _encode_temporal,
    DatetimeFieldSpec: _encode_temporal,
    EnumFieldSpec: _encode_select,
    ChoiceFieldSpec: _encode_select,
}


def encode_value_field(
    spec: FieldSpec,
    value: FieldValue | None,
    *,
    metadata: WireFieldMetadata | None = None,
    options: Mapping[int, SelectOption] | None = None,
) -> ui_pb2.UIValueField:
    """Serialize `spec` metadata, constraints, options, and `value` to protobuf.

    Args:
        spec: Bound `FieldSpec` describing the field.
        value: Current domain value (or `None` when unset).
        metadata: Optional wire metadata (`element_id`, `visible`, `disabled`).
        options: Select option mapping for `EnumFieldSpec` / `ChoiceFieldSpec`.

    Returns:
        Populated `ui_pb2.UIValueField` message.

    Raises:
        TypeError: If `spec` is not a supported `FieldSpec` type.
    """
    field_type = spec_to_field_type(spec)
    encoder = _VALUE_ENCODERS[type(spec)]
    meta = metadata if metadata is not None else WireFieldMetadata()
    message = ui_pb2.UIValueField(
        element_id=meta.element_id,
        visible=meta.visible,
        label=encode_localized_text(spec.display_name),
        description=(
            encode_localized_text(spec.description)
            if spec.description is not None
            else None
        ),
        disabled=meta.disabled,
        nullable=spec.nullable,
        field_type=field_type,
    )
    encoder(message, spec, value, options if options is not None else {})
    return message


def _decode_bool(
    spec: BoolFieldSpec,
    which: str,
    message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    _options: Mapping[int, SelectOption],
) -> bool:
    """Decode a boolean payload from `message`."""
    if which != "boolean":
        msg = f"{format_localized_label(spec.display_name)} expects a boolean update"
        raise TypeError(msg)

    return message.boolean


def _decode_number(
    spec: IntFieldSpec | FloatFieldSpec,
    which: str,
    message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    _options: Mapping[int, SelectOption],
) -> int | float:
    """Decode a numeric payload from `message`, enforcing finite/integer rules."""
    if which != "number":
        msg = f"{format_localized_label(spec.display_name)} expects a numeric update"
        raise TypeError(msg)

    if not math.isfinite(message.number):
        msg = f"{format_localized_label(spec.display_name)} must be finite"
        raise ValueError(msg)

    if isinstance(spec, IntFieldSpec):
        if not message.number.is_integer():
            msg = f"{format_localized_label(spec.display_name)} must be an integer"
            raise ValueError(msg)

        return int(message.number)

    return message.number


def _decode_text(
    spec: StrFieldSpec,
    which: str,
    message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    _options: Mapping[int, SelectOption],
) -> str:
    """Decode a text payload from `message`."""
    if which != "text":
        msg = f"{format_localized_label(spec.display_name)} expects a text update"
        raise TypeError(msg)

    return message.text


def _decode_temporal(
    spec: DateFieldSpec | TimeFieldSpec | DatetimeFieldSpec,
    which: str,
    message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    _options: Mapping[int, SelectOption],
) -> dt.date | dt.time | dt.datetime:
    """Decode a `Timestamp` payload from `message` into a Python temporal value."""
    if which != "datetime":
        msg = f"{format_localized_label(spec.display_name)} expects a datetime update"
        raise TypeError(msg)

    return _timestamp_to_temporal(spec, message.datetime)


def _decode_select(
    spec: EnumFieldSpec | ChoiceFieldSpec[Any],
    which: str,
    message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    options: Mapping[int, SelectOption],
) -> FieldValue:
    """Decode an `option_id` or `custom_value` selection payload from `message`."""
    if which == "option_id":
        checked_id = check_option_id(message.option_id)
        option = options.get(checked_id)

        if option is None:
            label = format_localized_label(spec.display_name)
            msg = f"Option ID {checked_id} is not valid for {label}"
            raise ValueError(msg)

        return option.value

    if which == "custom_value":
        if not (isinstance(spec, ChoiceFieldSpec) and spec.allow_custom):
            label = format_localized_label(spec.display_name)
            msg = f"{label} does not allow custom values"
            raise ValueError(msg)

        return _coerce_custom_choice_value(spec, message.custom_value)

    msg = f"{format_localized_label(spec.display_name)} expects a selection update"
    raise TypeError(msg)


_VALUE_DECODERS: dict[type[FieldSpec], _ValueDecoder] = {
    BoolFieldSpec: _decode_bool,
    IntFieldSpec: _decode_number,
    FloatFieldSpec: _decode_number,
    StrFieldSpec: _decode_text,
    DateFieldSpec: _decode_temporal,
    TimeFieldSpec: _decode_temporal,
    DatetimeFieldSpec: _decode_temporal,
    EnumFieldSpec: _decode_select,
    ChoiceFieldSpec: _decode_select,
}


def decode_protobuf_value(
    spec: FieldSpec,
    which: str,
    message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    *,
    options: Mapping[int, SelectOption] | None = None,
) -> FieldValue | None:
    """Decode a protobuf `oneof` payload into a Python domain value for `spec`.

    Args:
        spec: Bound `FieldSpec` describing expected wire variant and type.
        which: Active oneof field name (`"text"`, `"boolean"`, `"number"`,
            `"datetime"`, `"option_id"`, `"custom_value"`, or `"clear"`).
        message: Source `UIValueUpdateRequest` or `UIFormValue` message.
        options: Select option mapping for `EnumFieldSpec` / `ChoiceFieldSpec`.

    Returns:
        Decoded Python domain value (or `None` for `"clear"`), not yet
        range/constraint-validated by `validate_field_value`.

    Raises:
        TypeError: If `spec` is unsupported or `which` does not match `spec`.
        ValueError: If numeric, temporal, option ID, custom choice, or clear
            values are invalid.
    """
    if which == "clear":
        if not message.clear:
            msg = "Clear update must be True"
            raise ValueError(msg)

        if not spec.nullable:
            msg = f"{format_localized_label(spec.display_name)} is not nullable"
            raise ValueError(msg)

        return None

    decoder = _VALUE_DECODERS.get(type(spec))

    if decoder is None:
        msg = f"Unsupported FieldSpec type: {type(spec).__name__}"
        raise TypeError(msg)

    return decoder(spec, which, message, options if options is not None else {})
