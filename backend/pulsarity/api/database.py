"""Database entity fields, system settings, and typed async stores.

Extend race entities (such as pilots or heats) with ``@register_entity_fields``
and persist global plugin settings with ``@register_system_settings``.

Invariants:
    - Stack ``@register_entity_fields(EntityTarget.<TARGET>, namespace=...)``
      or ``@register_system_settings(namespace=...)`` (outer) above
      ``@field_schema`` (inner).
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


    @register_system_settings(namespace="my_plugin")
    @field_schema
    class MySettings(SystemSettingsSchema):
        enabled: bool = bool_field(
            default=True,
            display_name_key=l10n.key("enabled"),
        )


    async def is_enabled() -> bool:
        store = get_system_settings_store(namespace="my_plugin", schema=MySettings)
        return (await store.get()).enabled
    ```

Documentation:
    Run ``pulsarity docs database`` for the full guide.
"""

from typing import Protocol, overload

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


class _EntitySchemaDecorator(Protocol):
    """Protocol for `@register_entity_fields(...)` class decorator."""

    def __call__[T: EntityFieldSchema](self, schema: type[T], /) -> type[T]: ...


class _SystemSettingsDecorator(Protocol):
    """Protocol for `@register_system_settings(...)` class decorator."""

    def __call__[T: SystemSettingsSchema](self, schema: type[T], /) -> type[T]: ...


@overload
def register_entity_fields[T: EntityFieldSchema](
    target: EntityTarget,
    *,
    namespace: str,
    schema: type[T],
) -> type[T]: ...
@overload
def register_entity_fields(
    target: EntityTarget,
    *,
    namespace: str,
    schema: None = None,
) -> _EntitySchemaDecorator: ...
def register_entity_fields[T: EntityFieldSchema](
    target: EntityTarget,
    *,
    namespace: str,
    schema: type[T] | None = None,
) -> type[T] | _EntitySchemaDecorator:
    """Register custom typed fields on a race database entity.

    Supports both direct registration (`register_entity_fields(..., schema=MySchema)`)
    and decorator usage (`@register_entity_fields(...)`). Retrieve the typed
    store afterwards via `get_entity_field_store()`.

    Args:
        target: Target database entity (e.g., `EntityTarget.PILOT`).
        namespace: Unique plugin or subsystem namespace (1-64 characters).
        schema: `@field_schema`-decorated subclass of `EntityFieldSchema`, or
            `None` when used as a class decorator.

    Returns:
        The registered schema class when `schema` is provided, or a class
        decorator returning the registered schema class unchanged.

    Raises:
        TypeError: If `target` or `schema` has an invalid type.
        ValueError: If `namespace` is invalid, a field lacks a default, or
            `unique=True` is configured on a non-nullable or non-None-default
            field.
        RuntimeError: If `(target, namespace)` is already registered.
    """
    if schema is None:

        def _decorator[S: EntityFieldSchema](cls: type[S]) -> type[S]:
            return ctx.field_registry.register_entity_fields(
                target,
                namespace=namespace,
                schema=cls,
            )

        return _decorator

    return ctx.field_registry.register_entity_fields(
        target,
        namespace=namespace,
        schema=schema,
    )


@overload
def register_system_settings[T: SystemSettingsSchema](
    *,
    namespace: str,
    schema: type[T],
) -> type[T]: ...
@overload
def register_system_settings(
    *,
    namespace: str,
    schema: None = None,
) -> _SystemSettingsDecorator: ...
def register_system_settings[T: SystemSettingsSchema](
    *,
    namespace: str,
    schema: type[T] | None = None,
) -> type[T] | _SystemSettingsDecorator:
    """Register persistent global settings stored in the system database.

    Supports both direct registration
    (`register_system_settings(..., schema=MySchema)`) and decorator usage
    (`@register_system_settings(...)`). Retrieve the typed store afterwards via
    `get_system_settings_store()`.

    Args:
        namespace: Unique plugin or subsystem namespace (1-64 characters).
        schema: `@field_schema`-decorated subclass of `SystemSettingsSchema`, or
            `None` when used as a class decorator.

    Returns:
        The registered schema class when `schema` is provided, or a class
        decorator returning the registered schema class unchanged.

    Raises:
        TypeError: If `schema` is not a `@field_schema` subclass of
            `SystemSettingsSchema`.
        ValueError: If `namespace` is invalid, a field lacks a default, or
            `unique=True` is configured on a system setting.
        RuntimeError: If `namespace` is already registered.
    """
    if schema is None:

        def _decorator[S: SystemSettingsSchema](cls: type[S]) -> type[S]:
            return ctx.field_registry.register_system_settings(
                namespace=namespace,
                schema=cls,
            )

        return _decorator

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
