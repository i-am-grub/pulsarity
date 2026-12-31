"""Projection boundary from `@field_schema` and actions to UI representations.

Explicitly separates two UI usage modes:

- `LiveSchemaBinding`: Registers a `UIElementTree`, schema-backed
  `UIValueField`s, and `UIButtonField`s in `ctx.ui_registry` for live,
  bidirectional single-field controls (such as active timer/node settings) with
  clean teardown.
- `SchemaFormProjection`: Projects `@field_schema` definitions into lightweight,
  immutable `FormFieldState` records and delegates directly to
  `pulsarity._core.user_interface._codec` for atomic multi-field forms (such as
  timer creation or race format editing) without instantiating `UIElement`s,
  allocating `UIRegistry` UIDs, or mutating `ctx.ui_registry`.
"""

from dataclasses import MISSING, dataclass, field, replace
from dataclasses import fields as dc_fields
from functools import partial
from itertools import count
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol, final

from pulsarity._core._protobuf import ui_pb2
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
    TimeFieldSpec,
    build_schema_instance,
    get_field_specs,
    resolve_field_choices,
    validate_bool_value,
    validate_field_value,
    validate_schema_values,
)
from pulsarity._core.user_interface._codec import (
    SelectOption,
    WireFieldMetadata,
    decode_protobuf_value,
    encode_value_field,
    find_selected_option_id,
    resolve_select_options,
    validate_choice_options,
    values_equal,
)
from pulsarity._core.user_interface.elements import (
    _UNSET_PERM,
    UIButtonField,
    UIElementTree,
)
from pulsarity._core.user_interface.value_field import (
    UIBoolField,
    UINumberField,
    UISelectField,
    UITemporalField,
    UITextField,
    UIValueField,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from pulsarity._core.database.permission import SystemPerms
    from pulsarity._core.fields import FieldSpec, FieldValue
    from pulsarity._core.localization import LocalizationKey
    from pulsarity._core.user_interface.elements import SyncOrAsyncCallback

type FieldChangeCallback = SyncOrAsyncCallback[[str, Any]]


class ActionDescriptor(Protocol):
    """Structural protocol for UI action metadata (such as `ActionSpec`)."""

    @property
    def uid(self) -> str:
        """Unique action identifier within its scope."""
        ...

    @property
    def display_name_key(self) -> LocalizationKey:
        """Localization key for the button label."""
        ...

    @property
    def description_key(self) -> LocalizationKey | None:
        """Optional localization key for action help text."""
        ...


@dataclass(frozen=True, slots=True)
class BoundAction:
    """Pairs an `ActionDescriptor` with its bound sync or async callback."""

    spec: ActionDescriptor
    """Action descriptor supplying button UID, label, and help text."""
    callback: SyncOrAsyncCallback[[]]
    """Zero-arg sync or async callback invoked when the action triggers."""
    disabled: bool = False
    """Whether the projected action button starts disabled."""


@dataclass(frozen=True, slots=True, kw_only=True)
class UIProjectionOptions:
    """Shared UI element registration and display options for projections."""

    label: str | None = None
    """Optional section or fieldset label for an owning `UIElementTree`."""
    disabled: bool = False
    """Whether projected UI controls start disabled."""
    permission: SystemPerms | str | None = None
    """Optional permission required to view projected elements."""
    write_permission: Any = _UNSET_PERM
    """Optional permission required to interact with projected controls."""
    auto_register: bool | None = None
    """Auto-register created elements (`False` for fields, `True` for bindings)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class FormFieldState:
    """Immutable, unregistered field state for `SchemaFormProjection`."""

    spec: FieldSpec
    """Bound `FieldSpec` describing this form field."""
    value: FieldValue | None = None
    """Current initial or default domain value for the field."""
    disabled: bool = False
    """Whether this form control starts disabled."""
    options: Mapping[int, SelectOption] = field(
        default_factory=lambda: MappingProxyType({})
    )
    """Allocated wire option IDs mapped to `SelectOption` metadata."""


def project_action(
    action: BoundAction,
    *,
    options: UIProjectionOptions | None = None,
) -> UIButtonField:
    """Project a `BoundAction` into a `UIButtonField`."""
    opts = options if options is not None else UIProjectionOptions()
    return UIButtonField(
        text=action.spec.display_name_key,
        callback=action.callback,
        description=action.spec.description_key,
        disabled=action.disabled or opts.disabled,
        permission=opts.permission,
        write_permission=opts.write_permission,
        auto_register=bool(opts.auto_register),
    )


_SPEC_FIELD_CLASSES: dict[type[FieldSpec], type[UIValueField[Any]]] = {
    BoolFieldSpec: UIBoolField,
    IntFieldSpec: UINumberField,
    FloatFieldSpec: UINumberField,
    StrFieldSpec: UITextField,
    DateFieldSpec: UITemporalField,
    TimeFieldSpec: UITemporalField,
    DatetimeFieldSpec: UITemporalField,
    EnumFieldSpec: UISelectField,
}


def project_field_spec(
    spec: FieldSpec,
    *,
    default: FieldValue | None = None,
    choices: Sequence[FieldChoice[Any]] | None = None,
    on_change: SyncOrAsyncCallback[[Any]] | None = None,
    options: UIProjectionOptions | None = None,
) -> UIValueField:
    """Project a bound `FieldSpec` into a schema-backed `UIValueField`.

    Args:
        spec: Bound `FieldSpec` from a `@field_schema` definition.
        default: Optional initial value for the control.
        choices: Optional pre-resolved `FieldChoice` sequence for
            `ChoiceFieldSpec` (required for dynamic `ChoiceProvider`s).
        on_change: Optional sync or async callback invoked during writeback.
        options: Optional UI display and registration options (`auto_register`
            defaults to `False`).

    Returns:
        A `UIValueField` backed directly by `spec`.

    Raises:
        TypeError: If an `EnumFieldSpec` or `ChoiceFieldSpec` is unbound, if
            `choices` is provided for a non-`ChoiceFieldSpec`, or if `default`
            has an incompatible type.
        ValueError: If `default` violates `spec` constraints.
    """
    opts = options if options is not None else UIProjectionOptions()
    auto_register = bool(opts.auto_register)

    if isinstance(spec, ChoiceFieldSpec):
        if spec.value_type is None:
            msg = f"{spec.display_name} choice field is not bound to a schema"
            raise TypeError(msg)

        return UISelectField(
            spec=spec,
            default=default,
            choices=choices,
            disabled=opts.disabled,
            on_change=on_change,
            permission=opts.permission,
            write_permission=opts.write_permission,
            auto_register=auto_register,
        )

    if choices is not None:
        msg = "choices may only be provided for ChoiceFieldSpec"
        raise TypeError(msg)

    field_cls = _SPEC_FIELD_CLASSES[type(spec)]
    return field_cls(
        spec=spec,
        default=default,
        disabled=opts.disabled,
        on_change=on_change,
        permission=opts.permission,
        write_permission=opts.write_permission,
        auto_register=auto_register,
    )


def _resolve_target_choice_fields(
    specs: Mapping[str, FieldSpec], field_name: str | None
) -> tuple[str, ...]:
    """Return the choice field names targeted by a `refresh_choices` call.

    Args:
        specs: Schema mapping of field names to bound `FieldSpec`s.
        field_name: Explicit choice field name, or `None` to select all dynamic
            `ChoiceProvider` fields.

    Returns:
        Tuple of targeted field names.

    Raises:
        KeyError: If `field_name` is not defined in `specs`.
        TypeError: If `field_name` does not refer to a `ChoiceFieldSpec`.
    """
    if field_name is not None:
        if field_name not in specs:
            msg = f"Unknown field '{field_name}'"
            raise KeyError(msg)

        spec = specs[field_name]

        if not isinstance(spec, ChoiceFieldSpec):
            msg = f"Field '{field_name}' is not a ChoiceFieldSpec"
            raise TypeError(msg)

        return (field_name,)

    return tuple(
        name
        for name, spec in specs.items()
        if isinstance(spec, ChoiceFieldSpec) and callable(spec.choices)
    )


def _build_form_field_state(
    spec: FieldSpec,
    *,
    default: FieldValue | None,
    choices: Sequence[FieldChoice[Any]] | None,
    disabled: bool,
) -> FormFieldState:
    """Build and validate a lightweight `FormFieldState` for a `FieldSpec`.

    Args:
        spec: Bound `FieldSpec` for the form field.
        default: Initial domain value (or `None` if unset).
        choices: Optional pre-resolved choices for `ChoiceFieldSpec`.
        disabled: Whether the control starts disabled.

    Returns:
        An immutable `FormFieldState` ready for form serialization.

    Raises:
        TypeError: If `choices` is given for a non-choice spec or `default`
            has an incompatible type.
        ValueError: If `default` violates constraints or is not an allowed choice.
    """
    if isinstance(spec, EnumFieldSpec | ChoiceFieldSpec):
        resolved_opts = resolve_select_options(spec, choices)
        options: Mapping[int, SelectOption] = MappingProxyType(
            dict(enumerate(resolved_opts))
        )
    else:
        if choices is not None:
            msg = "choices may only be provided for ChoiceFieldSpec"
            raise TypeError(msg)

        options = MappingProxyType({})

    value: FieldValue | None = (
        False
        if isinstance(spec, BoolFieldSpec) and default is None and not spec.nullable
        else default
    )

    if value is not None:
        validated = validate_field_value(spec, value)

        if (
            isinstance(spec, ChoiceFieldSpec)
            and not spec.allow_custom
            and find_selected_option_id(options, validated) is None
        ):
            msg = f"{validated!r} is not a valid choice for {spec.display_name}"
            raise ValueError(msg)

        value = validated

    return FormFieldState(
        spec=spec,
        value=value,
        disabled=disabled,
        options=options,
    )


@final
class LiveSchemaBinding[T: FieldSchema]:
    """Registered live UI binding for a `@field_schema` instance and actions.

    Owns a `UIElementTree` (usable as a depth-0 `<section>` or nested as a
    depth-1 `<fieldset>` inside a parent section tree), its projected
    `UIValueField`s, and its `UIButtonField`s. Supports bidirectional sync,
    dynamic choice refresh, and leak-free teardown via `unregister()`.
    """

    __slots__ = ("_actions", "_fields", "_schema_type", "_specs", "_tree")

    def __init__(
        self,
        *,
        schema_type: type[T],
        specs: Mapping[str, FieldSpec],
        tree: UIElementTree,
        fields: Mapping[str, UIValueField],
        actions: Mapping[str, UIButtonField],
    ) -> None:
        self._schema_type = schema_type
        self._specs = specs
        self._tree = tree
        self._fields = MappingProxyType(dict(fields))
        self._actions = MappingProxyType(dict(actions))

    @classmethod
    def create(
        cls,
        instance: T,
        *,
        on_field_change: FieldChangeCallback | None = None,
        actions: Sequence[BoundAction] = (),
        resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
        options: UIProjectionOptions | None = None,
    ) -> LiveSchemaBinding[T]:
        """Project a live `@field_schema` instance and actions into UI elements.

        Constructs all elements unregistered first so that any validation
        failure leaves global UI stores untouched.

        Args:
            instance: Current `@field_schema` instance owned by a subsystem.
            on_field_change: Optional sync or async `(field_name, value)` callback
                invoked when a field's `apply_update()` runs.
            actions: Optional sequence of `BoundAction`s rendered as buttons.
            resolved_choices: Optional pre-resolved choices for dynamic
                `ChoiceProvider` fields (from `resolve_schema_choices()`).
            options: Optional UI display and registration options
                (`auto_register` defaults to `True`).

        Returns:
            A bound `LiveSchemaBinding` ready for live synchronization.

        Raises:
            TypeError: If `instance` is not a `@field_schema` instance.
            ValueError: If duplicate action UIDs are supplied.
        """
        if isinstance(instance, type):
            msg = "LiveSchemaBinding requires a @field_schema instance, not a class"
            raise TypeError(msg)

        opts = options if options is not None else UIProjectionOptions()
        child_opts = replace(opts, auto_register=False)
        specs = get_field_specs(instance)
        schema_type = type(instance)

        action_map: dict[str, UIButtonField] = {}

        for bound_action in actions:
            uid = bound_action.spec.uid

            if uid in action_map:
                msg = f"Duplicate action uid '{uid}'"
                raise ValueError(msg)

            action_map[uid] = project_action(bound_action, options=child_opts)

        field_map: dict[str, UIValueField] = {}

        for field_name, spec in specs.items():
            field_cb = (
                partial(on_field_change, field_name)
                if on_field_change is not None
                else None
            )
            choices = (
                resolved_choices.get(field_name)
                if resolved_choices is not None
                else None
            )

            field_map[field_name] = project_field_spec(
                spec,
                default=getattr(instance, field_name),
                choices=choices,
                on_change=field_cb,
                options=child_opts,
            )

        tree = UIElementTree(
            label=opts.label, permission=opts.permission, auto_register=False
        )
        tree._add_elements_quiet(field_map.values())
        tree._add_elements_quiet(action_map.values())

        binding = cls(
            schema_type=schema_type,
            specs=specs,
            tree=tree,
            fields=field_map,
            actions=action_map,
        )

        should_register = True if opts.auto_register is None else opts.auto_register

        if should_register:
            binding.register()

        return binding

    @property
    def schema_type(self) -> type[T]:
        """The `@field_schema` class bound by this projection."""
        return self._schema_type

    @property
    def tree(self) -> UIElementTree:
        """The `UIElementTree` grouping this binding's fields and actions."""
        return self._tree

    @property
    def fields(self) -> Mapping[str, UIValueField]:
        """Read-only mapping of schema field names to live `UIValueField`s."""
        return self._fields

    @property
    def actions(self) -> Mapping[str, UIButtonField]:
        """Read-only mapping of action UIDs to live `UIButtonField`s."""
        return self._actions

    @property
    def registered(self) -> bool:
        """Whether this binding's tree is currently registered."""
        return self._tree.registered

    def register(self) -> None:
        """Register all owned fields, action buttons, and the owning tree."""
        if self._tree.registered:
            msg = "LiveSchemaBinding is already registered"
            raise RuntimeError(msg)

        for ui_field in self._fields.values():
            if not ui_field.registered:
                ui_field.register()

        for button in self._actions.values():
            if not button.registered:
                button.register()

        self._tree.register()

    def unregister(self) -> None:
        """Unregister the tree and all exclusively owned fields and action buttons."""
        if self._tree.registered:
            self._tree.unregister(recursive=True, force=True)

        for ui_field in self._fields.values():
            if ui_field.registered:
                ui_field.unregister()

        for button in self._actions.values():
            if button.registered:
                button.unregister()

    def sync_from_schema(self, instance: T, *, publish: bool = True) -> frozenset[str]:
        """Push updated values from the owning subsystem into the live UI fields.

        Args:
            instance: Updated `@field_schema` instance from the owning subsystem.
            publish: When `True` (default), publish `UIElementUpdate` only for
                fields whose values actually changed.

        Returns:
            The set of field names whose UI values changed.

        Raises:
            TypeError: If `instance` is not an instance of `self.schema_type`.
        """
        if not isinstance(instance, self._schema_type):
            msg = f"Expected instance of {self._schema_type.__name__}"
            raise TypeError(msg)

        changed: set[str] = set()
        for field_name, ui_field in self._fields.items():
            new_val = getattr(instance, field_name)

            if not values_equal(new_val, ui_field.value):
                ui_field.set_value(new_val, publish=publish)
                changed.add(field_name)

        return frozenset(changed)

    async def refresh_choices(
        self, field_name: str | None = None, *, publish: bool = True
    ) -> None:
        """Refresh options from dynamic `ChoiceProvider`s (or a specific choice field).

        Args:
            field_name: Specific choice field name to refresh, or `None` to
                refresh all dynamic `ChoiceProvider` fields in the schema.
            publish: When `True` (default), publish a `UIElementUpdate` for
                each field whose options changed.
        """
        for name in _resolve_target_choice_fields(self._specs, field_name):
            ui_field = self._fields[name]

            if isinstance(ui_field, UISelectField):
                await ui_field.refresh_choices(publish=publish)

    def set_disabled(self, disabled: bool, *, publish: bool = True) -> None:
        """Enable or disable all value fields and action buttons in this binding."""
        for ui_field in self._fields.values():
            ui_field.set_disabled(disabled, publish=publish)

        for button in self._actions.values():
            button.set_disabled(disabled, publish=publish)


@final
class SchemaFormProjection[T: FieldSchema]:
    """Transient, unregistered projection for atomic multi-field forms.

    Designed for modal or creation forms (such as "Add Timer" `TimerConfig` or
    `RaceFormat` `RulesetCustomFields`) that serialize `UIValueField` layouts
    and constraints to `UIFormSchema` via `pulsarity._core.user_interface._codec`
    without instantiating `UIElement`s, allocating `UIRegistry` UIDs, or
    publishing `UIElementUpdate` events.
    """

    __slots__ = (
        "_fields",
        "_opt_counters",
        "_resolved_choices",
        "_schema_type",
        "_specs",
    )

    def __init__(
        self,
        *,
        schema_type: type[T],
        specs: Mapping[str, FieldSpec],
        fields: Mapping[str, FormFieldState],
        resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
    ) -> None:
        self._schema_type = schema_type
        self._specs = specs
        self._fields: dict[str, FormFieldState] = dict(fields)
        self._opt_counters: dict[str, Iterator[int]] = {}
        self._resolved_choices: dict[str, tuple[FieldChoice[Any], ...]] = (
            {name: tuple(choices) for name, choices in resolved_choices.items()}
            if resolved_choices is not None
            else {}
        )

    @classmethod
    def create(
        cls,
        schema: type[T] | T,
        *,
        initial_values: Mapping[str, object] | None = None,
        resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
        disabled: bool = False,
    ) -> SchemaFormProjection[T]:
        """Create an unregistered form projection from a `@field_schema` type or value.

        Args:
            schema: A `@field_schema` class (uses field defaults) or instance
                (uses instance values).
            initial_values: Optional mapping overriding initial values for one
                or more fields.
            resolved_choices: Optional pre-resolved choices for dynamic
                `ChoiceProvider` fields (from `resolve_schema_choices()`).
            disabled: Whether projected form controls start disabled.

        Returns:
            An unregistered `SchemaFormProjection` suitable for serializing to
            `UIFormSchema` and validating atomic form submissions.

        Raises:
            TypeError: If `schema` is not a `@field_schema` class/instance or an
                initial value has the wrong type.
            ValueError: If `initial_values` contains unknown field names or
                violates field constraints.
        """
        validate_bool_value(disabled, name="disabled")
        specs = get_field_specs(schema)
        defaults: dict[str, Any] = {}

        if isinstance(schema, FieldSchema):
            schema_cls = type(schema)

            for name in specs:
                defaults[name] = getattr(schema, name)

        else:
            schema_cls = schema

            for dc_field in dc_fields(schema_cls):
                if dc_field.default is not MISSING:
                    defaults[dc_field.name] = dc_field.default

        if initial_values is not None:
            for key, value in initial_values.items():
                if key not in specs:
                    msg = f"Unknown field '{key}'"
                    raise ValueError(msg)

                defaults[key] = value

        field_map: dict[str, FormFieldState] = {}

        for field_name, spec in specs.items():
            choices = (
                resolved_choices.get(field_name)
                if resolved_choices is not None
                else None
            )
            field_map[field_name] = _build_form_field_state(
                spec,
                default=defaults.get(field_name),
                choices=choices,
                disabled=disabled,
            )

        return cls(
            schema_type=schema_cls,
            specs=specs,
            fields=field_map,
            resolved_choices=resolved_choices,
        )

    @property
    def schema_type(self) -> type[T]:
        """The `@field_schema` class projected by this form."""
        return self._schema_type

    @property
    def fields(self) -> Mapping[str, FormFieldState]:
        """Read-only mapping of field names to immutable `FormFieldState`s."""
        return MappingProxyType(self._fields)

    def to_message(self) -> ui_pb2.UIFormSchema:
        """Serialize the form fields and constraints into a `UIFormSchema` protobuf."""
        return ui_pb2.UIFormSchema(
            fields=(
                ui_pb2.UIFormField(
                    name=name,
                    field=encode_value_field(
                        state.spec,
                        state.value,
                        metadata=WireFieldMetadata(disabled=state.disabled),
                        options=state.options,
                    ),
                )
                for name, state in self._fields.items()
            )
        )

    async def refresh_choices(self, field_name: str | None = None) -> None:
        """Refresh options from dynamic `ChoiceProvider`s without publishing events."""
        for name in _resolve_target_choice_fields(self._specs, field_name):
            spec = self._specs[name]

            if not isinstance(spec, ChoiceFieldSpec):
                continue

            resolved = await resolve_field_choices(spec)
            staged = validate_choice_options(spec, resolved)
            state = self._fields[name]
            current = list(state.options.values())

            if len(current) == len(staged) and all(
                a.label == b.label and values_equal(a.value, b.value)
                for a, b in zip(current, staged, strict=True)
            ):
                continue

            counter = self._opt_counters.setdefault(name, count(len(state.options)))
            new_options = MappingProxyType({next(counter): opt for opt in staged})
            new_value = state.value

            if (
                new_value is not None
                and not spec.allow_custom
                and find_selected_option_id(new_options, new_value) is None
            ):
                new_value = None

            self._fields[name] = replace(
                state,
                value=new_value,
                options=new_options,
            )
            self._resolved_choices[name] = tuple(resolved)

    def decode_submission(
        self, submission: ui_pb2.UIFormSubmission
    ) -> dict[str, object]:
        """Decode a `UIFormSubmission` protobuf into a field-name value mapping.

        Args:
            submission: Serialized form submission entries from the client.

        Returns:
            A mapping of field names to decoded Python domain values ready for
            `validate_submission()`.

        Raises:
            ValueError: If duplicate fields, unknown fields, empty values, or
                invalid option IDs / temporal payloads are present.
            TypeError: If a submitted value variant does not match the field.
        """
        decoded: dict[str, object] = {}

        for entry in submission.entries:
            name = entry.name

            if name in decoded:
                msg = f"Duplicate field '{name}'"
                raise ValueError(msg)

            state = self._fields.get(name)

            if state is None:
                msg = f"Unknown field '{name}'"
                raise ValueError(msg)

            which = entry.value.WhichOneof("value")

            if which is None:
                msg = f"Field '{name}' value is empty"
                raise ValueError(msg)

            decoded[name] = decode_protobuf_value(
                state.spec,
                which,
                entry.value,
                options=state.options,
            )

        return decoded

    def validate_submission(
        self,
        values: Mapping[str, object],
        *,
        resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
    ) -> T:
        """Validate an atomic form submission and return a frozen schema instance.

        Args:
            values: Mapping of submitted field names to candidate values.
            resolved_choices: Optional pre-resolved choices overriding those
                cached on this projection.

        Returns:
            A validated, frozen instance of `self.schema_type`.

        Raises:
            ValueError: If unknown fields or constraint violations occur.
            TypeError: If required fields are missing or types are incompatible.
            RuntimeError: If a dynamic `ChoiceProvider` field with
                `allow_custom=False` was not pre-resolved.
        """
        choices = (
            resolved_choices if resolved_choices is not None else self._resolved_choices
        )
        validated = validate_schema_values(
            self._schema_type, values, resolved_choices=choices
        )
        return build_schema_instance(self._schema_type, validated)

    def validate_protobuf_submission(
        self,
        submission: ui_pb2.UIFormSubmission,
        *,
        resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
    ) -> T:
        """Decode and atomically validate a `UIFormSubmission` protobuf."""
        decoded = self.decode_submission(submission)
        return self.validate_submission(decoded, resolved_choices=resolved_choices)
