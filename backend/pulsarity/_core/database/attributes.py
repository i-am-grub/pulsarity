"""Plugin-extensible typed database attribute registry and sync/async stores."""

from __future__ import annotations

import asyncio
import re
import threading
from dataclasses import MISSING, dataclass
from dataclasses import fields as dc_fields
from enum import StrEnum, unique
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    NamedTuple,
    final,
    get_args,
    get_origin,
    get_type_hints,
)

from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from pulsarity._core import ctx
from pulsarity._core.database.heat import Heat, HeatAttribute
from pulsarity._core.database.lap import Lap, LapAttribute
from pulsarity._core.database.permission import SystemDefaultPerms
from pulsarity._core.database.pilot import Pilot, PilotAttribute
from pulsarity._core.database.raceclass import RaceClass, RaceClassAttribute
from pulsarity._core.database.raceevent import RaceEvent, RaceEventAttribute
from pulsarity._core.database.round import Round, RoundAttribute
from pulsarity._core.database.slot import Slot, SlotAttribute
from pulsarity._core.database.system_attr import SystemAttribute
from pulsarity._core.fields import (
    FieldSchema,
    FieldSpec,
    apply_schema_updates,
    deserialize_schema_values,
    get_field_specs,
    is_field_schema,
    serialize_field_value,
    validate_bool_value,
    validate_field_value,
)
from pulsarity._core.utils.asyncio import run_coroutine_from_thread

if TYPE_CHECKING:
    from collections.abc import Coroutine, Mapping

    from pulsarity._core.database._base import EntityAttributeBase, PulsarityBase

_NAMESPACE_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


@unique
class EntityTarget(StrEnum):
    """Database entities that support plugin-registered typed attributes."""

    PILOT = "pilot"
    RACE_EVENT = "race_event"
    RACE_CLASS = "race_class"
    ROUND = "round"
    HEAT = "heat"
    SLOT = "slot"
    LAP = "lap"


@unique
class FieldVisibility(StrEnum):
    """UI visibility and editability mode for a registered attribute field."""

    EDITABLE = "editable"
    READ_ONLY = "read_only"
    HIDDEN = "hidden"


@dataclass(frozen=True, slots=True, kw_only=True)
class AttributeOptions:
    """Database storage, indexing, visibility, and RBAC metadata for a field."""

    visibility: FieldVisibility = FieldVisibility.EDITABLE
    """How the field is exposed in UI forms (`EDITABLE`, `READ_ONLY`, or `HIDDEN`)"""

    indexed: bool = False
    """Hint that this field is queried frequently via `find_ids()`"""

    unique: bool = False
    """Enforce uniqueness across non-null values for this entity field"""

    read_permission: str | None = None
    """Optional permission override required to read this field"""

    write_permission: str | None = None
    """Optional permission override required to modify this field"""

    def __post_init__(self) -> None:
        if not isinstance(self.visibility, FieldVisibility):
            msg = "visibility must be a FieldVisibility member"
            raise TypeError(msg)

        validate_bool_value(self.indexed, name="indexed")
        validate_bool_value(self.unique, name="unique")

        if self.read_permission is not None and (
            not isinstance(self.read_permission, str)
            or not self.read_permission.strip()
        ):
            msg = "read_permission must be a non-empty string or None"
            raise ValueError(msg)

        if self.write_permission is not None and (
            not isinstance(self.write_permission, str)
            or not self.write_permission.strip()
        ):
            msg = "write_permission must be a non-empty string or None"
            raise ValueError(msg)


class EntityFieldSchema(FieldSchema):
    """Base marker class for `@field_schema` classes attached to an entity."""

    __slots__ = ()


class SystemFieldSchema(FieldSchema):
    """Base marker class for `@field_schema` classes stored in the system DB."""

    __slots__ = ()


