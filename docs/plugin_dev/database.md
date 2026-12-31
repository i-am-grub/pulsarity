# Database Attributes

Plugins can attach typed, validated fields to race entities (such as `Pilot`,
`RaceEvent`, `RaceClass`, `Round`, `Heat`, `Slot`, and `Lap`) as well as
persistent global settings in the system database using
{py:mod}`pulsarity.api.database` and {py:mod}`pulsarity.api.fields`.

## Defining & Registering Fields

Subclass {py:class}`~pulsarity.api.database.EntityFieldSchema` (for entity
attributes) or {py:class}`~pulsarity.api.database.SystemFieldSchema` (for
system-wide settings), decorate with
{py:func}`~pulsarity.api.fields.field_schema`, and attach optional
{py:class}`~pulsarity.api.database.AttributeOptions` via `typing.Annotated`:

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
    AttributeOptions,
    EntityFieldSchema,
    EntityTarget,
    FieldVisibility,
    SystemFieldSchema,
    get_entity_store,
    get_system_store,
    register_entity_fields,
    register_system_fields,
)
from pulsarity.api.fields import TextFormat, field_schema, int_field, str_field


@register_entity_fields(EntityTarget.PILOT, namespace="external_sync")
@field_schema
class ExternalPilotFields(EntityFieldSchema):
    external_id: Annotated[
        int | None,
        AttributeOptions(
            visibility=FieldVisibility.READ_ONLY,
            indexed=True,
            unique=True,
        ),
    ] = int_field(default=None, display_name="External Pilot ID", min=1, nullable=True)


@register_system_fields(namespace="external_sync")
@field_schema
class ExternalSystemFields(SystemFieldSchema):
    api_key: Annotated[
        str | None,
        AttributeOptions(visibility=FieldVisibility.EDITABLE),
    ] = str_field(
        default=None,
        display_name="API Key",
        text_format=TextFormat.PASSWORD,
        nullable=True,
    )


# Retrieve typed stores explicitly via get_entity_store() / get_system_store()
pilot_store = get_entity_store(
    EntityTarget.PILOT,
    namespace="external_sync",
    schema=ExternalPilotFields,
)
system_store = get_system_store(
    namespace="external_sync",
    schema=ExternalSystemFields,
)
```

## Reading, Updating, & Querying

`get_entity_store()` and `get_system_store()` return an asynchronous typed
store (`EntityAttributeStore` / `SystemAttributeStore`) whose methods (`get`,
`set`, `update`, and `find_ids`) are `async def` coroutines:

```python
fields = await pilot_store.get(pilot_id)
await pilot_store.update(pilot_id, external_id=12345)
matching_ids = await pilot_store.find_ids(external_id=12345)

settings = await system_store.get()
await system_store.update(api_key="new-secret")
```
