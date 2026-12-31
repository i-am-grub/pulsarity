"""Public-facing user interface building blocks for Pulsarity plugins.

Provides ergonomic, structurally safe wrappers (`Page`, `AdminPage`, `Section`,
`Group`, `Markdown`, `Button`, standalone `ValueField` factories,
`SettingsBinding`, and `SchemaBinding`) over `pulsarity._core.user_interface`.
"""

from __future__ import annotations

import datetime as dt
import inspect
from enum import Enum, StrEnum, unique
from functools import partial
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol, cast, final, overload

from pulsarity._core import ctx
from pulsarity._core.database.field_stores import (
    FieldVisibility,
    SystemSettingsSchema,
    SystemSettingsStore,
)
from pulsarity._core.fields import (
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
    LocalizedTextValue,
    StrFieldSpec,
    TextFormat,
    TimeFieldSpec,
    apply_schema_updates,
    get_field_specs,
    has_dynamic_choices,
    is_field_schema,
    resolve_schema_choices,
    validate_field_value,
)
from pulsarity._core.user_interface.elements import (
    _UNSET_PERM,
    UIButtonField,
    UIElement,
    UIElementTree,
    UIMarkdownField,
)
from pulsarity._core.user_interface.pages import UIPage
from pulsarity._core.user_interface.projection import (
    UIProjectionOptions,
    project_field_spec,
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
    from collections.abc import Callable, Mapping, Sequence

    from pulsarity._core.database.permission import SystemPerms
    from pulsarity._core.localization import LocalizationKey
    from pulsarity._core.user_interface.elements import SyncOrAsyncCallback


@unique
class AdminPage(StrEnum):
    """Built-in admin routes that accept plugin-mounted UI sections."""

    ADMIN = "admin"
    OVERVIEW = "admin_overview"
    EVENT_SETUP = "event_setup"
    RACE = "race"
    MARSHAL = "marshal"
    RESULTS = "results"
    TIMERS = "timers"
    PLUGINS = "plugins"
    ADD_PLUGIN = "add_plugin"


class _LifecycleOwner(Protocol):
    """Internal protocol for bindings and dynamic controls needing hydration."""

    def _on_container_mount(self, *, queue_hydration: bool = True) -> None: ...

    def _on_container_unmount(self) -> None: ...

    async def _hydrate(self) -> None: ...


@final
class Page:
    """Plugin-defined route/page mounted in the admin navigation."""

    __slots__ = ("_page",)

    def __init__(
        self,
        name: str,
        *,
        title_key: LocalizationKey | None = None,
        parent: Page | AdminPage = AdminPage.ADMIN,
        permission: SystemPerms | str | None = None,
    ) -> None:
        """Create an unmounted UI page definition.

        Args:
            name: URL-safe route segment identifying this page.
            title_key: Optional localization key for the navigation title.
            parent: Parent `Page` or `AdminPage` route (defaults to
                `AdminPage.ADMIN`).
            permission: Optional permission scope required to view this page.
        """
        if isinstance(parent, Page):
            parent_target: UIPage | str = parent._page
        elif isinstance(parent, AdminPage):
            parent_target = parent.value
        else:
            msg = "parent must be a Page or AdminPage"
            raise TypeError(msg)

        if permission is not None and (
            not isinstance(permission, str) or not permission.strip()
        ):
            msg = "permission must be a non-empty string or None"
            raise ValueError(msg)

        self._page = UIPage(
            name=name,
            parent=parent_target,
            title_key=title_key,
            permission=permission,
            auto_register=False,
        )

    @property
    def name(self) -> str:
        """URL-safe route segment for this page."""
        return self._page.name

    @property
    def title_key(self) -> LocalizationKey | None:
        """Optional localization key for the page display title."""
        return self._page.title_key

    @property
    def parent_name(self) -> str:
        """Route name of the parent page."""
        return self._page.parent_name

    @property
    def permission(self) -> SystemPerms | str | None:
        """Optional permission scope required to view this page."""
        return self._page.permission

    @property
    def mounted(self) -> bool:
        """Whether this page is currently registered in the UI."""
        return self._page.registered

    def mount(self) -> None:
        """Register this page so it appears in the UI."""
        self._page.register()

    def unmount(self) -> None:
        """Unregister this page from the UI."""
        self._page.unregister()


@final
class Markdown:
    """Sanitized Markdown display block."""

    __slots__ = ("_element",)

    def __init__(
        self,
        text: LocalizedTextValue,
        *,
        visible: bool = True,
        permission: SystemPerms | str | None = None,
    ) -> None:
        """Create a Markdown display element."""
        self._element = UIMarkdownField(
            text=text,
            permission=permission,
            auto_register=False,
        )

        if not visible:
            self._element.set_invisible(publish=False)

    @property
    def text(self) -> LocalizedTextValue:
        """Current Markdown text or localization key."""
        return self._element.text

    @text.setter
    def text(self, value: LocalizedTextValue) -> None:
        self._element.set_text(value)

    def set_text(self, text: LocalizedTextValue, *, publish: bool = True) -> None:
        """Update the Markdown text content."""
        self._element.set_text(text, publish=publish)

    @property
    def visible(self) -> bool:
        """Whether this Markdown block is visible."""
        return self._element.visible

    @visible.setter
    def visible(self, value: bool) -> None:
        self._element.visible = value

    @property
    def permission(self) -> SystemPerms | str | None:
        """Optional permission required to view this element."""
        return self._element.permission


@final
class Button:
    """Interactive button control with sync or async callback."""

    __slots__ = ("_element",)

    def __init__(  # noqa: PLR0913
        self,
        text: LocalizedTextValue,
        callback: SyncOrAsyncCallback[[]],
        *,
        description: LocalizedTextValue | None = None,
        disabled: bool = False,
        visible: bool = True,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None:
        """Create an interactive button element."""
        self._element = UIButtonField(
            text=text,
            callback=callback,
            description=description,
            disabled=disabled,
            permission=read_permission,
            write_permission=write_permission,
            auto_register=False,
        )

        if not visible:
            self._element.set_invisible(publish=False)

    @property
    def text(self) -> LocalizedTextValue:
        """Button label text or localization key."""
        return self._element.text

    @text.setter
    def text(self, value: LocalizedTextValue) -> None:
        self._element.set_text(value)

    def set_text(self, text: LocalizedTextValue, *, publish: bool = True) -> None:
        """Update the button label text."""
        self._element.set_text(text, publish=publish)

    @property
    def description(self) -> LocalizedTextValue | None:
        """Optional help text or localization key."""
        return self._element.description

    @property
    def disabled(self) -> bool:
        """Whether client interaction with this button is disabled."""
        return self._element.disabled

    @disabled.setter
    def disabled(self, value: bool) -> None:
        self._element.set_disabled(value)

    def set_disabled(self, disabled: bool, *, publish: bool = True) -> None:
        """Update whether this button is disabled."""
        self._element.set_disabled(disabled, publish=publish)

    @property
    def visible(self) -> bool:
        """Whether this button is visible."""
        return self._element.visible

    @visible.setter
    def visible(self, value: bool) -> None:
        self._element.visible = value

    @property
    def read_permission(self) -> SystemPerms | str | None:
        """Permission required to view this button."""
        return self._element.permission

    @property
    def write_permission(self) -> SystemPerms | str | None:
        """Permission required to trigger this button."""
        return self._element.effective_write_permission


class ValueField[T]:
    """Public handle for a typed UI value control."""

    __slots__ = ("_element", "_owner", "_read_only")

    def __init__(
        self,
        element: UIValueField[Any],
        *,
        owner: _LifecycleOwner | None = None,
        read_only: bool = False,
    ) -> None:
        self._element = element
        self._owner = owner
        self._read_only = read_only

    @property
    def label(self) -> LocalizedTextValue:
        """Control label text or localization key."""
        return self._element.label

    @property
    def description(self) -> LocalizedTextValue | None:
        """Optional help text or localization key."""
        return self._element.description

    @property
    def value(self) -> T:
        """Current validated value of the field."""
        return cast("T", self._element.value)

    @value.setter
    def value(self, val: T) -> None:
        self.set_value(val)

    def set_value(self, val: T, *, publish: bool = True) -> T:
        """Validate and set the field value."""
        if self._read_only:
            msg = f"Field '{self.label}' is read-only"
            raise ValueError(msg)

        return cast("T", self._element.set_value(val, publish=publish))

    @property
    def disabled(self) -> bool:
        """Whether user edits to this field are disabled."""
        return self._element.disabled

    @disabled.setter
    def disabled(self, value: bool) -> None:
        self.set_disabled(value)

    def set_disabled(self, disabled: bool, *, publish: bool = True) -> None:
        """Update whether user edits to this field are disabled."""
        if self._read_only and not disabled:
            msg = f"Field '{self.label}' is read-only and cannot be enabled"
            raise ValueError(msg)

        self._element.set_disabled(disabled, publish=publish)

    @property
    def visible(self) -> bool:
        """Whether this field is visible."""
        return self._element.visible

    @visible.setter
    def visible(self, value: bool) -> None:
        self._element.visible = value

    @property
    def read_permission(self) -> SystemPerms | str | None:
        """Permission required to view this field."""
        return self._element.permission

    @property
    def write_permission(self) -> SystemPerms | str | None:
        """Permission required to modify this field."""
        return self._element.effective_write_permission


def _apply_initial_visibility(element: UIElement[Any], *, visible: bool) -> None:
    """Apply initial `visible=False` without publishing."""
    if not visible:
        element.set_invisible(publish=False)


class BoolField(ValueField[bool | None]):
    """Standalone ephemeral boolean checkbox control."""

    __slots__ = ()

    @overload
    def __init__(
        self,
        label: LocalizedTextValue,
        *,
        description: LocalizedTextValue | None = None,
        default: bool = False,
        nullable: bool = False,
        on_change: SyncOrAsyncCallback[[Any]] | None = None,
        disabled: bool = False,
        visible: bool = True,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None: ...
    @overload
    def __init__(
        self,
        label: LocalizedTextValue,
        *,
        description: LocalizedTextValue | None = None,
        default: bool | None = None,
        nullable: bool = True,
        on_change: SyncOrAsyncCallback[[Any]] | None = None,
        disabled: bool = False,
        visible: bool = True,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None: ...
    def __init__(  # noqa: PLR0913
        self,
        label: LocalizedTextValue,
        *,
        description: LocalizedTextValue | None = None,
        default: bool | None = None,
        nullable: bool = False,
        on_change: SyncOrAsyncCallback[[Any]] | None = None,
        disabled: bool = False,
        visible: bool = True,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None:
        spec = BoolFieldSpec(
            display_name=label, description=description, nullable=nullable
        )
        initial = False if default is None and not nullable else default
        element = UIBoolField(
            spec=spec,
            default=initial,
            disabled=disabled,
            on_change=on_change,
            permission=read_permission,
            write_permission=write_permission,
            auto_register=False,
        )
        _apply_initial_visibility(element, visible=visible)
        super().__init__(element)


class IntField(ValueField[int | None]):
    """Standalone ephemeral integer or slider control."""

    __slots__ = ()

    def __init__(  # noqa: PLR0913
        self,
        label: LocalizedTextValue,
        *,
        description: LocalizedTextValue | None = None,
        default: int | None = None,
        min: int | None = None,  # noqa: A002
        max: int | None = None,  # noqa: A002
        step: int | None = None,
        use_slider: bool = False,
        nullable: bool = False,
        on_change: SyncOrAsyncCallback[[Any]] | None = None,
        disabled: bool = False,
        visible: bool = True,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None:
        spec = IntFieldSpec(
            display_name=label,
            description=description,
            min=min,
            max=max,
            step=step,
            use_slider=use_slider,
            nullable=nullable,
        )
        element = UINumberField(
            spec=spec,
            default=default,
            disabled=disabled,
            on_change=on_change,
            permission=read_permission,
            write_permission=write_permission,
            auto_register=False,
        )
        _apply_initial_visibility(element, visible=visible)
        super().__init__(element)


class FloatField(ValueField[float | None]):
    """Standalone ephemeral floating-point or slider control."""

    __slots__ = ()

    def __init__(  # noqa: PLR0913
        self,
        label: LocalizedTextValue,
        *,
        description: LocalizedTextValue | None = None,
        default: float | None = None,
        min: float | None = None,  # noqa: A002
        max: float | None = None,  # noqa: A002
        step: float | None = None,
        use_slider: bool = False,
        nullable: bool = False,
        on_change: SyncOrAsyncCallback[[Any]] | None = None,
        disabled: bool = False,
        visible: bool = True,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None:
        spec = FloatFieldSpec(
            display_name=label,
            description=description,
            min=min,
            max=max,
            step=step,
            use_slider=use_slider,
            nullable=nullable,
        )
        element = UINumberField(
            spec=spec,
            default=default,
            disabled=disabled,
            on_change=on_change,
            permission=read_permission,
            write_permission=write_permission,
            auto_register=False,
        )
        _apply_initial_visibility(element, visible=visible)
        super().__init__(element)


class StrField(ValueField[str | None]):
    """Standalone ephemeral text input control."""

    __slots__ = ()

    def __init__(  # noqa: PLR0913
        self,
        label: LocalizedTextValue,
        *,
        description: LocalizedTextValue | None = None,
        default: str | None = None,
        max_length: int | None = None,
        text_format: TextFormat = TextFormat.PLAIN,
        nullable: bool = False,
        on_change: SyncOrAsyncCallback[[Any]] | None = None,
        disabled: bool = False,
        visible: bool = True,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None:
        spec = StrFieldSpec(
            display_name=label,
            description=description,
            max_length=max_length,
            text_format=text_format,
            nullable=nullable,
        )
        element = UITextField(
            spec=spec,
            default=default,
            disabled=disabled,
            on_change=on_change,
            permission=read_permission,
            write_permission=write_permission,
            auto_register=False,
        )
        _apply_initial_visibility(element, visible=visible)
        super().__init__(element)


class DateField(ValueField[dt.date | None]):
    """Standalone ephemeral calendar date control."""

    __slots__ = ()

    def __init__(  # noqa: PLR0913
        self,
        label: LocalizedTextValue,
        *,
        description: LocalizedTextValue | None = None,
        default: dt.date | None = None,
        nullable: bool = False,
        on_change: SyncOrAsyncCallback[[Any]] | None = None,
        disabled: bool = False,
        visible: bool = True,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None:
        spec = DateFieldSpec(
            display_name=label, description=description, nullable=nullable
        )
        element = UITemporalField(
            spec=spec,
            default=default,
            disabled=disabled,
            on_change=on_change,
            permission=read_permission,
            write_permission=write_permission,
            auto_register=False,
        )
        _apply_initial_visibility(element, visible=visible)
        super().__init__(element)


class TimeField(ValueField[dt.time | None]):
    """Standalone ephemeral time-of-day control."""

    __slots__ = ()

    def __init__(  # noqa: PLR0913
        self,
        label: LocalizedTextValue,
        *,
        description: LocalizedTextValue | None = None,
        default: dt.time | None = None,
        nullable: bool = False,
        on_change: SyncOrAsyncCallback[[Any]] | None = None,
        disabled: bool = False,
        visible: bool = True,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None:
        spec = TimeFieldSpec(
            display_name=label, description=description, nullable=nullable
        )
        element = UITemporalField(
            spec=spec,
            default=default,
            disabled=disabled,
            on_change=on_change,
            permission=read_permission,
            write_permission=write_permission,
            auto_register=False,
        )
        _apply_initial_visibility(element, visible=visible)
        super().__init__(element)


class DatetimeField(ValueField[dt.datetime | None]):
    """Standalone ephemeral date-and-time control."""

    __slots__ = ()

    def __init__(  # noqa: PLR0913
        self,
        label: LocalizedTextValue,
        *,
        description: LocalizedTextValue | None = None,
        default: dt.datetime | None = None,
        nullable: bool = False,
        on_change: SyncOrAsyncCallback[[Any]] | None = None,
        disabled: bool = False,
        visible: bool = True,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None:
        spec = DatetimeFieldSpec(
            display_name=label, description=description, nullable=nullable
        )
        element = UITemporalField(
            spec=spec,
            default=default,
            disabled=disabled,
            on_change=on_change,
            permission=read_permission,
            write_permission=write_permission,
            auto_register=False,
        )
        _apply_initial_visibility(element, visible=visible)
        super().__init__(element)


class EnumField[E: Enum](ValueField[E | None]):
    """Standalone ephemeral Enum select control."""

    __slots__ = ()

    def __init__(  # noqa: PLR0913
        self,
        label: LocalizedTextValue,
        enum_type: type[E],
        *,
        description: LocalizedTextValue | None = None,
        default: E | None = None,
        nullable: bool = False,
        on_change: SyncOrAsyncCallback[[Any]] | None = None,
        disabled: bool = False,
        visible: bool = True,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None:
        if not isinstance(enum_type, type) or not issubclass(enum_type, Enum):
            msg = "enum_type must be an Enum subclass"
            raise TypeError(msg)

        spec = EnumFieldSpec(
            display_name=label,
            enum_type=enum_type,
            description=description,
            nullable=nullable,
        )
        element = UISelectField(
            spec=spec,
            default=default,
            disabled=disabled,
            on_change=on_change,
            permission=read_permission,
            write_permission=write_permission,
            auto_register=False,
        )
        _apply_initial_visibility(element, visible=visible)
        super().__init__(element)


class _ChoiceFieldLifecycle:
    """Lifecycle owner that resolves dynamic `ChoiceField` providers on mount."""

    __slots__ = ("_element", "_mounted_count", "_pending_default")

    def __init__(self, element: UISelectField, *, pending_default: Any = None) -> None:
        self._element = element
        self._mounted_count = 0
        self._pending_default = pending_default

    def _on_container_mount(self, *, queue_hydration: bool = True) -> None:
        self._mounted_count += 1

        if (
            self._mounted_count == 1
            and queue_hydration
            and not ctx.ui_registry.is_startup_hydrated
        ):
            ctx.ui_registry.queue_hydration(self._hydrate)

    def _on_container_unmount(self) -> None:
        if self._mounted_count > 0:
            self._mounted_count -= 1

            if self._mounted_count == 0:
                ctx.ui_registry.unqueue_hydration(self._hydrate)

    async def _hydrate(self) -> None:
        publish = self._mounted_count > 0
        await self._element.refresh_choices(publish=publish)

        if self._pending_default is not None:
            self._element.set_value(self._pending_default, publish=publish)
            self._pending_default = None


class ChoiceField[T: ChoiceValue](ValueField[T | None]):
    """Standalone ephemeral static or dynamic choice control."""

    __slots__ = ("_select",)

    def __init__(  # noqa: PLR0913
        self,
        label: LocalizedTextValue,
        *,
        choices: Sequence[FieldChoice[T]] | ChoiceProvider[T],
        value_type: type[Any] = str,
        description: LocalizedTextValue | None = None,
        default: T | None = None,
        allow_custom: bool = False,
        nullable: bool = False,
        on_change: SyncOrAsyncCallback[[Any]] | None = None,
        disabled: bool = False,
        visible: bool = True,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None:
        if value_type not in (str, int, float):
            msg = "value_type must be str, int, or float"
            raise TypeError(msg)

        spec = ChoiceFieldSpec(
            display_name=label,
            choices=choices,
            value_type=value_type,
            description=description,
            allow_custom=allow_custom,
            nullable=nullable,
        )
        is_dynamic = callable(choices)
        element = UISelectField(
            spec=spec,
            default=None if is_dynamic else default,
            choices=() if is_dynamic else None,
            disabled=disabled,
            on_change=on_change,
            permission=read_permission,
            write_permission=write_permission,
            auto_register=False,
        )

        pending_default: Any = None

        if is_dynamic and default is not None:
            validate_field_value(spec, default)
            pending_default = default

        _apply_initial_visibility(element, visible=visible)
        self._select = element
        owner = (
            _ChoiceFieldLifecycle(element, pending_default=pending_default)
            if is_dynamic
            else None
        )
        super().__init__(element, owner=owner)

    def get_options(self) -> Mapping[int, tuple[LocalizedTextValue, Any]]:
        """Return active option IDs mapped to `(label, value)`."""
        return self._select.get_options()

    def set_choices(
        self, choices: Sequence[FieldChoice[T]], *, publish: bool = True
    ) -> None:
        """Replace selectable options atomically."""
        self._select.set_choices(choices, publish=publish)

    async def refresh_choices(self, *, publish: bool = True) -> None:
        """Re-run the dynamic `ChoiceProvider` and update options."""
        await self._select.refresh_choices(publish=publish)


def _select_schema_fields(
    all_names: Sequence[str],
    selected: Sequence[str] | None,
    *,
    hidden_names: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    """Validate and order schema field names for binding."""
    if selected is None:
        return tuple(name for name in all_names if name not in hidden_names)

    valid_set = set(all_names)
    ordered: list[str] = []
    seen: set[str] = set()

    for name in selected:
        if name not in valid_set:
            msg = f"Unknown field '{name}'"
            raise KeyError(msg)

        if name in hidden_names:
            msg = (
                f"Field '{name}' has FieldVisibility.HIDDEN and cannot be bound "
                "to the UI"
            )
            raise ValueError(msg)

        if name not in seen:
            seen.add(name)
            ordered.append(name)

    return tuple(ordered)


@final
class SettingsBinding[T: SystemSettingsSchema]:
    """Bidirectional live UI binding for a registered `SystemSettingsStore`."""

    __slots__ = (
        "_fields",
        "_hidden_fields",
        "_mounted_count",
        "_on_change",
        "_specs",
        "_store",
        "_ui_fields",
        "_unsubscribe",
    )

    def __init__(
        self,
        store: SystemSettingsStore[T],
        *,
        on_change: SyncOrAsyncCallback[[T, T], T | None] | None = None,
        fields: Sequence[str] | None = None,
        disabled: bool = False,
    ) -> None:
        """Create a live UI binding for `store`.

        Args:
            store: Registered `SystemSettingsStore` from `get_system_settings_store()`.
            on_change: Optional pre-commit hook `(current, updated) -> T | None`.
                Raising `ValueError` aborts before DB persistence (HTTP 422);
                returning a modified `T` clamps/normalizes before saving.
            fields: Optional ordered subset of field names to expose.
            disabled: Whether all bound controls start disabled.
        """
        if not isinstance(store, SystemSettingsStore):
            msg = "store must be a SystemSettingsStore instance"
            raise TypeError(msg)

        info = ctx.field_registry.get_system_schema(store.namespace)

        if info.schema is not store.schema:
            msg = (
                f"Store schema {store.schema.__name__} does not match registered "
                f"schema {info.schema.__name__}"
            )
            raise TypeError(msg)

        self._store = store
        self._on_change = on_change
        self._specs = get_field_specs(store.schema)
        self._hidden_fields = frozenset(
            name
            for name, reg_field in info.fields.items()
            if reg_field.options.visibility is FieldVisibility.HIDDEN
        )
        selected_names = _select_schema_fields(
            tuple(info.fields), fields, hidden_names=self._hidden_fields
        )
        self._mounted_count = 0
        self._unsubscribe: Callable[[], None] | None = None

        ui_fields: dict[str, UIValueField[Any]] = {}
        public_fields: dict[str, ValueField[Any]] = {}

        for name in selected_names:
            reg_field = info.fields[name]
            is_read_only = reg_field.options.visibility is FieldVisibility.READ_ONLY
            is_dynamic = isinstance(reg_field.spec, ChoiceFieldSpec) and callable(
                reg_field.spec.choices
            )
            cb = None if is_read_only else partial(self._handle_ui_change, name)
            ui_field = project_field_spec(
                reg_field.spec,
                default=None if is_dynamic else reg_field.default,
                choices=() if is_dynamic else None,
                on_change=cb,
                options=UIProjectionOptions(
                    disabled=disabled or is_read_only,
                    permission=reg_field.read_permission,
                    write_permission=reg_field.write_permission,
                    auto_register=False,
                ),
            )
            ui_fields[name] = ui_field
            public_fields[name] = ValueField(
                ui_field,
                owner=self,
                read_only=is_read_only,
            )

        self._ui_fields = MappingProxyType(ui_fields)
        self._fields = MappingProxyType(public_fields)

    @property
    def store(self) -> SystemSettingsStore[T]:
        """The underlying `SystemSettingsStore`."""
        return self._store

    @property
    def fields(self) -> Mapping[str, ValueField[Any]]:
        """Read-only mapping of exposed field names to `ValueField` handles."""
        return self._fields

    def field(self, name: str) -> ValueField[Any]:
        """Return the `ValueField` handle for `name`."""
        if name in self._hidden_fields:
            msg = (
                f"Field '{name}' has FieldVisibility.HIDDEN and cannot be bound "
                "to the UI"
            )
            raise ValueError(msg)

        if name not in self._fields:
            msg = f"Unknown or unexposed field '{name}'"
            raise KeyError(msg)

        return self._fields[name]

    def __getitem__(self, name: str) -> ValueField[Any]:
        """Return the `ValueField` handle for `name`."""
        return self.field(name)

    async def _handle_ui_change(self, field_name: str, value: object) -> None:
        """Validate, persist via `_apply_with_hook`, and sync UI fields."""
        updated, changed = await self._store._apply_with_hook(
            {field_name: value},
            pre_commit=self._on_change,
        )

        if not changed:
            self._ui_fields[field_name].set_value(
                getattr(updated, field_name),
                publish=self._mounted_count > 0,
            )

    def _on_store_commit(self, settings: T, changed: frozenset[str]) -> None:
        """Sync UI controls after a committed `SystemSettingsStore` change."""
        publish = self._mounted_count > 0

        for name in changed:
            ui_field = self._ui_fields.get(name)

            if ui_field is not None:
                ui_field.set_value(getattr(settings, name), publish=publish)

    def _on_container_mount(self, *, queue_hydration: bool = True) -> None:
        """Subscribe to store commits and queue startup hydration if needed."""
        self._mounted_count += 1

        if self._mounted_count == 1:
            if self._unsubscribe is None:
                self._unsubscribe = self._store.subscribe(self._on_store_commit)

            if queue_hydration and not ctx.ui_registry.is_startup_hydrated:
                ctx.ui_registry.queue_hydration(self.hydrate)

    def _on_container_unmount(self) -> None:
        """Unsubscribe from store commits once all mounted containers detach."""
        if self._mounted_count > 0:
            self._mounted_count -= 1

            if self._mounted_count == 0:
                ctx.ui_registry.unqueue_hydration(self.hydrate)

                if self._unsubscribe is not None:
                    self._unsubscribe()
                    self._unsubscribe = None

    async def _hydrate(self) -> None:
        """Internal hydration hook invoked on `mount_async()` or startup."""
        await self.hydrate()

    async def hydrate(self) -> None:
        """Load persisted values from the database and resolve dynamic choices."""
        publish = self._mounted_count > 0

        if has_dynamic_choices(self._store.schema):
            resolved = await resolve_schema_choices(self._store.schema)

            for name, choices in resolved.items():
                ui_field = self._ui_fields.get(name)

                if isinstance(ui_field, UISelectField):
                    ui_field.set_choices(choices, publish=publish)

        current = await self._store.get()

        for name, ui_field in self._ui_fields.items():
            ui_field.set_value(getattr(current, name), publish=publish)

    async def refresh_choices(
        self, field_name: str | None = None, *, publish: bool = True
    ) -> None:
        """Refresh dynamic `ChoiceProvider` options for one or all choice fields."""
        targets = (
            (field_name,)
            if field_name is not None
            else tuple(
                name
                for name, spec in self._specs.items()
                if name in self._ui_fields
                and isinstance(spec, ChoiceFieldSpec)
                and callable(spec.choices)
            )
        )

        for name in targets:
            if name not in self._ui_fields:
                msg = f"Unknown or unexposed field '{name}'"
                raise KeyError(msg)

            ui_field = self._ui_fields[name]

            if not isinstance(ui_field, UISelectField):
                msg = f"Field '{name}' is not a ChoiceField"
                raise TypeError(msg)

            await ui_field.refresh_choices(publish=publish)

    def set_disabled(self, disabled: bool, *, publish: bool = True) -> None:
        """Enable or disable all editable fields in this binding."""
        for name, public_field in self._fields.items():
            if not public_field._read_only:
                self._ui_fields[name].set_disabled(disabled, publish=publish)


@final
class SchemaBinding[T]:
    """Live UI binding for an in-memory `@field_schema` instance."""

    __slots__ = (
        "_fields",
        "_instance",
        "_mounted_count",
        "_on_change",
        "_specs",
        "_ui_fields",
    )

    def __init__(  # noqa: PLR0913
        self,
        instance: T,
        *,
        on_change: SyncOrAsyncCallback[[T, T], T | None] | None = None,
        fields: Sequence[str] | None = None,
        disabled: bool = False,
        read_permission: SystemPerms | str | None = None,
        write_permission: Any = _UNSET_PERM,
    ) -> None:
        """Create a live UI binding for an in-memory `@field_schema` instance."""
        if isinstance(instance, type) or not is_field_schema(type(instance)):
            msg = "SchemaBinding requires a @field_schema instance"
            raise TypeError(msg)

        self._instance: T = instance
        self._on_change = on_change
        self._specs = get_field_specs(cast("Any", instance))
        selected_names = _select_schema_fields(tuple(self._specs), fields)
        self._mounted_count = 0

        ui_fields: dict[str, UIValueField[Any]] = {}
        public_fields: dict[str, ValueField[Any]] = {}

        for name in selected_names:
            spec = self._specs[name]
            is_dynamic = isinstance(spec, ChoiceFieldSpec) and callable(spec.choices)
            val = getattr(instance, name)
            ui_field = project_field_spec(
                spec,
                default=None if is_dynamic else val,
                choices=() if is_dynamic else None,
                on_change=partial(self._handle_ui_change, name),
                options=UIProjectionOptions(
                    disabled=disabled,
                    permission=read_permission,
                    write_permission=write_permission,
                    auto_register=False,
                ),
            )

            ui_fields[name] = ui_field
            public_fields[name] = ValueField(ui_field, owner=self)

        self._ui_fields = MappingProxyType(ui_fields)
        self._fields = MappingProxyType(public_fields)

    @property
    def instance(self) -> T:
        """Current `@field_schema` instance."""
        return self._instance

    @property
    def fields(self) -> Mapping[str, ValueField[Any]]:
        """Read-only mapping of exposed field names to `ValueField` handles."""
        return self._fields

    def field(self, name: str) -> ValueField[Any]:
        """Return the `ValueField` handle for `name`."""
        if name not in self._fields:
            msg = f"Unknown or unexposed field '{name}'"
            raise KeyError(msg)

        return self._fields[name]

    def __getitem__(self, name: str) -> ValueField[Any]:
        """Return the `ValueField` handle for `name`."""
        return self.field(name)

    async def _handle_ui_change(self, field_name: str, value: object) -> None:
        """Validate, invoke `on_change`, and sync all fields."""
        proposed, changed = apply_schema_updates(
            cast("Any", self._instance), {field_name: value}
        )

        if not changed:
            return

        final = proposed

        if self._on_change is not None:
            result = self._on_change(self._instance, proposed)

            if inspect.isawaitable(result):
                result = await result

            if result is not None:
                if not isinstance(result, type(self._instance)):
                    msg = (
                        f"on_change must return an instance of "
                        f"{type(self._instance).__name__} or None"
                    )
                    raise TypeError(msg)

                final = result

        self._instance = final
        publish = self._mounted_count > 0
        self.sync(final, publish=publish)
        self._ui_fields[field_name].set_value(
            getattr(final, field_name),
            publish=publish,
        )

    def sync(self, instance: T, *, publish: bool = True) -> frozenset[str]:
        """Push updated values from `instance` into the bound UI fields."""
        if not isinstance(instance, type(self._instance)):
            msg = f"Expected instance of {type(self._instance).__name__}"
            raise TypeError(msg)

        self._instance = instance
        changed: set[str] = set()

        for name, ui_field in self._ui_fields.items():
            new_val = getattr(instance, name)
            before = ui_field.value
            ui_field.set_value(new_val, publish=publish)

            if ui_field.value != before or type(ui_field.value) is not type(before):
                changed.add(name)

        return frozenset(changed)

    def _on_container_mount(self, *, queue_hydration: bool = True) -> None:
        self._mounted_count += 1

        if (
            self._mounted_count == 1
            and queue_hydration
            and has_dynamic_choices(cast("Any", self._instance))
            and not ctx.ui_registry.is_startup_hydrated
        ):
            ctx.ui_registry.queue_hydration(self._hydrate)

    def _on_container_unmount(self) -> None:
        if self._mounted_count > 0:
            self._mounted_count -= 1

            if self._mounted_count == 0:
                ctx.ui_registry.unqueue_hydration(self._hydrate)

    async def _hydrate(self) -> None:
        """Resolve dynamic choices for this schema binding."""
        if has_dynamic_choices(cast("Any", self._instance)):
            publish = self._mounted_count > 0
            await self.refresh_choices(publish=publish)
            self.sync(self._instance, publish=publish)

    async def refresh_choices(
        self, field_name: str | None = None, *, publish: bool = True
    ) -> None:
        """Refresh dynamic `ChoiceProvider` options for one or all choice fields."""
        targets = (
            (field_name,)
            if field_name is not None
            else tuple(
                name
                for name, spec in self._specs.items()
                if name in self._ui_fields
                and isinstance(spec, ChoiceFieldSpec)
                and callable(spec.choices)
            )
        )

        for name in targets:
            if name not in self._ui_fields:
                msg = f"Unknown or unexposed field '{name}'"
                raise KeyError(msg)

            ui_field = self._ui_fields[name]

            if not isinstance(ui_field, UISelectField):
                msg = f"Field '{name}' is not a ChoiceField"
                raise TypeError(msg)

            await ui_field.refresh_choices(publish=publish)

    def set_disabled(self, disabled: bool, *, publish: bool = True) -> None:
        """Enable or disable all fields in this binding."""
        for ui_field in self._ui_fields.values():
            ui_field.set_disabled(disabled, publish=publish)


type GroupChild = (
    Markdown | Button | ValueField[Any] | SettingsBinding[Any] | SchemaBinding[Any]
)
type SectionChild = Group | GroupChild


def _expand_child_elements(
    item: SectionChild,
    *,
    allow_group: bool,
) -> tuple[tuple[UIElement[Any], ...], tuple[_LifecycleOwner, ...]]:
    """Expand a public UI item into internal `UIElement`s and lifecycle owners."""
    if isinstance(item, Section):
        msg = "Section cannot be nested inside another Section or Group"
        raise TypeError(msg)

    if isinstance(item, Group):
        if not allow_group:
            msg = "Group cannot be nested inside another Group"
            raise TypeError(msg)

        return (item._tree,), item._collect_lifecycle_owners()

    if isinstance(item, (Markdown, Button)):
        return (item._element,), ()

    if isinstance(item, ValueField):
        owners = (item._owner,) if item._owner is not None else ()
        return (item._element,), owners

    if isinstance(item, (SettingsBinding, SchemaBinding)):
        elements = tuple(item._ui_fields.values())
        return elements, (item,)

    msg = f"Unsupported UI child type: {type(item).__name__}"
    raise TypeError(msg)


def _register_subtree(tree: UIElementTree) -> None:
    """Register `tree` and all unregistered descendants before mapping."""
    for child in tree:
        if isinstance(child, UIElementTree):
            _register_subtree(child)
        elif not child.registered:
            child.register(publish=False)

    if not tree.registered:
        tree.register(publish=False)


def _unregister_orphan_elements(elements: Sequence[UIElement[Any]]) -> None:
    """Unregister elements no longer referenced by any registered tree."""
    for elem in elements:
        if not elem.registered:
            continue

        if isinstance(elem, UIElementTree):
            elem.unregister(recursive=True, force=False)
        elif not ctx.ui_registry._has_registered_parent(elem):
            elem.unregister()


@final
class Group:
    """Depth-1 `<fieldset>` container grouping related UI controls."""

    __slots__ = ("_items", "_tree")

    def __init__(
        self,
        label: LocalizedTextValue | None = None,
        *,
        children: Sequence[GroupChild] = (),
        permission: SystemPerms | str | None = None,
        visible: bool = True,
    ) -> None:
        """Create a depth-1 `Group` container."""
        self._tree = UIElementTree(
            label=label,
            permission=permission,
            auto_register=False,
        )

        if not visible:
            self._tree.set_invisible(publish=False)

        self._items: list[GroupChild] = []

        if children:
            self.add(*children)

    @property
    def label(self) -> LocalizedTextValue | None:
        """Optional `<legend>` label for this group."""
        return self._tree.label

    @label.setter
    def label(self, value: LocalizedTextValue | None) -> None:
        self._tree.set_label(value)

    @property
    def visible(self) -> bool:
        """Whether this group is visible."""
        return self._tree.visible

    @visible.setter
    def visible(self, value: bool) -> None:
        self._tree.visible = value

    @property
    def permission(self) -> SystemPerms | str | None:
        """Optional read permission required to view this group."""
        return self._tree.permission

    def _collect_lifecycle_owners(self) -> tuple[_LifecycleOwner, ...]:
        """Collect all lifecycle owners from children in this group."""
        owners: list[_LifecycleOwner] = []

        for item in self._items:
            _, item_owners = _expand_child_elements(item, allow_group=False)
            owners.extend(item_owners)

        return tuple(owners)

    def add(self, *items: GroupChild) -> None:
        """Add one or more controls or bindings to this group."""
        expanded: list[
            tuple[GroupChild, tuple[UIElement[Any], ...], tuple[_LifecycleOwner, ...]]
        ] = []

        for item in items:
            elements, owners = _expand_child_elements(item, allow_group=False)
            expanded.append((item, elements, owners))

        is_mounted = self._tree.registered

        for item, elements, owners in expanded:
            self._items.append(item)

            if is_mounted:
                for elem in elements:
                    if not elem.registered:
                        elem.register(publish=True)

                for owner in owners:
                    owner._on_container_mount()

                for elem in elements:
                    self._tree.add_element(elem, publish=False)
            else:
                self._tree._add_elements_quiet(elements)

        if is_mounted and expanded:
            self._tree.publish_update_event()

    def remove(self, item: GroupChild) -> None:
        """Remove a control or binding from this group."""
        if item not in self._items:
            msg = "Item is not in this Group"
            raise ValueError(msg)

        elements, owners = _expand_child_elements(item, allow_group=False)
        self._items.remove(item)
        is_mounted = self._tree.registered

        for elem in elements:
            self._tree.remove_element(elem, publish=False)

        if is_mounted:
            self._tree.publish_update_event()

            for owner in owners:
                owner._on_container_unmount()

            _unregister_orphan_elements(elements)


@final
class Section:
    """Depth-0 `<section>` container mounted onto a `Page` or `AdminPage`."""

    __slots__ = ("_items", "_mapped_page", "_tree")

    def __init__(
        self,
        label: LocalizedTextValue | None = None,
        *,
        children: Sequence[SectionChild] = (),
        permission: SystemPerms | str | None = None,
        visible: bool = True,
    ) -> None:
        """Create an unmounted depth-0 `Section` container."""
        self._tree = UIElementTree(
            label=label,
            permission=permission,
            auto_register=False,
        )

        if not visible:
            self._tree.set_invisible(publish=False)

        self._items: list[SectionChild] = []
        self._mapped_page: str | None = None

        if children:
            self.add(*children)

    @property
    def label(self) -> LocalizedTextValue | None:
        """Optional `<h2>` heading label for this section."""
        return self._tree.label

    @label.setter
    def label(self, value: LocalizedTextValue | None) -> None:
        self._tree.set_label(value)

    @property
    def visible(self) -> bool:
        """Whether this section is visible."""
        return self._tree.visible

    @visible.setter
    def visible(self, value: bool) -> None:
        self._tree.visible = value

    @property
    def permission(self) -> SystemPerms | str | None:
        """Optional read permission required to view this section."""
        return self._tree.permission

    @property
    def mounted(self) -> bool:
        """Whether this section is currently mounted onto a page."""
        return self._mapped_page is not None and self._tree.registered

    def _collect_lifecycle_owners(self) -> tuple[_LifecycleOwner, ...]:
        """Collect all lifecycle owners across this section and its groups."""
        owners: list[_LifecycleOwner] = []

        for item in self._items:
            _, item_owners = _expand_child_elements(item, allow_group=True)
            owners.extend(item_owners)

        return tuple(owners)

    def _resolve_page_name(self, page: Page | AdminPage) -> str:
        """Validate and return the target page route name."""
        if isinstance(page, Page):
            return page.name

        if isinstance(page, AdminPage):
            return page.value

        msg = "page must be a Page or AdminPage"
        raise TypeError(msg)

    def mount(self, page: Page | AdminPage) -> None:
        """Synchronously mount this section onto `page`.

        Safe to call at plugin import time: any `SettingsBinding`,
        `SchemaBinding`, or dynamic `ChoiceField` children automatically queue
        for hydration during server startup.
        """
        if self.mounted:
            msg = f"Section is already mounted on '{self._mapped_page}'"
            raise RuntimeError(msg)

        page_name = self._resolve_page_name(page)
        _register_subtree(self._tree)
        self._tree.map_to_page(page_name, publish=True)
        self._mapped_page = page_name

        for owner in self._collect_lifecycle_owners():
            owner._on_container_mount(queue_hydration=True)

    async def mount_async(self, page: Page | AdminPage) -> None:
        """Hydrate bindings/dynamic choices and mount this section onto `page`."""
        if self.mounted:
            msg = f"Section is already mounted on '{self._mapped_page}'"
            raise RuntimeError(msg)

        page_name = self._resolve_page_name(page)
        owners = self._collect_lifecycle_owners()

        for owner in owners:
            await owner._hydrate()

        _register_subtree(self._tree)
        self._tree.map_to_page(page_name, publish=True)
        self._mapped_page = page_name

        for owner in owners:
            owner._on_container_mount(queue_hydration=False)

    def unmount(self) -> None:
        """Unmount this section from its page and tear down owned elements."""
        if not self.mounted:
            msg = "Section is not currently mounted"
            raise RuntimeError(msg)

        for owner in self._collect_lifecycle_owners():
            owner._on_container_unmount()

        self._mapped_page = None
        self._tree.unregister(recursive=True, force=False)

    def add(self, *items: SectionChild) -> None:
        """Add one or more groups, controls, or bindings to this section."""
        expanded: list[
            tuple[SectionChild, tuple[UIElement[Any], ...], tuple[_LifecycleOwner, ...]]
        ] = []

        for item in items:
            elements, owners = _expand_child_elements(item, allow_group=True)
            expanded.append((item, elements, owners))

        is_mounted = self.mounted

        for item, elements, owners in expanded:
            self._items.append(item)

            if is_mounted:
                for elem in elements:
                    if isinstance(elem, UIElementTree):
                        _register_subtree(elem)
                    elif not elem.registered:
                        elem.register(publish=True)

                for owner in owners:
                    owner._on_container_mount()

                for elem in elements:
                    self._tree.add_element(elem, publish=False)
            else:
                self._tree._add_elements_quiet(elements)

        if is_mounted and expanded:
            self._tree.publish_update_event()

    def remove(self, item: SectionChild) -> None:
        """Remove a group, control, or binding from this section."""
        if item not in self._items:
            msg = "Item is not in this Section"
            raise ValueError(msg)

        elements, owners = _expand_child_elements(item, allow_group=True)
        self._items.remove(item)
        is_mounted = self.mounted

        for elem in elements:
            self._tree.remove_element(elem, publish=False)

        if is_mounted:
            self._tree.publish_update_event()

            for owner in owners:
                owner._on_container_unmount()

            _unregister_orphan_elements(elements)