@dataclass(frozen=True, slots=True)
class RegisteredAttributeField:
    """Resolved metadata for a single registered attribute field."""

    name: str
    spec: FieldSpec
    options: AttributeOptions
    default: Any
    read_permission: str
    write_permission: str


@dataclass(frozen=True, slots=True)
class RegisteredSchemaInfo:
    """Immutable metadata describing a registered entity or system attribute schema."""

    target: EntityTarget | None
    namespace: str
    schema: type[FieldSchema]
    fields: Mapping[str, RegisteredAttributeField]


class _TargetSpec(NamedTuple):
    parent_model: type[PulsarityBase]
    attr_model: type[EntityAttributeBase]
    fk_field: str
    fk_id_field: str
    default_read_perm: str
    default_write_perm: str


_ENTITY_TARGETS: dict[EntityTarget, _TargetSpec] = {
    EntityTarget.PILOT: _TargetSpec(
        parent_model=Pilot,
        attr_model=PilotAttribute,
        fk_field="pilot",
        fk_id_field="pilot_id",
        default_read_perm=SystemDefaultPerms.READ_PILOTS,
        default_write_perm=SystemDefaultPerms.WRITE_PILOTS,
    ),
    EntityTarget.RACE_EVENT: _TargetSpec(
        parent_model=RaceEvent,
        attr_model=RaceEventAttribute,
        fk_field="event",
        fk_id_field="event_id",
        default_read_perm=SystemDefaultPerms.READ_EVENTS,
        default_write_perm=SystemDefaultPerms.WRITE_EVENTS,
    ),
    EntityTarget.RACE_CLASS: _TargetSpec(
        parent_model=RaceClass,
        attr_model=RaceClassAttribute,
        fk_field="raceclass",
        fk_id_field="raceclass_id",
        default_read_perm=SystemDefaultPerms.READ_RACECLASS,
        default_write_perm=SystemDefaultPerms.WRITE_RACECLASS,
    ),
    EntityTarget.ROUND: _TargetSpec(
        parent_model=Round,
        attr_model=RoundAttribute,
        fk_field="round",
        fk_id_field="round_id",
        default_read_perm=SystemDefaultPerms.READ_ROUND,
        default_write_perm=SystemDefaultPerms.WRITE_ROUND,
    ),
    EntityTarget.HEAT: _TargetSpec(
        parent_model=Heat,
        attr_model=HeatAttribute,
        fk_field="heat",
        fk_id_field="heat_id",
        default_read_perm=SystemDefaultPerms.READ_HEAT,
        default_write_perm=SystemDefaultPerms.WRITE_HEAT,
    ),
    EntityTarget.SLOT: _TargetSpec(
        parent_model=Slot,
        attr_model=SlotAttribute,
        fk_field="slot",
        fk_id_field="slot_id",
        default_read_perm=SystemDefaultPerms.READ_HEAT,
        default_write_perm=SystemDefaultPerms.WRITE_HEAT,
    ),
    EntityTarget.LAP: _TargetSpec(
        parent_model=Lap,
        attr_model=LapAttribute,
        fk_field="lap",
        fk_id_field="lap_id",
        default_read_perm=SystemDefaultPerms.READ_HEAT,
        default_write_perm=SystemDefaultPerms.WRITE_HEAT,
    ),
}


def _validate_namespace(namespace: str) -> str:
    """Validate and return a plugin/subsystem attribute namespace."""
    if not isinstance(namespace, str) or not _NAMESPACE_PATTERN.fullmatch(namespace):
        msg = (
            "namespace must be 1-64 characters using only letters, digits, "
            "'_', '-', or '.'"
        )
        raise ValueError(msg)

    return namespace


def _extract_field_options(field_name: str, ann: Any) -> AttributeOptions:
    """Extract at most one `AttributeOptions` instance from `Annotated[...]`."""
    found: list[AttributeOptions] = []
    current = ann

    while get_origin(current) is Annotated:
        args = get_args(current)
        current = args[0]

        found.extend(meta for meta in args[1:] if isinstance(meta, AttributeOptions))

    if len(found) > 1:
        msg = f"Field '{field_name}' may define at most one AttributeOptions"
        raise TypeError(msg)

    return found[0] if found else AttributeOptions()


