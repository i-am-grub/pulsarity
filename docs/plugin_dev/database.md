# Database Fields & System Settings

Plugins can attach typed, validated fields to race entities (such as `Pilot`,
`RaceEvent`, `RaceClass`, `Round`, `Heat`, `Slot`, and `Lap`) as well as
persistent global settings in the system database using
{py:mod}`pulsarity.api.database` and {py:mod}`pulsarity.api.fields`.

## Defining & Registering Fields

Subclass {py:class}`~pulsarity.api.database.EntityFieldSchema` (for entity
fields) or {py:class}`~pulsarity.api.database.SystemSettingsSchema` (for
system-wide settings), decorate with
{py:func}`~pulsarity.api.fields.field_schema`, and attach optional
{py:class}`~pulsarity.api.database.FieldOptions` via `typing.Annotated`:

-   Every field must define a `default` (for example `default=None` with
    `nullable=True`) so pre-existing database rows load safely.
-   Setting `unique=True` on an entity field requires `nullable=True` and
    `default=None`, and enforces uniqueness across non-`None` values at the
    database level.
-   `visibility` ({py:class}`~pulsarity.api.database.FieldVisibility`) controls
    whether the field is `EDITABLE`, `READ_ONLY`, or `HIDDEN` in UIs.

```python
from typing import Annotated

from pulsarity.api.database import (
    EntityFieldSchema,
    EntityTarget,
    FieldOptions,
    FieldVisibility,
    SystemSettingsSchema,
    get_entity_field_store,
    get_system_settings_store,
)
from pulsarity.api.fields import TextFormat, int_field, str_field
from pulsarity.api.plugin import PluginMeta, PluginRegistry

PLUGIN_META = PluginMeta(
    namespace="external_sync",
    display_name="External Sync",
)
registry = PluginRegistry(PLUGIN_META)


@registry.entity_fields(EntityTarget.PILOT)
class ExternalPilotFields(EntityFieldSchema):
    external_id: Annotated[
        int | None,
        FieldOptions(
            visibility=FieldVisibility.READ_ONLY,
            indexed=True,
            unique=True,
        ),
    ] = int_field(
        default=None,
        display_name_key=registry.l10n.key("external_id"),
        min=1,
        nullable=True,
    )


@registry.system_settings
class ExternalSystemSettings(SystemSettingsSchema):
    api_key: Annotated[
        str | None,
        FieldOptions(visibility=FieldVisibility.EDITABLE),
    ] = str_field(
        default=None,
        display_name_key=registry.l10n.key("api_key"),
        text_format=TextFormat.PASSWORD,
        nullable=True,
    )


# Call registry.apply() inside your plugin's setup(), then retrieve typed stores:
pilot_store = get_entity_field_store(
    EntityTarget.PILOT,
    namespace="external_sync",
    schema=ExternalPilotFields,
)
system_store = get_system_settings_store(
    namespace="external_sync",
    schema=ExternalSystemSettings,
)
```

For imperative registration inside `setup()`, use
{py:func}`~pulsarity.api.database.register_entity_fields` and
{py:func}`~pulsarity.api.database.register_system_settings` with `@field_schema`
classes.

## Reading, Updating, Subscribing, & Querying

`get_entity_field_store()` and `get_system_settings_store()` return asynchronous
typed stores ({py:class}`~pulsarity.api.database.EntityFieldStore` /
{py:class}`~pulsarity.api.database.SystemSettingsStore`) whose persistence
methods (`get`, `set`, `update`, and `find_ids`) are `async def` coroutines.
`SystemSettingsStore.subscribe()` registers a sync or async callback invoked
after any committed change (`set`, `update`, or UI edit):

```python
fields = await pilot_store.get(pilot_id)
await pilot_store.update(pilot_id, external_id=12345)
matching_ids = await pilot_store.find_ids(external_id=12345)

unsubscribe = system_store.subscribe(
    lambda settings, changed: print(f"Updated {changed}: {settings}")
)
settings = await system_store.get()
await system_store.update(api_key="new-secret")
unsubscribe()
```
