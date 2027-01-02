# User Interface Elements

Plugins can add custom admin pages, mount controls onto built-in admin routes,
project persistent settings from {py:mod}`pulsarity.api.database`, and build
interactive forms or status panels using {py:mod}`pulsarity.api.ui`.

## Pages & Layout Hierarchy

Pulsarity enforces a two-level container hierarchy:

-   {py:class}`~pulsarity.api.ui.Page`: Registers a custom admin route under
    `AdminPage.ADMIN` (or another `Page`). Accepts an optional `title_key`
    ({py:class}`~pulsarity.api.localization.LocalizationKey`) and read-gate
    `permission`.
-   {py:class}`~pulsarity.api.ui.AdminPage`: Enum of built-in admin routes
    (`ADMIN`, `OVERVIEW`, `EVENT_SETUP`, `RACE`, `MARSHAL`, `RESULTS`,
    `TIMERS`, `PLUGINS`, `ADD_PLUGIN`).
-   {py:class}`~pulsarity.api.ui.Section`: Depth-0 `<section>` container
    mounted onto a `Page` or `AdminPage`. Accepts `Group`, `Markdown`, `Button`,
    `ValueField`, `SettingsBinding`, and `SchemaBinding` children (nested
    `Section` instances are rejected).
-   {py:class}`~pulsarity.api.ui.Group`: Depth-1 `<fieldset>` container for
    grouping related controls inside a `Section` (nested `Group` or `Section`
    instances are rejected).

Elements remain unregistered until their owning `Section` is mounted via
`section.mount(page)` (synchronous, safe at plugin import time) or
`await section.mount_async(page)` (asynchronous, hydrates bindings and dynamic
choices immediately). Calling `section.unmount()` tears down owned elements and
unsubscribes from bound stores cleanly.

## Permissions & Localization

-   **Containers & static display:** `Page`, `Section`, `Group`, and
    {py:class}`~pulsarity.api.ui.Markdown` accept a read-gate `permission`
    ({py:class}`~pulsarity.api.permissions.SystemPerms`, a key registered via
    {py:mod}`pulsarity.api.permissions`, or `None`).
-   **Interactive controls:** {py:class}`~pulsarity.api.ui.Button`, standalone
    value fields (`BoolField`, `IntField`, `FloatField`, `StrField`,
    `DateField`, `TimeField`, `DatetimeField`, `EnumField`, `ChoiceField`), and
    `SettingsBinding` fields support separate `read_permission` and
    `write_permission`:
    -   Missing `read_permission` hides the control.
    -   Holding `read_permission` without `write_permission` renders the control
        disabled for that user and rejects `POST` updates with HTTP `403`.
-   **Localization:** `Page.title_key` requires a `LocalizationKey`. Runtime UI
    labels (`Section`, `Group`, `Markdown`, `Button`, standalone fields, and
    `FieldChoice.label`) accept either a `LocalizationKey` (translated per
    browser locale) or a literal `str`.

## Binding Persistent System Settings

{py:class}`~pulsarity.api.ui.SettingsBinding` bridges a
{py:class}`~pulsarity.api.database.SystemSettingsStore` into any `Section` or
`Group` with automatic bidirectional synchronization:

-   Drop `binding` directly into a `Section` or `Group` to render all
    non-`HIDDEN` fields in declaration order, or place individual fields via
    `binding["field_name"]` across multiple pages/sections.
-   `FieldVisibility.HIDDEN` fields raise `ValueError` if explicitly bound.
-   `FieldVisibility.READ_ONLY` fields render disabled and reject writes.
-   Provide an optional pre-commit `on_change(current, updated) -> T | None`
    hook: raising `ValueError` aborts before database persistence (HTTP `422`),
    while returning a modified schema instance clamps or normalizes values
    before saving.
-   Changes made via the UI or via `await store.update(...)` automatically
    synchronize across all mounted placements.

```python
from typing import Annotated

from pulsarity.api.database import (
    FieldOptions,
    FieldVisibility,
    SystemSettingsSchema,
    get_system_settings_store,
)
from pulsarity.api.fields import TextFormat, int_field, str_field
from pulsarity.api.localization import LocalizationPack
from pulsarity.api.permissions import SystemPerms
from pulsarity.api.plugin import PluginMeta, PluginRegistry
from pulsarity.api.ui import (
    AdminPage,
    Button,
    Group,
    Markdown,
    Page,
    Section,
    SettingsBinding,
)

PLUGIN_META = PluginMeta(
    namespace="external_sync",
    display_name="External Sync",
)
registry = PluginRegistry(PLUGIN_META)
l10n = registry.localizations(
    en_us=LocalizationPack(
        messages={
            "perm_view": "View External Sync",
            "perm_edit": "Configure External Sync",
            "page_title": "External Sync",
            "section_config": "External Sync Configuration",
            "group_connection": "Connection",
            "api_key_name": "API Key",
            "poll_interval_name": "Poll Interval (s)",
            "cursor_name": "Internal Cursor",
            "test_conn_btn": "Test Connection",
            "quick_controls": "Quick Sync Controls",
        }
    ),
)

PERM_VIEW = registry.permission("view", label_key=l10n.key("perm_view"))
PERM_EDIT = registry.permission(
    "edit",
    label_key=l10n.key("perm_edit"),
    implies=(PERM_VIEW,),
)


@registry.system_settings
class SyncSettings(SystemSettingsSchema):
    api_key: Annotated[
        str | None,
        FieldOptions(read_permission=PERM_VIEW, write_permission=PERM_EDIT),
    ] = str_field(
        default=None,
        display_name_key=l10n.key("api_key_name"),
        text_format=TextFormat.PASSWORD,
        nullable=True,
    )
    poll_interval: Annotated[
        int,
        FieldOptions(read_permission=PERM_VIEW, write_permission=PERM_EDIT),
    ] = int_field(
        default=30,
        display_name_key=l10n.key("poll_interval_name"),
        min=5,
        max=300,
    )
    internal_cursor: Annotated[
        str | None,
        FieldOptions(visibility=FieldVisibility.HIDDEN),
    ] = str_field(
        default=None,
        display_name_key=l10n.key("cursor_name"),
        nullable=True,
    )


store = get_system_settings_store(namespace="external_sync", schema=SyncSettings)


def validate_sync_settings(
    _current: SyncSettings, updated: SyncSettings
) -> SyncSettings | None:
    if updated.poll_interval < 10 and not updated.api_key:
        msg = "Fast polling requires an API key"
        raise ValueError(msg)
    return None


async def test_connection() -> None:
    settings = await store.get()
    _ = settings


binding = SettingsBinding(store, on_change=validate_sync_settings)

page = Page("external_sync", title_key=l10n.key("page_title"), permission=PERM_VIEW)
page.mount()

Section(
    label=l10n.key("section_config"),
    permission=PERM_VIEW,
    children=[
        Markdown("Configure credentials and polling behavior."),
        Group(label=l10n.key("group_connection"), children=[binding]),
        Button(
            l10n.key("test_conn_btn"),
            callback=test_connection,
            read_permission=PERM_VIEW,
            write_permission=PERM_EDIT,
        ),
    ],
).mount(page)

Section(
    label=l10n.key("quick_controls"),
    permission=SystemPerms.RACE_CONTROL,
    children=[binding["poll_interval"]],
).mount(AdminPage.RACE)
```