def _build_registered_fields(
    schema: type[FieldSchema],
    *,
    default_read_perm: str,
    default_write_perm: str,
    allow_unique: bool,
) -> Mapping[str, RegisteredAttributeField]:
    """Validate and compile field specs and `AttributeOptions` for registration."""
    specs = get_field_specs(schema)
    annotations = get_type_hints(schema, include_extras=True)
    compiled: dict[str, RegisteredAttributeField] = {}

    for dc_field in dc_fields(schema):
        if dc_field.default is MISSING:
            msg = (
                f"Attribute field '{dc_field.name}' on {schema.__name__} must "
                "define a default value (e.g. default=None when nullable=True) "
                "so pre-existing database rows can load safely"
            )
            raise ValueError(msg)

        spec = specs[dc_field.name]
        options = _extract_field_options(dc_field.name, annotations.get(dc_field.name))

        if options.unique:
            if not allow_unique:
                msg = f"System attribute '{dc_field.name}' cannot set unique=True"
                raise ValueError(msg)

            if not spec.nullable or dc_field.default is not None:
                msg = (
                    f"Unique entity attribute '{dc_field.name}' must use "
                    "nullable=True and default=None"
                )
                raise ValueError(msg)

        compiled[dc_field.name] = RegisteredAttributeField(
            name=dc_field.name,
            spec=spec,
            options=options,
            default=dc_field.default,
            read_permission=options.read_permission or default_read_perm,
            write_permission=options.write_permission or default_write_perm,
        )

    return MappingProxyType(compiled)


def _run_sync[R](coro: Coroutine[None, None, R], method_name: str) -> R:
    """Execute an async store coroutine from a non-event-loop thread."""
    try:
        running_loop = asyncio.get_running_loop()
    except RuntimeError:
        running_loop = None

    if running_loop is ctx.evt_loop:
        coro.close()
        msg = (
            f"Cannot call blocking {method_name}() on the event loop thread; "
            f"use 'await store.aio.{method_name}(...)' instead"
        )
        raise RuntimeError(msg)

    return run_coroutine_from_thread(coro).result()


