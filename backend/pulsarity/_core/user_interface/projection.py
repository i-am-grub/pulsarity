"""Projection boundary from `@field_schema` and actions to `UIElements`.

Explicitly separates two UI usage modes:

- `LiveSchemaBinding`: Registers a `UIElementTree`, schema-backed
  `UIValueField`s, and `UIButtonField`s in global `UIElement` stores for live,
  bidirectional single-field controls (such as active timer/node settings) with
  clean teardown.
- `SchemaFormProjection`: Constructs transient, unregistered `UIValueField`s
  for atomic multi-field forms (such as timer creation or race format editing)
  without registering into or polluting global `UIElement` stores.
"""

from dataclasses import MISSING, dataclass
from dataclasses import fields as dc_fields
from functools import partial
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol, final

from pulsarity._core._protobuf import ui_pb2
from pulsarity._core.fields import (
    BoolFieldSpec,
    ChoiceFieldSpec,
    DateFieldSpec,
    DatetimeFieldSpec,
    EnumFieldSpec,
    FieldSchema,
    FloatFieldSpec,
    IntFieldSpec,
    StrFieldSpec,
    TimeFieldSpec,
    build_schema_instance,
    get_field_specs,
    resolve_field_choices,
    validate_schema_values,
)
from pulsarity._core.user_interface.elements import (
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
    _values_equal,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pulsarity._core.database.permission import SystemDefaultPerms
    from pulsarity._core.fields import FieldSpec, FieldValue
    from pulsarity._core.user_interface.elements import SyncOrAsyncCallback

type FieldChangeCallback = SyncOrAsyncCallback[[str, Any]]


class ActionDescriptor(Protocol):
    """Structural protocol for UI action metadata (such as `ActionSpec`)."""

    @property
    def uid(self) -> str:
        """Unique action identifier within its scope."""
        ...

    @property
    def display_name(self) -> str:
        """Human-readable button label."""
        ...

    @property
    def description(self) -> str | None:
        """Optional help text describing the action."""
        ...


@dataclass(frozen=True, slots=True)
class BoundAction:
    """Pairs an `ActionDescriptor` with its bound sync or async callback."""

    spec: ActionDescriptor
    callback: SyncOrAsyncCallback[[]]
    disabled: bool = False


def project_action(
    action: BoundAction,
    *,
    permission: SystemDefaultPerms | str | None = None,
    auto_register: bool = False,
) -> UIButtonField:
    """Project a `BoundAction` into a `UIButtonField`."""
    return UIButtonField(
        text=action.spec.display_name,
        callback=action.callback,
        description=action.spec.description,
        disabled=action.disabled,
        permission=permission,
        auto_register=auto_register,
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


async def project_field_spec(  # noqa: PLR0913
    spec: FieldSpec,
    *,
    default: FieldValue | None = None,
    disabled: bool = False,
    on_change: SyncOrAsyncCallback[[Any]] | None = None,
    permission: SystemDefaultPerms | str | None = None,
    auto_register: bool = False,
) -> UIValueField:
    """Project a bound `FieldSpec` into a schema-backed `UIValueField`.

    Resolves static or dynamic (sync/async) choices for `ChoiceFieldSpec`.

    Args:
        spec: Bound `FieldSpec` from a `@field_schema` definition.
        default: Optional initial value for the control.
        disabled: Whether edits to the control start disabled.
        on_change: Optional sync or async callback invoked during writeback.
        permission: Optional permission required to view the element.
        auto_register: Whether to register the created field in `UIValueField._store`.

    Returns:
        A `UIValueField` backed directly by `spec`.

    Raises:
        TypeError: If an `EnumFieldSpec` or `ChoiceFieldSpec` is unbound, or if
            `default` has an incompatible type.
        ValueError: If `default` violates `spec` constraints.
    """
    if isinstance(spec, ChoiceFieldSpec):
        if spec.value_type is None:
            msg = f"{spec.display_name} choice field is not bound to a schema"
            raise TypeError(msg)

        resolved_choices = await resolve_field_choices(spec)
        return UISelectField(
            spec=spec,
            default=default,
            choices=resolved_choices,
            disabled=disabled,
            on_change=on_change,
            permission=permission,
            auto_register=auto_register,
        )

    field_cls = _SPEC_FIELD_CLASSES[type(spec)]
    return field_cls(
        spec=spec,
        default=default,
        disabled=disabled,
        on_change=on_change,
        permission=permission,
        auto_register=auto_register,
    )


async def _refresh_choice_fields(
    specs: Mapping[str, FieldSpec],
    fields: Mapping[str, UIValueField],
    field_name: str | None,
    *,
    publish: bool,
) -> None:
    if field_name is not None:
        if field_name not in specs:
            msg = f"Unknown field '{field_name}'"
            raise KeyError(msg)

        spec = specs[field_name]

        if not isinstance(spec, ChoiceFieldSpec):
            msg = f"Field '{field_name}' is not a ChoiceFieldSpec"
            raise TypeError(msg)

        target_names: tuple[str, ...] = (field_name,)

    else:
        target_names = tuple(
            name
            for name, spec in specs.items()
            if isinstance(spec, ChoiceFieldSpec) and callable(spec.choices)
        )

    for name in target_names:
        ui_field = fields[name]
        if isinstance(ui_field, UISelectField):
            await ui_field.refresh_choices(publish=publish)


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
    async def create(  # noqa: PLR0913
        cls,
        instance: T,
        *,
        label: str | None = None,
        on_field_change: FieldChangeCallback | None = None,
        actions: Sequence[BoundAction] = (),
        disabled: bool = False,
        permission: SystemDefaultPerms | str | None = None,
        auto_register: bool = True,
    ) -> LiveSchemaBinding[T]:
        """Project a live `@field_schema` instance and actions into UI elements.

        Constructs all elements unregistered first so that any validation or
        async `ChoiceProvider` failure leaves global UI stores untouched.

        Args:
            instance: Current `@field_schema` instance owned by a subsystem.
            label: Optional section/fieldset label for the owning `UIElementTree`.
            on_field_change: Optional sync or async `(field_name, value)` callback
                invoked when a field's `apply_update()` runs.
            actions: Optional sequence of `BoundAction`s rendered as buttons.
            disabled: Whether all projected controls start disabled.
            permission: Optional permission applied to the tree and all children.
            auto_register: When `True` (default), registers the tree, fields,
                and buttons immediately after construction succeeds.

        Returns:
            A bound `LiveSchemaBinding` ready for live synchronization.

        Raises:
            TypeError: If `instance` is not a `@field_schema` instance.
            ValueError: If duplicate action UIDs are supplied.
        """
        if isinstance(instance, type):
            msg = "LiveSchemaBinding requires a @field_schema instance, not a class"
            raise TypeError(msg)

        specs = get_field_specs(instance)
        schema_type = type(instance)

        action_map: dict[str, UIButtonField] = {}
        for bound_action in actions:
            uid = bound_action.spec.uid

            if uid in action_map:
                msg = f"Duplicate action uid '{uid}'"
                raise ValueError(msg)

            action_map[uid] = project_action(
                BoundAction(
                    spec=bound_action.spec,
                    callback=bound_action.callback,
                    disabled=bound_action.disabled or disabled,
                ),
                permission=permission,
                auto_register=False,
            )

        field_map: dict[str, UIValueField] = {}
        for field_name, spec in specs.items():
            field_cb = (
                partial(on_field_change, field_name)
                if on_field_change is not None
                else None
            )

            field_map[field_name] = await project_field_spec(
                spec,
                default=getattr(instance, field_name),
                disabled=disabled,
                on_change=field_cb,
                permission=permission,
                auto_register=False,
            )

        tree = UIElementTree(label=label, permission=permission, auto_register=False)
        tree._add_elements_quiet(field_map.values())
        tree._add_elements_quiet(action_map.values())

        binding = cls(
            schema_type=schema_type,
            specs=specs,
            tree=tree,
            fields=field_map,
            actions=action_map,
        )

        if auto_register:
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

            if not _values_equal(new_val, ui_field.value):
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
        await _refresh_choice_fields(
            self._specs, self._fields, field_name, publish=publish
        )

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
    and constraints to `UIFormSchema` without ever registering into global
    `UIElement` stores or publishing `UIElementUpdate` events.
    """

    __slots__ = ("_fields", "_schema_type", "_specs")

    def __init__(
        self,
        *,
        schema_type: type[T],
        specs: Mapping[str, FieldSpec],
        fields: Mapping[str, UIValueField],
    ) -> None:
        self._schema_type = schema_type
        self._specs = specs
        self._fields = MappingProxyType(dict(fields))

    @classmethod
    async def create(
        cls,
        schema: type[T] | T,
        *,
        initial_values: Mapping[str, object] | None = None,
        disabled: bool = False,
    ) -> SchemaFormProjection[T]:
        """Create an unregistered form projection from a `@field_schema` type or value.

        Args:
            schema: A `@field_schema` class (uses field defaults) or instance
                (uses instance values).
            initial_values: Optional mapping overriding initial values for one
                or more fields.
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

        field_map: dict[str, UIValueField] = {}
        for field_name, spec in specs.items():
            field_map[field_name] = await project_field_spec(
                spec,
                default=defaults.get(field_name),
                disabled=disabled,
                auto_register=False,
            )

        return cls(schema_type=schema_cls, specs=specs, fields=field_map)

    @property
    def schema_type(self) -> type[T]:
        """The `@field_schema` class projected by this form."""
        return self._schema_type

    @property
    def fields(self) -> Mapping[str, UIValueField]:
        """Read-only mapping of field names to unregistered `UIValueField`s."""
        return self._fields

    def to_message(self) -> ui_pb2.UIFormSchema:
        """Serialize the form fields and constraints into a `UIFormSchema` protobuf."""
        return ui_pb2.UIFormSchema(
            fields=(
                ui_pb2.UIFormField(name=name, field=ui_field.element_to_message())
                for name, ui_field in self._fields.items()
            )
        )

    async def refresh_choices(self, field_name: str | None = None) -> None:
        """Refresh options from dynamic `ChoiceProvider`s without publishing events."""
        await _refresh_choice_fields(
            self._specs, self._fields, field_name, publish=False
        )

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

            ui_field = self._fields.get(name)

            if ui_field is None:
                msg = f"Unknown field '{name}'"
                raise ValueError(msg)

            which = entry.value.WhichOneof("value")

            if which is None:
                msg = f"Field '{name}' value is empty"
                raise ValueError(msg)

            decoded[name] = ui_field.decode_protobuf_value(which, entry.value)

        return decoded

    async def validate_submission(self, values: Mapping[str, object]) -> T:
        """Validate an atomic form submission and return a frozen schema instance.

        Args:
            values: Mapping of submitted field names to candidate values.

        Returns:
            A validated, frozen instance of `self.schema_type`.

        Raises:
            ValueError: If unknown fields or constraint violations occur.
            TypeError: If required fields are missing or types are incompatible.
        """
        validated = await validate_schema_values(self._schema_type, values)
        return build_schema_instance(self._schema_type, validated)

    async def validate_protobuf_submission(
        self, submission: ui_pb2.UIFormSubmission
    ) -> T:
        """Decode and atomically validate a `UIFormSubmission` protobuf."""
        decoded = self.decode_submission(submission)
        return await self.validate_submission(decoded)
