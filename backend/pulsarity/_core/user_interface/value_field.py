"""Schema-backed UI value field controls and protobuf translation.

`UIValueField` is the shared abstract base and element store, paired with five
wire-aligned subclasses matching the `oneof value` payloads in `protobuf/ui.proto`:

- `UIBoolField`: `BoolFieldSpec` (`boolean`)
- `UINumberField`: `IntFieldSpec | FloatFieldSpec` (`number`)
- `UITextField`: `StrFieldSpec` (`text`)
- `UITemporalField`: `DateFieldSpec | TimeFieldSpec | DatetimeFieldSpec` (`datetime`)
- `UISelectField`: `EnumFieldSpec | ChoiceFieldSpec` (`select`)
"""

import datetime as dt
import math
from abc import ABC, abstractmethod
from dataclasses import InitVar, dataclass, field
from itertools import count
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, Final, NamedTuple, override

from google.protobuf.timestamp_pb2 import Timestamp

from pulsarity._core._protobuf import ui_pb2
from pulsarity._core._protobuf.ui_pb2 import FieldType, UIElementType
from pulsarity._core.fields import (
    BoolFieldSpec,
    ChoiceFieldSpec,
    DateFieldSpec,
    DatetimeFieldSpec,
    EnumFieldSpec,
    FieldChoice,
    FloatFieldSpec,
    IntFieldSpec,
    StrFieldSpec,
    TextFormat,
    TimeFieldSpec,
    resolve_field_choices,
    validate_bool_value,
    validate_field_value,
)
from pulsarity._core.user_interface.elements import UIElement, _invoke_callback

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from pulsarity._core.fields import FieldSpec, FieldValue
    from pulsarity._core.user_interface.elements import SyncOrAsyncCallback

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


def _values_equal(left: object, right: object) -> bool:
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    return bool(left == right)


def _check_option_id(option_id: object) -> int:
    if isinstance(option_id, bool) or not isinstance(option_id, int):
        msg = "Option ID must be an int"
        raise TypeError(msg)
    return option_id


def _temporal_to_timestamp(
    spec: DateFieldSpec | TimeFieldSpec | DatetimeFieldSpec,
    value: FieldValue | None,
) -> Timestamp | None:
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
        seconds = (value.hour * 3600) + (value.minute * 60) + value.second
        return Timestamp(seconds=seconds, nanos=value.microsecond * 1000)
    return None