@final
class AsyncEntityAttributeStore[T: EntityFieldSchema]:
    """Asynchronous typed attribute store for a registered entity schema."""

    __slots__ = ("_info", "_schema", "_target")

    def __init__(
        self,
        info: RegisteredSchemaInfo,
        schema: type[T],
        target: _TargetSpec,
    ) -> None:
        self._info = info
        self._schema = schema
        self._target = target

    async def _ensure_parent_exists(self, entity_id: int) -> None:
        """Verify that the target entity row exists in the event database."""
        exists = await self._target.parent_model.filter(id=entity_id).exists()

        if not exists:
            msg = (
                f"{self._target.parent_model.__name__} with id={entity_id} "
                "does not exist"
            )
            raise LookupError(msg)

    async def _upsert_fields(
        self,
        entity_id: int,
        field_values: Mapping[str, Any],
    ) -> None:
        """Persist explicit attribute rows for `field_values` in one transaction."""
        attr_model = self._target.attr_model
        fk_id_field = self._target.fk_id_field
        namespace = self._info.namespace
        conn_name = attr_model._meta.default_connection

        encoded: dict[str, tuple[dict[str, Any], str | None]] = {}

        for name, raw_val in field_values.items():
            reg_field = self._info.fields[name]
            validated = validate_field_value(reg_field.spec, raw_val)
            serialized = serialize_field_value(validated)
            columns = attr_model.encode_value_columns(serialized)
            unique_key = (
                attr_model.compute_unique_key(serialized)
                if reg_field.options.unique
                else None
            )
            encoded[name] = (columns, unique_key)

        try:
            async with in_transaction(conn_name):
                existing_rows = await attr_model.filter(
                    **{fk_id_field: entity_id},
                    namespace=namespace,
                    name__in=tuple(encoded),
                )
                existing_by_name = {row.name: row for row in existing_rows}
                to_create: list[EntityAttributeBase] = []

                for name, (columns, unique_key) in encoded.items():
                    row = existing_by_name.get(name)

                    if row is not None:
                        for col, col_val in columns.items():
                            setattr(row, col, col_val)

                        row.unique_key = unique_key
                        await row.save()
                    else:
                        to_create.append(
                            attr_model(
                                **{fk_id_field: entity_id},
                                namespace=namespace,
                                name=name,
                                unique_key=unique_key,
                                **columns,
                            )
                        )

                if to_create:
                    await attr_model.bulk_create(to_create)
        except IntegrityError as exc:
            msg = (
                f"Unique constraint violated for {namespace} attribute on "
                f"{self._target.parent_model.__name__}"
            )
            raise ValueError(msg) from exc

    async def get(self, entity_id: int) -> T:
        """Load and validate all schema fields for `entity_id`.

        Args:
            entity_id: Primary key of the target entity.

        Returns:
            Validated frozen schema instance populated from stored rows and
            schema defaults.

        Raises:
            LookupError: If no entity exists with `entity_id`.
            TypeError: If a stored value has an incompatible type.
            ValueError: If a stored value violates current schema constraints.
        """
        await self._ensure_parent_exists(entity_id)

        rows = await self._target.attr_model.filter(
            **{self._target.fk_id_field: entity_id},
            namespace=self._info.namespace,
        )
        raw_values = {
            row.name: row.get_value() for row in rows if row.name in self._info.fields
        }
        deserialized = deserialize_schema_values(
            self._schema,
            raw_values,
            ignore_invalid=False,
        )
        return self._schema(**deserialized)

    async def set(self, entity_id: int, value: T) -> None:
        """Persist all fields of `value` for `entity_id`.

        Args:
            entity_id: Primary key of the target entity.
            value: Schema instance to persist.

        Raises:
            TypeError: If `value` is not an instance of the registered schema.
            LookupError: If no entity exists with `entity_id`.
            ValueError: If a unique constraint is violated.
        """
        if not isinstance(value, self._schema):
            msg = f"Expected instance of {self._schema.__name__}"
            raise TypeError(msg)

        await self._ensure_parent_exists(entity_id)
        payload = {name: getattr(value, name) for name in self._info.fields}
        await self._upsert_fields(entity_id, payload)

    async def update(self, entity_id: int, **changes: Any) -> T:
        """Validate and persist partial field updates for `entity_id`.

        Args:
            entity_id: Primary key of the target entity.
            **changes: Field names and new values to persist.

        Returns:
            The updated frozen schema instance.

        Raises:
            LookupError: If no entity exists with `entity_id`.
            TypeError: If a value has an incompatible type.
            ValueError: If an unknown field, constraint violation, or unique
                collision occurs.
        """
        current = await self.get(entity_id)

        if not changes:
            return current

        updated, _ = apply_schema_updates(current, changes)
        await self._upsert_fields(entity_id, changes)
        return updated

    async def find_ids(self, **filters: Any) -> tuple[int, ...]:
        """Return sorted entity IDs matching all exact-value `filters`.

        Args:
            **filters: Field name/value pairs to match.

        Returns:
            Sorted tuple of matching entity primary keys.

        Raises:
            ValueError: If an unknown field or invalid value is provided.
            TypeError: If a filter value has an incompatible type.
        """
        validated_filters: dict[str, Any] = {}

        for name, raw_val in filters.items():
            reg_field = self._info.fields.get(name)

            if reg_field is None:
                msg = f"Unknown field '{name}'"
                raise ValueError(msg)

            validated_filters[name] = validate_field_value(reg_field.spec, raw_val)

        if not validated_filters:
            ids = await self._target.parent_model.all().values_list("id", flat=True)
            return tuple(sorted(int(i) for i in ids))

        attr_model = self._target.attr_model
        fk_id_field = self._target.fk_id_field
        namespace = self._info.namespace
        matched_ids: set[int] | None = None
        all_parent_ids: set[int] | None = None

        for name, val in validated_filters.items():
            if val is not None:
                serialized = serialize_field_value(val)
                rows = await attr_model.filter(
                    namespace=namespace,
                    name=name,
                    **attr_model.filter_kwargs_for_value(serialized),
                ).values_list(fk_id_field, flat=True)
                field_matches = {int(i) for i in rows}
            else:
                null_rows = await attr_model.filter(
                    namespace=namespace,
                    name=name,
                    value_type="null",
                ).values_list(fk_id_field, flat=True)
                field_matches = {int(i) for i in null_rows}

                if self._info.fields[name].default is None:
                    if all_parent_ids is None:
                        parent_rows = await self._target.parent_model.all().values_list(
                            "id", flat=True
                        )
                        all_parent_ids = {int(i) for i in parent_rows}

                    present_rows = await attr_model.filter(
                        namespace=namespace,
                        name=name,
                    ).values_list(fk_id_field, flat=True)
                    present_ids = {int(i) for i in present_rows}
                    field_matches |= all_parent_ids - present_ids

            if matched_ids is None:
                matched_ids = field_matches
            else:
                matched_ids &= field_matches

            if not matched_ids:
                return ()

        return tuple(sorted(matched_ids)) if matched_ids is not None else ()


