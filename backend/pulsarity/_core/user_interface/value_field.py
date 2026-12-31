"""Schema-backed UI value field controls and reactive state management.

`UIValueField` is the shared abstract base class, paired with five
wire-aligned subclasses matching the `oneof value` payloads in `protobuf/ui.proto`:

- `UIBoolField`: `BoolFieldSpec` (`boolean`)
- `UINumberField`: `IntFieldSpec | FloatFieldSpec` (`number`)
- `UITextField`: `StrFieldSpec` (`text`)
- `UITemporalField`: `DateFieldSpec | TimeFieldSpec | DatetimeFieldSpec` (`datetime`)
- `UISelectField`: `EnumFieldSpec | ChoiceFieldSpec` (`select`)
"""

from abc import ABC
from dataclasses import InitVar, dataclass, field
from itertools import count
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, Final, final, override

from pulsarity._core import ctx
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
    LocalizedTextValue,
    StrFieldSpec,
    TimeFieldSpec,
    resolve_field_choices,
    validate_bool_value,
    validate_field_value,
)
from pulsarity._core.user_interface._codec import (
    SelectOption,
    WireFieldMetadata,
    check_option_id,
    encode_value_field,
    find_selected_option_id,
    resolve_select_options,
    spec_to_field_type,
    validate_choice_options,
    values_equal,
)
from pulsarity._core.user_interface._codec import (
    decode_protobuf_value as codec_decode_protobuf_value,
)
from pulsarity._core.user_interface.elements import (
    _UNSET_PERM,
    UIElement,
    _invoke_callback,
    _UnsetPermType,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence
    from collections.abc import Set as AbstractSet

    from pulsarity._core.database.permission import SystemPerms
    from pulsarity._core.fields import FieldSpec, FieldValue
    from pulsarity._core.user_interface.elements import SyncOrAsyncCallback


@dataclass(eq=False, slots=True, kw_only=True)
class UIValueField[TSpec: FieldSpec = FieldSpec](UIElement[ui_pb2.UIValueField], ABC):
    """Abstract base for schema-backed UI value controls.

    All value and constraint validation delegates to `pulsarity._core.fields`
    via `spec`, while protobuf wire encoding and decoding delegate to
    `pulsarity._core.user_interface._codec`. Registration and lookup are
    managed by `ctx.ui_registry`.
    """

    element_type_id: ClassVar[UIElementType] = UIElementType.ELEMENT_TYPE_VALUE
    """Wire `UIElementType` discriminator for value field controls."""

    _spec_types: ClassVar[tuple[type[Any], ...]]
    """Allowed `FieldSpec` classes accepted by each concrete leaf subclass."""

    spec: Final[TSpec]
    """Bound `FieldSpec` governing validation and wire metadata."""

    disabled: bool = False
    """Whether client edits to this field are currently disabled."""

    default: InitVar[FieldValue | None] = None
    """Optional initial value validated during construction."""

    on_change: SyncOrAsyncCallback[[Any]] | None = None
    """Optional callback awaited by `apply_update()` before committing."""

    write_permission: SystemPerms | str | _UnsetPermType | None = _UNSET_PERM
    """Optional permission scope required to modify this field."""

    _value: FieldValue | None = field(init=False, default=None)
    """Current validated domain value stored on the server."""

    _value_generation: int = field(init=False, default=0)
    """Monotonically incremented on value mutations to detect re-entrant updates."""

    def _validate_spec(self) -> None:
        """Ensure `self.spec` is an instance of one of `_spec_types`."""
        if not isinstance(self.spec, self._spec_types):
            expected = ", ".join(cls.__name__ for cls in self._spec_types)
            msg = f"{type(self).__name__} requires {expected}"
            raise TypeError(msg)

    def __post_init__(
        self,
        auto_register: bool,
        default: FieldValue | None,
    ) -> None:
        self._validate_spec()

        validate_bool_value(self.disabled, name="disabled")

        if default is not None:
            self._value = self._validate_value(default)

        super().__post_init__(auto_register)

    @property
    def field_type(self) -> FieldType:
        """Wire `FieldType` derived from `spec`."""
        return spec_to_field_type(self.spec)

    @property
    def label(self) -> LocalizedTextValue:
        """Human-readable control label from `spec.display_name`."""
        return self.spec.display_name

    @property
    def description(self) -> LocalizedTextValue | None:
        """Optional help text from `spec.description`."""
        return self.spec.description

    @property
    def effective_write_permission(self) -> SystemPerms | str | None:
        """Permission required to modify this field."""
        if isinstance(self.write_permission, _UnsetPermType):
            return self.permission

        return self.write_permission

    @property
    @override
    def has_per_subscriber_serialization(self) -> bool:
        """Whether disabled state differs from read visibility per subscriber."""
        return self.effective_write_permission != self.permission

    def can_write(self, scopes: AbstractSet[str] | None = None) -> bool:
        """Return whether a caller holding `scopes` may modify this field."""
        if not self.is_authorized(scopes):
            return False

        write_perm = self.effective_write_permission

        if write_perm is None:
            return True

        active_scopes = ctx.user_permissions_ctx.get() if scopes is None else scopes
        return write_perm in active_scopes

    @property
    def value(self) -> FieldValue | None:
        """Current validated value of the field."""
        return self._value

    @value.setter
    def value(self, val: FieldValue | None) -> None:
        self.set_value(val)

    def _validate_value(self, value: object) -> FieldValue | None:
        """Validate and normalize `value` against `self.spec`."""
        return validate_field_value(self.spec, value)

    def _codec_options(self) -> Mapping[int, SelectOption] | None:
        """Return select options for wire encoding/decoding, if applicable."""
        return None

    def set_disabled(self, disabled: bool, *, publish: bool = True) -> None:
        """Update whether user edits to this field are disabled."""
        validated = validate_bool_value(disabled, name="disabled")

        if validated != self.disabled:
            self.disabled = validated

            if publish:
                self.publish_update_event()

    def set_value(self, val: object, *, publish: bool = True) -> FieldValue | None:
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
        self._value_generation += 1

        if not values_equal(validated, self._value):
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

        if values_equal(validated, self._value):
            return validated

        generation = self._value_generation

        if self.on_change is not None:
            await _invoke_callback(self.on_change, validated)

        if self._value_generation == generation:
            self._value = validated
            self._value_generation += 1

            if publish:
                self.publish_update_event()

            return validated

        return self._value

    def decode_protobuf_value(
        self,
        which: str,
        message: ui_pb2.UIValueUpdateRequest | ui_pb2.UIFormValue,
    ) -> FieldValue | None:
        """Decode a protobuf value oneof payload into a Python domain value."""
        return codec_decode_protobuf_value(
            self.spec,
            which,
            message,
            options=self._codec_options(),
        )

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
        return encode_value_field(
            self.spec,
            self._value,
            metadata=WireFieldMetadata(
                element_id=self.uid,
                visible=self.visible,
                disabled=self.disabled or not self.can_write(),
            ),
            options=self._codec_options(),
        )

    @override
    def to_element_update_message(self) -> ui_pb2.UIElementUpdate:
        """Convert the value field to a `UIElementUpdate` protobuf message."""
        value = self.element_to_message()
        return ui_pb2.UIElementUpdate(
            element_type=self.element_type_id, element_id=self.uid, value=value
        )


@final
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
        initial = False if default is None and not self.spec.nullable else default
        super().__post_init__(auto_register, initial)

    @property
    @override
    def value(self) -> bool | None:
        """Current boolean value (`None` when nullable and unset)."""
        if self._value is None:
            return None

        return bool(self._value)

    @value.setter
    @override
    def value(self, val: FieldValue | None) -> None:
        self.set_value(val)


@final
@dataclass(eq=False, slots=True, kw_only=True)
class UINumberField(UIValueField[IntFieldSpec | FloatFieldSpec]):
    """Schema-backed numeric or slider control (`IntFieldSpec` / `FloatFieldSpec`)."""

    _spec_types: ClassVar[tuple[type[Any], ...]] = (IntFieldSpec, FloatFieldSpec)


@final
@dataclass(eq=False, slots=True, kw_only=True)
class UITextField(UIValueField[StrFieldSpec]):
    """Schema-backed string input control covering all `TextFormat` variants."""

    _spec_types: ClassVar[tuple[type[Any], ...]] = (StrFieldSpec,)


@final
@dataclass(eq=False, slots=True, kw_only=True)
class UITemporalField(UIValueField[DateFieldSpec | TimeFieldSpec | DatetimeFieldSpec]):
    """Schema-backed date, time, or datetime input control."""

    _spec_types: ClassVar[tuple[type[Any], ...]] = (
        DateFieldSpec,
        TimeFieldSpec,
        DatetimeFieldSpec,
    )


@final
@dataclass(eq=False, slots=True, kw_only=True)
class UISelectField(UIValueField[EnumFieldSpec | ChoiceFieldSpec[Any]]):
    """Schema-backed selectable control for `EnumFieldSpec` and `ChoiceFieldSpec`."""

    _spec_types: ClassVar[tuple[type[Any], ...]] = (EnumFieldSpec, ChoiceFieldSpec)

    choices: InitVar[Sequence[FieldChoice[Any]] | None] = None
    """Optional pre-resolved choices for dynamic `ChoiceFieldSpec` fields."""

    _opt_counter: Iterator[int] = field(default_factory=count, init=False)
    """Monotonic allocator for wire option IDs across choice refreshes."""

    _options: dict[int, SelectOption] = field(default_factory=dict, init=False)
    """Active wire option IDs mapped to `(label, value)` `SelectOption` records."""

    def __post_init__(
        self,
        auto_register: bool,
        default: FieldValue | None,
        choices: Sequence[FieldChoice[Any]] | None,
    ) -> None:
        self._validate_spec()

        for option in resolve_select_options(self.spec, choices):
            self._options[next(self._opt_counter)] = option

        super().__post_init__(auto_register, default)

    @override
    def _codec_options(self) -> Mapping[int, SelectOption]:
        """Return the active wire option ID mapping for protobuf encoding."""
        return self._options

    @property
    def selected_option_id(self) -> int | None:
        """Wire option ID matching the current value, or `None` if unset/custom."""
        return find_selected_option_id(self._options, self._value)

    def get_options(self) -> Mapping[int, tuple[LocalizedTextValue, Any]]:
        """Return a read-only snapshot of option IDs mapped to `(label, value)`."""
        return MappingProxyType(
            {opt_id: (opt.label, opt.value) for opt_id, opt in self._options.items()}
        )

    @override
    def _validate_value(self, value: object) -> FieldValue | None:
        """Validate `value` against `self.spec` and active static options."""
        validated = super()._validate_value(value)

        if validated is None:
            return None

        if (
            isinstance(self.spec, ChoiceFieldSpec)
            and not self.spec.allow_custom
            and not any(
                values_equal(opt.value, validated) for opt in self._options.values()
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
        checked_id = check_option_id(option_id)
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

        staged = validate_choice_options(self.spec, choices)
        current = list(self._options.values())

        if len(current) == len(staged) and all(
            a.label == b.label and values_equal(a.value, b.value)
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
                values_equal(opt.value, self._value) for opt in self._options.values()
            )
        ):
            self._value = None
            self._value_generation += 1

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