@dataclass(eq=False, slots=True, kw_only=True)
class UIValueField[TSpec: FieldSpec = FieldSpec](UIElement[ui_pb2.UIValueField], ABC):
    """Abstract base for schema-backed UI value controls.

    All value and constraint validation delegates to `pulsarity._core.fields`
    via `spec`, providing a single authoritative rulebook across domain schemas
    and UI transport. All subclasses share `UIValueField._store`.
    """

    element_type_id: ClassVar[UIElementType] = UIElementType.ELEMENT_TYPE_VALUE
    _store: ClassVar[dict[int, UIElement[Any]]] = {}
    _spec_types: ClassVar[tuple[type[Any], ...]]

    spec: Final[TSpec]
    disabled: bool = False
    default: InitVar[FieldValue | None] = None
    on_change: SyncOrAsyncCallback[[Any]] | None = None

    _value: FieldValue | None = field(init=False, default=None)

    def __post_init__(
        self,
        auto_register: bool,
        default: FieldValue | None,
    ) -> None:
        if not isinstance(self.spec, self._spec_types):
            expected = ", ".join(cls.__name__ for cls in self._spec_types)
            msg = f"{type(self).__name__} requires {expected}"
            raise TypeError(msg)
        validate_bool_value(self.disabled, name="disabled")
        if default is not None:
            self._value = self._validate_value(default)
        super().__post_init__(auto_register)

    @property
    @abstractmethod
    def field_type(self) -> FieldType:
        """Wire `FieldType` derived from `spec`."""

    @property
    def label(self) -> str:
        """Human-readable control label from `spec.display_name`."""
        return self.spec.display_name

    @property
    def description(self) -> str | None:
        """Optional help text from `spec.description`."""
        return self.spec.description

    @property
    def value(self) -> FieldValue | None:
        """Current validated value of the field."""
        return self._value

    @value.setter
    def value(self, val: FieldValue) -> None:
        self.set_value(val)

    def _validate_value(self, value: object) -> FieldValue:
        return validate_field_value(self.spec, value)

    def set_disabled(self, disabled: bool, *, publish: bool = True) -> None:
        """Update whether user edits to this field are disabled."""
        validated = validate_bool_value(disabled, name="disabled")
        if validated != self.disabled:
            self.disabled = validated
            if publish:
                self.publish_update_event()

    def set_value(self, val: object, *, publish: bool = True) -> FieldValue:
        """Validate against `spec` and set the field value on the server.

        Args:
            val: Candidate value validated via `pulsarity._core.fields`.
            publish: When `True` (default), publish a `UIElementUpdate` if
                registered and the value changed. Pass `False` for quiet
                initialization or echo-loop avoidance.

        Returns:
            The validated (and normalized) value.
        """
        validated = self._validate_value(val)
        if not _values_equal(validated, self._value):
            self._value = validated
            if publish:
                self.publish_update_event()
        return validated

    async def apply_update(
        self, value: object, *, publish: bool = True
    ) -> FieldValue | None:
        """Validate a proposed update, invoke `on_change`, and commit on success.

        If `on_change` raises an exception, the current field value is left
        unchanged and no `UIElementUpdate` is published.

        Args:
            value: Candidate value proposed by a client or caller.
            publish: When `True` (default), publish a `UIElementUpdate` after
                committing a changed value.

        Returns:
            The committed value (or `None` if `on_change` cleared the value).

        Raises:
            ValueError: If the field is disabled or `value` violates `spec`.
            TypeError: If `value` has an incompatible type.
        """
        if self.disabled:
            msg = f"{self.label} is disabled"
            raise ValueError(msg)

        validated = self._validate_value(value)
        if _values_equal(validated, self._value):
            return validated

        previous = self._value
        if self.on_change is not None:
            await _invoke_callback(self.on_change, validated)

        if _values_equal(self._value, previous):
            self._value = validated
            if publish:
                self.publish_update_event()
            return validated

        return self._value

    @abstractmethod
    def _populate_value_message(self, message: ui_pb2.UIValueField) -> None:
        """Populate the type-specific `oneof value` payload on `message`."""

    @abstractmethod
    def decode_protobuf_value(
        self,
        which: str,
        message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    ) -> FieldValue:
        """Decode a protobuf value oneof payload into a Python domain value."""

    async def _apply_protobuf_update(
        self,
        which: str,
        message: ui_pb2.UIValueUpdateRequest,
    ) -> FieldValue | None:
        """Decode and apply a validated `UIValueUpdateRequest` payload."""
        return await self.apply_update(self.decode_protobuf_value(which, message))

    @override
    def element_to_message(self) -> ui_pb2.UIValueField:
        """Serialize the field metadata, constraints, and value to protobuf."""
        message = ui_pb2.UIValueField(
            element_id=self.uid,
            visible=self.visible,
            label=self.label,
            description=self.description,
            disabled=self.disabled,
            field_type=self.field_type,
        )
        self._populate_value_message(message)
        return message

    @override
    def to_element_update_message(self) -> ui_pb2.UIElementUpdate:
        """Convert the value field to a `UIElementUpdate` protobuf message."""
        value = self.element_to_message()
        return ui_pb2.UIElementUpdate(
            element_type=self.element_type_id, element_id=self.uid, value=value
        )

    @override
    @classmethod
    def store_to_message(cls) -> ui_pb2.UIValueFields:
        """Convert all stored value fields to a protobuf message."""
        return ui_pb2.UIValueFields(fields=cls.store_element_message())


@dataclass(eq=False, slots=True, kw_only=True)
class UIBoolField(UIValueField[BoolFieldSpec]):
    """Schema-backed boolean checkbox control (`BoolFieldSpec`)."""

    _spec_types: ClassVar[tuple[type[Any], ...]] = (BoolFieldSpec,)

    @override
    def __post_init__(
        self,
        auto_register: bool,
        default: FieldValue | None,
    ) -> None:
        super().__post_init__(auto_register, False if default is None else default)

    @property
    @override
    def field_type(self) -> FieldType:
        """Checkbox `FieldType`."""
        return FieldType.FIELD_TYPE_CHECKBOX

    @property
    @override
    def value(self) -> bool:
        """Current boolean value (always `True` or `False`)."""
        return bool(self._value)

    @value.setter
    @override
    def value(self, val: FieldValue) -> None:
        self.set_value(val)

    @override
    def _populate_value_message(self, message: ui_pb2.UIValueField) -> None:
        message.boolean = bool(self._value)

    @override
    def decode_protobuf_value(
        self,
        which: str,
        message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    ) -> FieldValue:
        if which != "boolean":
            msg = f"{self.label} expects a boolean update"
            raise TypeError(msg)

        return message.boolean