@final
class EntityAttributeStore[T: EntityFieldSchema]:
    """Synchronous typed attribute store with `.aio` async access."""

    __slots__ = ("_aio",)

    def __init__(self, aio: AsyncEntityAttributeStore[T]) -> None:
        self._aio = aio

    @property
    def aio(self) -> AsyncEntityAttributeStore[T]:
        """Asynchronous interface for use inside `async def` handlers."""
        return self._aio

    def get(self, entity_id: int) -> T:
        """Synchronously load and validate all schema fields for `entity_id`."""
        return _run_sync(self._aio.get(entity_id), "get")

    def set(self, entity_id: int, value: T) -> None:
        """Synchronously persist all fields of `value` for `entity_id`."""
        _run_sync(self._aio.set(entity_id, value), "set")

    def update(self, entity_id: int, **changes: Any) -> T:
        """Synchronously validate and persist partial updates for `entity_id`."""
        return _run_sync(self._aio.update(entity_id, **changes), "update")

    def find_ids(self, **filters: Any) -> tuple[int, ...]:
        """Synchronously return sorted entity IDs matching `filters`."""
        return _run_sync(self._aio.find_ids(**filters), "find_ids")


@final
class AsyncSystemAttributeStore[T: SystemFieldSchema]:
    """Asynchronous typed attribute store for persistent system-level fields."""

    __slots__ = ("_info", "_schema")

    def __init__(self, info: RegisteredSchemaInfo, schema: type[T]) -> None:
        self._info = info
        self._schema = schema

    async def _upsert_fields(self, field_values: Mapping[str, Any]) -> None:
        """Persist explicit `SystemAttribute` rows in a single transaction."""
        namespace = self._info.namespace
        conn_name = SystemAttribute._meta.default_connection
        encoded: dict[str, dict[str, Any]] = {}

        for name, raw_val in field_values.items():
            reg_field = self._info.fields[name]
            validated = validate_field_value(reg_field.spec, raw_val)
            serialized = serialize_field_value(validated)
            encoded[name] = SystemAttribute.encode_value_columns(serialized)

        async with in_transaction(conn_name):
            existing_rows = await SystemAttribute.filter(
                namespace=namespace,
                name__in=tuple(encoded),
            )
            existing_by_name = {row.name: row for row in existing_rows}
            to_create: list[SystemAttribute] = []

            for name, columns in encoded.items():
                row = existing_by_name.get(name)

                if row is not None:
                    for col, col_val in columns.items():
                        setattr(row, col, col_val)

                    await row.save()
                else:
                    to_create.append(
                        SystemAttribute(
                            namespace=namespace,
                            name=name,
                            **columns,
                        )
                    )

            if to_create:
                await SystemAttribute.bulk_create(to_create)

    async def get(self) -> T:
        """Load and validate all system schema fields."""
        rows = await SystemAttribute.filter(namespace=self._info.namespace)
        raw_values = {
            row.name: row.get_value() for row in rows if row.name in self._info.fields
        }
        deserialized = deserialize_schema_values(
            self._schema,
            raw_values,
            ignore_invalid=False,
        )
        return self._schema(**deserialized)

    async def set(self, value: T) -> None:
        """Persist all fields of `value` in the system database."""
        if not isinstance(value, self._schema):
            msg = f"Expected instance of {self._schema.__name__}"
            raise TypeError(msg)

        payload = {name: getattr(value, name) for name in self._info.fields}
        await self._upsert_fields(payload)

    async def update(self, **changes: Any) -> T:
        """Validate and persist partial system field updates."""
        current = await self.get()

        if not changes:
            return current

        updated, _ = apply_schema_updates(current, changes)
        await self._upsert_fields(changes)
        return updated


