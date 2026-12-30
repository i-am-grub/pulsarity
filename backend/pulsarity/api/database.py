"""Public database attribute registration and typed store API for plugins."""

from typing import Protocol, overload

from pulsarity._core import ctx
from pulsarity._core.database.attributes import (
    AsyncEntityAttributeStore,
    AsyncSystemAttributeStore,
    AttributeOptions,
    EntityAttributeStore,
    EntityFieldSchema,
    EntityTarget,
    FieldVisibility,
    SystemAttributeStore,
    SystemFieldSchema,
)

__all__ = (
    "AsyncEntityAttributeStore",
    "AsyncSystemAttributeStore",
    "AttributeOptions",
    "EntityAttributeStore",
    "EntityFieldSchema",
    "EntityTarget",
    "FieldVisibility",
    "SystemAttributeStore",
    "SystemFieldSchema",
    "get_entity_store",
    "get_system_store",
    "register_entity_fields",
    "register_system_fields",
)


class _EntitySchemaDecorator(Protocol):
    """Protocol for `@register_entity_fields(...)` class decorator."""

    def __call__[T: EntityFieldSchema](self, schema: type[T], /) -> type[T]: ...


class _SystemSchemaDecorator(Protocol):
    """Protocol for `@register_system_fields(...)` class decorator."""

    def __call__[T: SystemFieldSchema](self, schema: type[T], /) -> type[T]: ...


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
    store afterwards via `get_entity_store()`.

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
            return ctx.attribute_registry.register_entity_fields(
                target,
                namespace=namespace,
                schema=cls,
            )

        return _decorator

    return ctx.attribute_registry.register_entity_fields(
        target,
        namespace=namespace,
        schema=schema,
    )


@overload
def register_system_fields[T: SystemFieldSchema](
    *,
    namespace: str,
    schema: type[T],
) -> type[T]: ...
@overload
def register_system_fields(
    *,
    namespace: str,
    schema: None = None,
) -> _SystemSchemaDecorator: ...
def register_system_fields[T: SystemFieldSchema](
    *,
    namespace: str,
    schema: type[T] | None = None,
) -> type[T] | _SystemSchemaDecorator:
    """Register persistent global settings stored in the system database.

    Supports both direct registration (`register_system_fields(..., schema=MySchema)`)
    and decorator usage (`@register_system_fields(...)`). Retrieve the typed
    store afterwards via `get_system_store()`.

    Args:
        namespace: Unique plugin or subsystem namespace (1-64 characters).
        schema: `@field_schema`-decorated subclass of `SystemFieldSchema`, or
            `None` when used as a class decorator.

    Returns:
        The registered schema class when `schema` is provided, or a class
        decorator returning the registered schema class unchanged.

    Raises:
        TypeError: If `schema` is not a `@field_schema` subclass of
            `SystemFieldSchema`.
        ValueError: If `namespace` is invalid, a field lacks a default, or
            `unique=True` is configured on a system field.
        RuntimeError: If `namespace` is already registered.
    """
    if schema is None:

        def _decorator[S: SystemFieldSchema](cls: type[S]) -> type[S]:
            return ctx.attribute_registry.register_system_fields(
                namespace=namespace,
                schema=cls,
            )

        return _decorator

    return ctx.attribute_registry.register_system_fields(
        namespace=namespace,
        schema=schema,
    )


def get_entity_store[T: EntityFieldSchema](
    target: EntityTarget,
    *,
    namespace: str,
    schema: type[T],
) -> EntityAttributeStore[T]:
    """Retrieve the typed `EntityAttributeStore` for a registered schema.

    Args:
        target: Target database entity (e.g., `EntityTarget.PILOT`).
        namespace: Registered plugin or subsystem namespace.
        schema: Exact `EntityFieldSchema` subclass registered under
            `(target, namespace)`.

    Returns:
        A typed `EntityAttributeStore` providing synchronous methods by default
        and asynchronous methods under `.aio`.

    Raises:
        KeyError: If `(target, namespace)` is not registered.
        TypeError: If `schema` does not match the registered schema class.
    """
    return ctx.attribute_registry.get_entity_store(
        target,
        namespace=namespace,
        schema=schema,
    )


def get_system_store[T: SystemFieldSchema](
    *,
    namespace: str,
    schema: type[T],
) -> SystemAttributeStore[T]:
    """Retrieve the typed `SystemAttributeStore` for a registered system schema.

    Args:
        namespace: Registered plugin or subsystem namespace.
        schema: Exact `SystemFieldSchema` subclass registered under `namespace`.

    Returns:
        A typed `SystemAttributeStore` providing synchronous methods by default
        and asynchronous methods under `.aio`.

    Raises:
        KeyError: If `namespace` is not registered.
        TypeError: If `schema` does not match the registered schema class.
    """
    return ctx.attribute_registry.get_system_store(
        namespace=namespace,
        schema=schema,
    )