@dataclass(eq=False, slots=True, kw_only=True)
class UINumberField(UIValueField[IntFieldSpec | FloatFieldSpec]):
    """Schema-backed numeric or slider control (`IntFieldSpec` / `FloatFieldSpec`)."""

    _spec_types: ClassVar[tuple[type[Any], ...]] = (IntFieldSpec, FloatFieldSpec)

    @property
    @override
    def field_type(self) -> FieldType:
        """`FIELD_TYPE_RANGE` when `use_slider` is set, else `FIELD_TYPE_NUMBER`."""
        return (
            FieldType.FIELD_TYPE_RANGE
            if self.spec.use_slider
            else FieldType.FIELD_TYPE_NUMBER
        )

    @override
    def _populate_value_message(self, message: ui_pb2.UIValueField) -> None:
        num_val = (
            self._value
            if isinstance(self._value, (int, float))
            and not isinstance(self._value, bool)
            else None
        )
        message.number.CopyFrom(
            ui_pb2.NumberFieldData(
                value=num_val,
                min=self.spec.min,
                max=self.spec.max,
                step=self.spec.step,
                integer_only=isinstance(self.spec, IntFieldSpec),
            )
        )

    @override
    def decode_protobuf_value(
        self,
        which: str,
        message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    ) -> FieldValue:
        if which != "number":
            msg = f"{self.label} expects a numeric update"
            raise TypeError(msg)

        if not math.isfinite(message.number):
            msg = f"{self.label} must be finite"
            raise ValueError(msg)

        if isinstance(self.spec, IntFieldSpec):
            if not message.number.is_integer():
                msg = f"{self.label} must be an integer"
                raise ValueError(msg)

            return int(message.number)

        return message.number


@dataclass(eq=False, slots=True, kw_only=True)
class UITextField(UIValueField[StrFieldSpec]):
    """Schema-backed string input control covering all `TextFormat` variants."""

    _spec_types: ClassVar[tuple[type[Any], ...]] = (StrFieldSpec,)

    @property
    @override
    def field_type(self) -> FieldType:
        """Text input `FieldType` mapped from `spec.text_format`."""
        return _TEXT_FORMAT_FIELD_TYPES[self.spec.text_format]

    @override
    def _populate_value_message(self, message: ui_pb2.UIValueField) -> None:
        text_val = self._value if isinstance(self._value, str) else None
        message.text.CopyFrom(
            ui_pb2.TextFieldData(value=text_val, max_length=self.spec.max_length)
        )

    @override
    def decode_protobuf_value(
        self,
        which: str,
        message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    ) -> FieldValue:
        if which != "text":
            msg = f"{self.label} expects a text update"
            raise TypeError(msg)

        return message.text


@dataclass(eq=False, slots=True, kw_only=True)
class UITemporalField(UIValueField[DateFieldSpec | TimeFieldSpec | DatetimeFieldSpec]):
    """Schema-backed date, time, or datetime input control."""

    _spec_types: ClassVar[tuple[type[Any], ...]] = (
        DateFieldSpec,
        TimeFieldSpec,
        DatetimeFieldSpec,
    )

    @property
    @override
    def field_type(self) -> FieldType:
        """Temporal `FieldType` mapped from the spec class."""
        return _TEMPORAL_FIELD_TYPES[type(self.spec)]

    @override
    def _populate_value_message(self, message: ui_pb2.UIValueField) -> None:
        ts = _temporal_to_timestamp(self.spec, self._value)
        if ts is not None:
            message.datetime.CopyFrom(ts)

    @override
    def decode_protobuf_value(
        self,
        which: str,
        message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    ) -> FieldValue:
        if which != "datetime":
            msg = f"{self.label} expects a datetime update"
            raise TypeError(msg)

        return _timestamp_to_temporal(self.spec, message.datetime)


class _SelectOption(NamedTuple):
    """Named tuple storing a select option's display label and domain value."""

    label: str
    value: FieldValue