@final
class SystemAttributeStore[T: SystemFieldSchema]:
    """Synchronous typed system attribute store with `.aio` async access."""

    __slots__ = ("_aio",)

    def __init__(self, aio: AsyncSystemAttributeStore[T]) -> None:
        self._aio = aio

    @property
    def aio(self) -> AsyncSystemAttributeStore[T]:
        """Asynchronous interface for use inside `async def` handlers."""
        return self._aio

    def get(self) -> T:
        """Synchronously load and validate all system schema fields."""
        return _run_sync(self._aio.get(), "get")

    def set(self, value: T) -> None:
        """Synchronously persist all fields of `value` in the system database."""
        _run_sync(self._aio.set(value), "set")

    def update(self, **changes: Any) -> T:
        """Synchronously validate and persist partial system field updates."""
        return _run_sync(self._aio.update(**changes), "update")


@final
class AttributeRegistry:
    """Thread-safe runtime registry for plugin entity and system attribute schemas."""

    __slots__ = ("_entity_schemas", "_lock", "_system_schemas")

    def __init__(self) -> None:
        """Initialize an empty attribute registry."""
        self._lock = threading.RLock()
        self._entity_schemas: dict[tuple[EntityTarget, str], RegisteredSchemaInfo] = {}
        self._system_schemas: dict[str, RegisteredSchemaInfo] = {}

    def register_entity_fields[T: EntityFieldSchema](
        self,
        target: EntityTarget,
        *,
        namespace: str,
        schema: type[T],
    ) -> type[T]:
        """Register an `EntityFieldSchema` for `target` under `namespace`."""
        if not isinstance(target, EntityTarget):
            msg = "target must be an EntityTarget member"
            raise TypeError(msg)

        valid_ns = _validate_namespace(namespace)

        if (
            not isinstance(schema, type)
            or not issubclass(schema, EntityFieldSchema)
            or schema is EntityFieldSchema
            or not is_field_schema(schema)
        ):
            msg = "schema must be a @field_schema subclass of EntityFieldSchema"
            raise TypeError(msg)

        target_spec = _ENTITY_TARGETS[target]
        compiled_fields = _build_registered_fields(
            schema,
            default_read_perm=target_spec.default_read_perm,
            default_write_perm=target_spec.default_write_perm,
            allow_unique=True,
        )
        info = RegisteredSchemaInfo(
            target=target,
            namespace=valid_ns,
            schema=schema,
            fields=compiled_fields,
        )
        key = (target, valid_ns)

        with self._lock:
            if key in self._entity_schemas:
                msg = (
                    f"Entity attributes for target '{target}' and namespace "
                    f"'{valid_ns}' are already registered"
                )
                raise RuntimeError(msg)

            self._entity_schemas[key] = info

        return schema

    def register_system_fields[T: SystemFieldSchema](
        self,
        *,
        namespace: str,
        schema: type[T],
    ) -> type[T]:
        """Register a `SystemFieldSchema` under `namespace`."""
        valid_ns = _validate_namespace(namespace)

        if (
            not isinstance(schema, type)
            or not issubclass(schema, SystemFieldSchema)
            or schema is SystemFieldSchema
            or not is_field_schema(schema)
        ):
            msg = "schema must be a @field_schema subclass of SystemFieldSchema"
            raise TypeError(msg)

        compiled_fields = _build_registered_fields(
            schema,
            default_read_perm=SystemDefaultPerms.SYSTEM_CONTROL,
            default_write_perm=SystemDefaultPerms.SYSTEM_CONTROL,
            allow_unique=False,
        )
        info = RegisteredSchemaInfo(
            target=None,
            namespace=valid_ns,
            schema=schema,
            fields=compiled_fields,
        )

        with self._lock:
            if valid_ns in self._system_schemas:
                msg = (
                    f"System attributes for namespace '{valid_ns}' "
                    "are already registered"
                )
                raise RuntimeError(msg)

            self._system_schemas[valid_ns] = info

        return schema

    def get_entity_store[T: EntityFieldSchema](
        self,
        target: EntityTarget,
        *,
        namespace: str,
        schema: type[T],
    ) -> EntityAttributeStore[T]:
        """Return a typed `EntityAttributeStore` for `(target, namespace)`."""
        with self._lock:
            info = self._entity_schemas[(target, namespace)]

        if info.schema is not schema:
            msg = (
                f"Registered schema for ({target}, {namespace!r}) is "
                f"{info.schema.__name__}, not {schema.__name__}"
            )
            raise TypeError(msg)

        return EntityAttributeStore(
            AsyncEntityAttributeStore(info, schema, _ENTITY_TARGETS[target])
        )

    def get_system_store[T: SystemFieldSchema](
        self,
        *,
        namespace: str,
        schema: type[T],
    ) -> SystemAttributeStore[T]:
        """Return a typed `SystemAttributeStore` for a registered `namespace`."""
        with self._lock:
            info = self._system_schemas[namespace]

        if info.schema is not schema:
            msg = (
                f"Registered schema for {namespace!r} is "
                f"{info.schema.__name__}, not {schema.__name__}"
            )
            raise TypeError(msg)

        return SystemAttributeStore(AsyncSystemAttributeStore(info, schema))

    def get_entity_schema(
        self, target: EntityTarget, namespace: str
    ) -> RegisteredSchemaInfo:
        """Return registered schema info for `(target, namespace)`."""
        with self._lock:
            return self._entity_schemas[(target, namespace)]

    def list_entity_schemas(
        self, target: EntityTarget
    ) -> tuple[RegisteredSchemaInfo, ...]:
        """Return all registered attribute schemas for `target`."""
        with self._lock:
            return tuple(
                info
                for (entry_target, _), info in self._entity_schemas.items()
                if entry_target is target
            )

    def get_system_schema(self, namespace: str) -> RegisteredSchemaInfo:
        """Return registered system schema info for `namespace`."""
        with self._lock:
            return self._system_schemas[namespace]

    def list_system_schemas(self) -> tuple[RegisteredSchemaInfo, ...]:
        """Return all registered system attribute schemas."""
        with self._lock:
            return tuple(self._system_schemas.values())

    def clear(self) -> None:
        """Clear all registered entity and system attribute schemas."""
        with self._lock:
            self._entity_schemas.clear()
            self._system_schemas.clear()
