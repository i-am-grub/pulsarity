"""Database entity fields, system settings, and typed async stores.

Extend race entities (such as pilots or heats) with ``register_entity_fields``
(or ``PluginRegistry.entity_fields``) and persist global plugin settings with
``register_system_settings`` (or ``PluginRegistry.system_settings``).

Invariants:
    - ``namespace`` must be 1-64 characters matching ``[a-z0-9_-]``.
    - Every field on a persisted schema must define a ``default``.
    - ``unique=True`` (via ``FieldOptions`` in ``typing.Annotated``) requires
      ``nullable=True`` and ``default=None``, and is only valid on entity
      fields (disallowed on system settings).
    - Read and write asynchronously via ``get_entity_field_store(...)`` and
      ``get_system_settings_store(...)``.

Example:
    ```python
    from pulsarity.api.database import (
        SystemSettingsSchema,
        get_system_settings_store,
        register_system_settings,
    )
    from pulsarity.api.fields import bool_field, field_schema
    from pulsarity.api.localization import LocalizationNamespace

    l10n = LocalizationNamespace("my_plugin")


    @field_schema
    class MySettings(SystemSettingsSchema):
        enabled: bool = bool_field(
            default=True,
            display_name_key=l10n.key("enabled"),
        )


    register_system_settings(namespace="my_plugin", schema=MySettings)


    async def is_enabled() -> bool:
        store = get_system_settings_store(namespace="my_plugin", schema=MySettings)
        return (await store.get()).enabled
    ```

Documentation:
    Run ``pulsarity docs database`` for the full guide.
"""

from pulsarity._core import ctx
from pulsarity._core.database.field_stores import (
    EntityFieldSchema,
    EntityFieldStore,
    EntityTarget,
    FieldOptions,
    FieldVisibility,
    SystemSettingsSchema,
    SystemSettingsStore,
)

__all__ = (
    "EntityFieldSchema",
    "EntityFieldStore",
    "EntityTarget",
    "FieldOptions",
    "FieldVisibility",
    "SystemSettingsSchema",
    "SystemSettingsStore",
    "get_entity_field_store",
    "get_system_settings_store",
    "register_entity_fields",
    "register_system_settings",
)


def register_entity_fields[T: EntityFieldSchema](
    target: EntityTarget,
    *,
    namespace: str,
    schema: type[T],
) -> type[T]:
    """Register custom typed fields on a race database entity.

    Retrieve the typed store afterwards via `get_entity_field_store()`.

    Args:
        target: Target database entity (e.g., `EntityTarget.PILOT`).
        namespace: Unique plugin or subsystem namespace (1-64 characters).
        schema: `@field_schema`-decorated subclass of `EntityFieldSchema`.

    Returns:
        The registered schema class.

    Raises:
        TypeError: If `target` or `schema` has an invalid type.
        ValueError: If `namespace` is invalid, a field lacks a default, or
            `unique=True` is configured on a non-nullable or non-None-default
            field.
        RuntimeError: If `(target, namespace)` is already registered.
    """
    return ctx.field_registry.register_entity_fields(
        target,
        namespace=namespace,
        schema=schema,
    )


def register_system_settings[T: SystemSettingsSchema](
    *,
    namespace: str,
    schema: type[T],
) -> type[T]:
    """Register persistent global settings stored in the system database.

    Retrieve the typed store afterwards via `get_system_settings_store()`.

    Args:
        namespace: Unique plugin or subsystem namespace (1-64 characters).
        schema: `@field_schema`-decorated subclass of `SystemSettingsSchema`.

    Returns:
        The registered schema class.

    Raises:
        TypeError: If `schema` is not a `@field_schema` subclass of
            `SystemSettingsSchema`.
        ValueError: If `namespace` is invalid, a field lacks a default, or
            `unique=True` is configured on a system setting.
        RuntimeError: If `namespace` is already registered.
    """
    return ctx.field_registry.register_system_settings(
        namespace=namespace,
        schema=schema,
    )


def get_entity_field_store[T: EntityFieldSchema](
    target: EntityTarget,
    *,
    namespace: str,
    schema: type[T],
) -> EntityFieldStore[T]:
    """Retrieve the typed `EntityFieldStore` for a registered schema.

    Args:
        target: Target database entity (e.g., `EntityTarget.PILOT`).
        namespace: Registered plugin or subsystem namespace.
        schema: Exact `EntityFieldSchema` subclass registered under
            `(target, namespace)`.

    Returns:
        An asynchronous typed `EntityFieldStore` (`await store.get(...)`,
        `await store.set(...)`, `await store.update(...)`,
        `await store.find_ids(...)`).

    Raises:
        KeyError: If `(target, namespace)` is not registered.
        TypeError: If `schema` does not match the registered schema class.
    """
    return ctx.field_registry.get_entity_field_store(
        target,
        namespace=namespace,
        schema=schema,
    )


def get_system_settings_store[T: SystemSettingsSchema](
    *,
    namespace: str,
    schema: type[T],
) -> SystemSettingsStore[T]:
    """Retrieve the typed `SystemSettingsStore` for a registered schema.

    Args:
        namespace: Registered plugin or subsystem namespace.
        schema: Exact `SystemSettingsSchema` subclass registered under
            `namespace`.

    Returns:
        An asynchronous typed `SystemSettingsStore` (`await store.get()`,
        `await store.set(...)`, `await store.update(...)`,
        `store.subscribe(...)`).

    Raises:
        KeyError: If `namespace` is not registered.
        TypeError: If `schema` does not match the registered schema class.
    """
    return ctx.field_registry.get_system_settings_store(
        namespace=namespace,
        schema=schema,
    )