@dataclass(eq=False, slots=True, kw_only=True)
class UISelectField(UIValueField[EnumFieldSpec | ChoiceFieldSpec[Any]]):
    """Schema-backed selectable control for `EnumFieldSpec` and `ChoiceFieldSpec`."""

    _spec_types: ClassVar[tuple[type[Any], ...]] = (EnumFieldSpec, ChoiceFieldSpec)

    choices: InitVar[Sequence[FieldChoice[Any]] | None] = None
    _opt_counter: Iterator[int] = field(default_factory=count, init=False)
    _options: dict[int, _SelectOption] = field(default_factory=dict, init=False)

    def __post_init__(
        self,
        auto_register: bool,
        default: FieldValue | None,
        choices: Sequence[FieldChoice[Any]] | None,
    ) -> None:
        if not isinstance(self.spec, self._spec_types):
            expected = ", ".join(cls.__name__ for cls in self._spec_types)
            msg = f"{type(self).__name__} requires {expected}"
            raise TypeError(msg)
        self._init_options(choices)
        super().__post_init__(auto_register, default)

    def _init_options(self, choices: Sequence[FieldChoice[Any]] | None) -> None:
        spec = self.spec
        if isinstance(spec, ChoiceFieldSpec):
            if spec.value_type is None:
                msg = f"{spec.display_name} choice field is not bound to a schema"
                raise TypeError(msg)

            if choices is not None:
                self.set_choices(choices, publish=False)

            elif not callable(spec.choices):
                for item in spec.choices:
                    self._options[next(self._opt_counter)] = _SelectOption(
                        item.label, item.value
                    )
            return

        if choices is not None:
            msg = "choices may only be provided for ChoiceFieldSpec"
            raise TypeError(msg)

        if spec.enum_type is None:
            msg = f"{spec.display_name} enum field is not bound to a schema"
            raise TypeError(msg)

        for member in spec.enum_type:
            self._options[next(self._opt_counter)] = _SelectOption(member.name, member)

    @property
    @override
    def field_type(self) -> FieldType:
        """Select `FieldType`."""
        return FieldType.FIELD_TYPE_SELECT

    @property
    def selected_option_id(self) -> int | None:
        """Wire option ID matching the current value, or `None` if unset/custom."""
        if self._value is None:
            return None

        for opt_id, opt in self._options.items():
            if _values_equal(opt.value, self._value):
                return opt_id

        return None

    def get_options(self) -> Mapping[int, tuple[str, Any]]:
        """Return a read-only snapshot of option IDs mapped to `(label, value)`."""
        return MappingProxyType(
            {opt_id: (opt.label, opt.value) for opt_id, opt in self._options.items()}
        )

    @override
    def _validate_value(self, value: object) -> FieldValue:
        validated = super()._validate_value(value)
        if (
            isinstance(self.spec, ChoiceFieldSpec)
            and not self.spec.allow_custom
            and not any(
                _values_equal(opt.value, validated) for opt in self._options.values()
            )
        ):
            msg = f"{validated!r} is not a valid choice for {self.spec.display_name}"
            raise ValueError(msg)
        return validated

    async def apply_option_id(
        self, option_id: int, *, publish: bool = True
    ) -> FieldValue | None:
        """Resolve a wire option ID to its domain value and run `apply_update`.

        Args:
            option_id: Wire option ID selected by a client.
            publish: When `True` (default), publish a `UIElementUpdate` on commit.

        Returns:
            The committed domain value (or `None` if `on_change` cleared it).

        Raises:
            TypeError: If `option_id` is not an `int` (including `bool`).
            ValueError: If the field is disabled or `option_id` is not registered.
        """
        checked_id = _check_option_id(option_id)
        option = self._options.get(checked_id)

        if option is None:
            msg = f"Option ID {checked_id} is not valid for {self.label}"
            raise ValueError(msg)

        return await self.apply_update(option.value, publish=publish)

    def set_choices(
        self,
        choices: Sequence[FieldChoice[Any]],
        *,
        publish: bool = True,
    ) -> None:
        """Atomically replace selectable choices for a `ChoiceFieldSpec` field.

        Preserves the current value if it matches one of the new choices (or if
        `allow_custom=True`); otherwise resets the current value to `None`.

        Args:
            choices: Ordered sequence of `FieldChoice` items.
            publish: When `True` (default), publish a single `UIElementUpdate`
                when options change.

        Raises:
            TypeError: If `spec` is not a `ChoiceFieldSpec` or an item has an
                invalid type.
            ValueError: If duplicate choice values are provided.
        """
        if not isinstance(self.spec, ChoiceFieldSpec):
            msg = f"{self.label} is not a ChoiceFieldSpec"
            raise TypeError(msg)

        staged: list[_SelectOption] = []
        for item in choices:
            if not isinstance(item, FieldChoice):
                msg = "All choices must be FieldChoice instances"
                raise TypeError(msg)

            validated_val = validate_field_value(self.spec, item.value)

            if any(_values_equal(opt.value, validated_val) for opt in staged):
                msg = f"Duplicate choice value: {validated_val!r}"
                raise ValueError(msg)

            staged.append(_SelectOption(item.label, validated_val))

        current = list(self._options.values())

        if len(current) == len(staged) and all(
            a.label == b.label and _values_equal(a.value, b.value)
            for a, b in zip(current, staged, strict=True)
        ):
            return

        self._options.clear()
        for item in staged:
            self._options[next(self._opt_counter)] = item

        if (
            self._value is not None
            and not self.spec.allow_custom
            and not any(
                _values_equal(opt.value, self._value) for opt in self._options.values()
            )
        ):
            self._value = None

        if publish:
            self.publish_update_event()

    async def refresh_choices(self, *, publish: bool = True) -> None:
        """Resolve choices from `ChoiceFieldSpec` and update options atomically.

        Raises:
            TypeError: If `spec` is not a `ChoiceFieldSpec`.
        """
        if not isinstance(self.spec, ChoiceFieldSpec):
            msg = f"{self.label} is not a ChoiceFieldSpec"
            raise TypeError(msg)

        resolved = await resolve_field_choices(self.spec)
        self.set_choices(resolved, publish=publish)

    @override
    def _populate_value_message(self, message: ui_pb2.UIValueField) -> None:
        allow_custom = isinstance(self.spec, ChoiceFieldSpec) and self.spec.allow_custom
        selected_id = self.selected_option_id
        custom_value: str | None = None

        if allow_custom and self._value is not None and selected_id is None:
            custom_value = str(self._value)

        option_values: dict[int, str] = (
            {opt_id: str(opt.value) for opt_id, opt in self._options.items()}
            if allow_custom
            else {}
        )

        message.select.CopyFrom(
            ui_pb2.SelectFieldData(
                mapping={opt_id: opt.label for opt_id, opt in self._options.items()},
                selected=selected_id,
                allow_custom=allow_custom,
                custom_value=custom_value,
                option_values=option_values,
            )
        )

    @override
    def decode_protobuf_value(
        self,
        which: str,
        message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    ) -> FieldValue:
        if which == "option_id":
            checked_id = _check_option_id(message.option_id)
            option = self._options.get(checked_id)

            if option is None:
                msg = f"Option ID {checked_id} is not valid for {self.label}"
                raise ValueError(msg)

            return option.value

        if which == "custom_value":
            if not (isinstance(self.spec, ChoiceFieldSpec) and self.spec.allow_custom):
                msg = f"{self.label} does not allow custom values"
                raise ValueError(msg)

            return _coerce_custom_choice_value(self.spec, message.custom_value)

        msg = f"{self.label} expects a selection update"
        raise TypeError(msg)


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
            msg = f"{spec.display_name} must be an integer"
            raise ValueError(msg) from exc

    if value_type is float:
        try:
            val = float(raw.strip())
        except ValueError as exc:
            msg = f"{spec.display_name} must be a finite number"
            raise ValueError(msg) from exc
        if not math.isfinite(val):
            msg = f"{spec.display_name} must be a finite number"
            raise ValueError(msg)
        return val

    msg = f"Unsupported custom value type for {spec.display_name}"
    raise TypeError(msg)


async def apply_value_update_message(
    field: UIValueField[Any],
    message: ui_pb2.UIValueUpdateRequest,
) -> FieldValue | None:
    """Decode a `UIValueUpdateRequest` and dispatch it to `field.apply_update`."""
    which = message.WhichOneof("update")
    if which is None:
        msg = "Value update payload is empty"
        raise ValueError(msg)
    return await field._apply_protobuf_update(which, message)
