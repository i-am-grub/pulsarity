"""Transactional system-DB persistence, restoration, and coalesced sync for timers."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, final

from tortoise.transactions import in_transaction

from pulsarity._core import ctx
from pulsarity._core.database.system.timer import (
    TimerField,
    TimerFieldScope,
    TimerInstance,
)
from pulsarity._core.fields import (
    ChoiceFieldSpec,
    FieldSchema,
    apply_schema_updates,
    deserialize_schema_values,
    get_field_specs,
    has_dynamic_choices,
    resolve_schema_choices,
    serialize_field_value,
    serialize_schema_values,
)
from pulsarity._core.fields.specs import is_choice_provider

if TYPE_CHECKING:
    import uuid
    from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence

    from pulsarity._core.fields import FieldChoice, SerializedFieldValue
    from pulsarity._core.timing_interface.registry import RegisteredTimerSpec
    from pulsarity._core.timing_interface.timer_interface import (
        NodeSettings,
        TimerConfig,
        TimerInterface,
        TimerSettings,
    )

logger = logging.getLogger(__name__)

NON_NODE_INDEX: Final[int] = -1


@dataclass(frozen=True, slots=True, kw_only=True)
class PersistedTimerRecord:
    """Immutable snapshot of a persisted timer instance and its stored fields."""

    uuid: uuid.UUID
    """Stable UUID identifying the timer instance."""
    uid: str
    """Registered `TimerMeta.uid` for the timer interface."""
    index: int
    """Persisted zero-based track order index."""
    config_values: Mapping[str, object]
    """Persisted startup `TimerConfig` field values."""
    timer_settings: Mapping[str, object]
    """Persisted timer-level `TimerSettings` field values."""
    node_settings: Mapping[int, Mapping[str, object]]
    """Persisted per-node `NodeSettings` field values keyed by `node_index`."""


@dataclass(frozen=True, slots=True, kw_only=True)
class NewTimerSnapshot:
    """Initial validated state of a newly created timer to persist."""

    instance_id: uuid.UUID
    """Assigned instance UUID."""
    uid: str
    """Registered `TimerMeta.uid`."""
    index: int
    """Zero-based track order index."""
    config: TimerConfig
    """Validated startup `TimerConfig`."""
    timer_settings: TimerSettings
    """Initial timer-level `TimerSettings`."""
    nodes: Sequence[NodeSettings]
    """Initial per-node `NodeSettings`."""


def filter_valid_choices(
    schema: type[FieldSchema],
    values: dict[str, Any],
    resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None,
) -> dict[str, Any]:
    """Drop persisted values for dynamic non-custom choice fields no longer valid."""
    if resolved_choices is None or not values:
        return values

    specs = get_field_specs(schema)
    filtered = dict(values)

    for key, val in values.items():
        if val is None:
            continue

        spec = specs.get(key)

        if (
            isinstance(spec, ChoiceFieldSpec)
            and is_choice_provider(spec.choices)
            and not spec.allow_custom
            and key in resolved_choices
        ):
            valid_values = {choice.value for choice in resolved_choices[key]}

            if val not in valid_values:
                filtered.pop(key, None)

    return filtered


async def resolve_restored_config(
    schema: type[TimerConfig],
    raw_values: Mapping[str, object],
) -> tuple[dict[str, Any], dict[str, tuple[FieldChoice[Any], ...]] | None]:
    """Deserialize and filter persisted `TimerConfig` values for restoration."""
    resolved_choices = (
        await resolve_schema_choices(schema) if has_dynamic_choices(schema) else None
    )
    deserialized = deserialize_schema_values(schema, raw_values, ignore_invalid=True)
    filtered = filter_valid_choices(schema, deserialized, resolved_choices)
    return filtered, resolved_choices


async def apply_restored_node_settings(
    spec: RegisteredTimerSpec,
    interface: TimerInterface[Any, Any, Any],
    node_index: int,
    raw_values: Mapping[str, object],
    *,
    resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
) -> bool:
    """Apply persisted `NodeSettings` to `node_index` when in range.

    Returns:
        `True` if `interface.apply_node_settings()` was invoked, `False` otherwise.
    """
    nodes = interface.nodes

    if node_index < 0 or node_index >= len(nodes):
        return False

    if resolved_choices is None and has_dynamic_choices(spec.meta.node_settings):
        resolved_choices = await resolve_schema_choices(spec.meta.node_settings)

    deserialized = deserialize_schema_values(
        spec.meta.node_settings,
        raw_values,
        ignore_invalid=True,
    )
    filtered = filter_valid_choices(
        spec.meta.node_settings,
        deserialized,
        resolved_choices,
    )
    new_settings, changed = apply_schema_updates(nodes[node_index], filtered)

    if not changed:
        return False

    await interface.apply_node_settings(node_index, new_settings, changed)
    return True


async def apply_restored_settings(
    spec: RegisteredTimerSpec,
    interface: TimerInterface[Any, Any, Any],
    record: PersistedTimerRecord,
    persistence_sync: TimerPersistenceSync,
) -> None:
    """Apply persisted timer and node settings to a newly started timer."""
    if record.timer_settings:
        timer_choices = (
            await resolve_schema_choices(spec.meta.timer_settings)
            if has_dynamic_choices(spec.meta.timer_settings)
            else None
        )
        deserialized = deserialize_schema_values(
            spec.meta.timer_settings,
            record.timer_settings,
            ignore_invalid=True,
        )
        filtered = filter_valid_choices(
            spec.meta.timer_settings,
            deserialized,
            timer_choices,
        )
        new_settings, changed = apply_schema_updates(interface.timer_settings, filtered)

        if changed:
            await interface.apply_timer_settings(new_settings, changed)

    if record.node_settings:
        node_choices = (
            await resolve_schema_choices(spec.meta.node_settings)
            if has_dynamic_choices(spec.meta.node_settings)
            else None
        )
        pending_nodes: dict[int, Mapping[str, object]] = {}

        for node_idx, raw_vals in sorted(record.node_settings.items()):
            if 0 <= node_idx < len(interface.nodes):
                await apply_restored_node_settings(
                    spec,
                    interface,
                    node_idx,
                    raw_vals,
                    resolved_choices=node_choices,
                )
            elif node_idx >= len(interface.nodes):
                pending_nodes[node_idx] = raw_vals

        if pending_nodes:
            persistence_sync.set_pending_nodes(pending_nodes)


def _build_field_rows(
    timer: TimerInstance,
    scope: TimerFieldScope,
    values: Mapping[str, object],
    *,
    node_index: int = NON_NODE_INDEX,
) -> list[TimerField]:
    """Build unsaved `TimerField` rows from serialized `values`."""
    return [
        TimerField(
            timer=timer,
            scope=scope,
            node_index=node_index,
            name=name,
            **TimerField.encode_value_columns(value),
        )
        for name, value in values.items()
    ]


def _partition_timer_fields(
    rows: Iterable[TimerField],
) -> tuple[dict[str, object], dict[str, object], dict[int, dict[str, object]]]:
    """Partition `TimerField` rows into `(config, timer, nodes)` mappings."""
    config_values: dict[str, object] = {}
    timer_settings: dict[str, object] = {}
    node_settings: dict[int, dict[str, object]] = {}

    for row in rows:
        value = row.get_value()

        if row.scope is TimerFieldScope.CONFIG:
            config_values[row.name] = value
        elif row.scope is TimerFieldScope.TIMER:
            timer_settings[row.name] = value
        elif row.node_index >= 0:
            node_settings.setdefault(row.node_index, {})[row.name] = value

    return config_values, timer_settings, node_settings


def _serialize_subset(
    schema_instance: FieldSchema,
    changed: frozenset[str] | None,
) -> dict[str, SerializedFieldValue]:
    """Serialize all fields or only `changed` fields on `schema_instance`."""
    if changed is None:
        return serialize_schema_values(schema_instance)

    return {
        name: serialize_field_value(getattr(schema_instance, name))
        for name in sorted(changed)
    }


async def _upsert_scope_fields(
    timer: TimerInstance,
    scope: TimerFieldScope,
    serialized: Mapping[str, object],
    *,
    node_index: int = NON_NODE_INDEX,
) -> None:
    """Upsert `TimerField` rows for `(timer, scope, node_index)` in a transaction."""
    if not serialized:
        return

    existing_rows = await TimerField.filter(
        timer=timer,
        scope=scope,
        node_index=node_index,
        name__in=tuple(serialized),
    )
    existing_by_name = {row.name: row for row in existing_rows}
    to_create: list[TimerField] = []

    for name, value in serialized.items():
        columns = TimerField.encode_value_columns(value)
        row = existing_by_name.get(name)

        if row is not None:
            for col, col_val in columns.items():
                setattr(row, col, col_val)

            await row.save()
        else:
            to_create.append(
                TimerField(
                    timer=timer,
                    scope=scope,
                    node_index=node_index,
                    name=name,
                    **columns,
                )
            )

    if to_create:
        await TimerField.bulk_create(to_create)


async def _sync_active_indices(ordered_ids: Sequence[uuid.UUID]) -> None:
    """Update `index` for `TimerInstance` rows matching `ordered_ids`."""
    if not ordered_ids:
        return

    order_map = {instance_id: idx for idx, instance_id in enumerate(ordered_ids)}
    rows = await TimerInstance.filter(uuid__in=ordered_ids)

    for row in rows:
        target_index = order_map.get(row.uuid)

        if target_index is not None and row.index != target_index:
            row.index = target_index
            await row.save()


async def load_persisted_timers() -> tuple[PersistedTimerRecord, ...]:
    """Load all persisted timer instances and their fields ordered by track index."""
    rows = await TimerInstance.all().order_by("index", "id").prefetch_related("fields")
    records: list[PersistedTimerRecord] = []

    for row in rows:
        config_values, timer_settings, node_settings = _partition_timer_fields(
            row.fields
        )
        frozen_nodes = MappingProxyType(
            {
                node_idx: MappingProxyType(node_vals)
                for node_idx, node_vals in node_settings.items()
            }
        )
        records.append(
            PersistedTimerRecord(
                uuid=row.uuid,
                uid=row.uid,
                index=row.index,
                config_values=MappingProxyType(config_values),
                timer_settings=MappingProxyType(timer_settings),
                node_settings=frozen_nodes,
            )
        )

    return tuple(records)


async def save_timer_instance(
    snapshot: NewTimerSnapshot,
    active_order: Sequence[uuid.UUID],
) -> None:
    """Persist a newly created timer instance and sync shifted active indices."""
    conn_name = TimerInstance._meta.default_connection
    config_serialized = serialize_schema_values(snapshot.config)
    timer_serialized = serialize_schema_values(snapshot.timer_settings)
    nodes_serialized = [serialize_schema_values(node) for node in snapshot.nodes]

    async with in_transaction(conn_name):
        timer = await TimerInstance.create(
            uuid=snapshot.instance_id,
            uid=snapshot.uid,
            index=snapshot.index,
        )
        field_rows: list[TimerField] = [
            *_build_field_rows(timer, TimerFieldScope.CONFIG, config_serialized),
            *_build_field_rows(timer, TimerFieldScope.TIMER, timer_serialized),
        ]

        for node_idx, node_values in enumerate(nodes_serialized):
            field_rows.extend(
                _build_field_rows(
                    timer,
                    TimerFieldScope.NODE,
                    node_values,
                    node_index=node_idx,
                )
            )

        if field_rows:
            await TimerField.bulk_create(field_rows)

        await _sync_active_indices(active_order)


async def delete_timer_instance(
    instance_id: uuid.UUID,
    remaining_order: Sequence[uuid.UUID],
) -> None:
    """Delete a persisted timer instance and compact remaining active indices."""
    conn_name = TimerInstance._meta.default_connection

    async with in_transaction(conn_name):
        await TimerInstance.filter(uuid=instance_id).delete()
        await _sync_active_indices(remaining_order)


async def save_timer_order(ordered_ids: Sequence[uuid.UUID]) -> None:
    """Persist updated track indices for all active timer instances."""
    conn_name = TimerInstance._meta.default_connection

    async with in_transaction(conn_name):
        await _sync_active_indices(ordered_ids)


async def save_timer_settings(
    instance_id: uuid.UUID,
    settings: TimerSettings,
    *,
    changed: frozenset[str] | None = None,
) -> None:
    """Persist timer-level `TimerSettings` for `instance_id`."""
    serialized = _serialize_subset(settings, changed)

    if not serialized:
        return

    conn_name = TimerInstance._meta.default_connection

    async with in_transaction(conn_name):
        timer = await TimerInstance.get_or_none(uuid=instance_id)

        if timer is None:
            return

        await _upsert_scope_fields(timer, TimerFieldScope.TIMER, serialized)


async def save_node_settings(
    instance_id: uuid.UUID,
    node_index: int,
    settings: NodeSettings,
    *,
    changed: frozenset[str] | None = None,
) -> None:
    """Persist per-node `NodeSettings` for `(instance_id, node_index)`."""
    serialized = _serialize_subset(settings, changed)

    if not serialized:
        return

    conn_name = TimerInstance._meta.default_connection

    async with in_transaction(conn_name):
        timer = await TimerInstance.get_or_none(uuid=instance_id)

        if timer is None:
            return

        await _upsert_scope_fields(
            timer,
            TimerFieldScope.NODE,
            serialized,
            node_index=node_index,
        )


async def save_all_nodes_settings(
    instance_id: uuid.UUID,
    nodes: Sequence[NodeSettings],
) -> None:
    """Persist all current `NodeSettings` and prune stale higher node indices.

    When `nodes` is empty (such as during a transient hardware disconnect),
    existing `NODE` rows are preserved so saved per-node baselines are not lost.
    """
    if not nodes:
        return

    nodes_serialized = [serialize_schema_values(node) for node in nodes]
    conn_name = TimerInstance._meta.default_connection

    async with in_transaction(conn_name):
        timer = await TimerInstance.get_or_none(uuid=instance_id)

        if timer is None:
            return

        for node_idx, node_values in enumerate(nodes_serialized):
            await _upsert_scope_fields(
                timer,
                TimerFieldScope.NODE,
                node_values,
                node_index=node_idx,
            )

        await TimerField.filter(
            timer=timer,
            scope=TimerFieldScope.NODE,
            node_index__gte=len(nodes_serialized),
        ).delete()


@final
class TimerPersistenceSync:
    """Coalesced per-timer background persistence for hardware-pushed updates."""

    __slots__ = (
        "_apply_pending_node",
        "_detached",
        "_instance_id",
        "_nodes_dirty",
        "_nodes_getter",
        "_pending_nodes",
        "_post_nodes_sync",
        "_settings_dirty",
        "_settings_getter",
        "_sync_task",
        "_uid",
    )

    def __init__(
        self,
        *,
        instance_id: uuid.UUID,
        uid: str,
        settings_getter: Callable[[], TimerSettings],
        nodes_getter: Callable[[], Sequence[NodeSettings]],
    ) -> None:
        self._instance_id = instance_id
        """UUID of the bound timer instance."""
        self._uid = uid
        """Registered timer type UID for diagnostic logging."""
        self._settings_getter = settings_getter
        """Zero-arg callable returning the timer's current `TimerSettings`."""
        self._nodes_getter = nodes_getter
        """Zero-arg callable returning the timer's current `NodeSettings` sequence."""
        self._apply_pending_node: (
            Callable[[int, Mapping[str, object]], Awaitable[None]] | None
        ) = None
        """Optional async callback applying restored node settings on discovery."""
        self._post_nodes_sync: Callable[[], Awaitable[None]] | None = None
        """Optional async callback invoked after node baselines are persisted."""
        self._pending_nodes: dict[int, dict[str, object]] = {}
        """Saved node settings waiting for late-discovered hardware nodes."""
        self._settings_dirty: bool = False
        """Set when hardware pushes `notify_settings_changed()`."""
        self._nodes_dirty: bool = False
        """Set when hardware pushes `notify_nodes_changed()`."""
        self._detached: bool = False
        """Set on removal/rollback/shutdown to stop further background writes."""
        self._sync_task: asyncio.Task[None] | None = None
        """Active coalesced background sync task, if running."""

    def _is_active(self) -> bool:
        """Return whether this sync coordinator is still attached."""
        return not self._detached

    def bind_pending_callback(
        self,
        callback: Callable[[int, Mapping[str, object]], Awaitable[None]],
    ) -> None:
        """Attach the callback used to push saved baselines to discovered nodes."""
        self._apply_pending_node = callback

    def bind_post_nodes_callback(
        self,
        callback: Callable[[], Awaitable[None]],
    ) -> None:
        """Attach a callback invoked after `nodes` syncs and persists."""
        self._post_nodes_sync = callback

    def set_pending_nodes(
        self,
        pending_node_settings: Mapping[int, Mapping[str, object]],
    ) -> None:
        """Store restored per-node settings awaiting late hardware discovery."""
        if self._detached:
            return

        self._pending_nodes = {
            idx: dict(vals) for idx, vals in pending_node_settings.items()
        }

    def schedule_timer_settings(self) -> None:
        """Schedule coalesced background persistence for `TimerSettings`."""
        if self._detached:
            return

        self._settings_dirty = True
        self._ensure_task()

    def schedule_nodes(self) -> None:
        """Schedule coalesced background persistence for `NodeSettings`."""
        if self._detached:
            return

        self._nodes_dirty = True
        self._ensure_task()

    def _ensure_task(self) -> None:
        """Start the coalesced background sync task if one is not already active."""
        if self._sync_task is not None and not self._sync_task.done():
            return

        task = ctx.evt_loop.create_task(self._sync_loop(), eager_start=True)

        if not task.done():
            self._sync_task = task
            ctx.background_tasks.add_pregenerated_task(task)

    async def _sync_timer_settings(self) -> None:
        """Clear `_settings_dirty` and persist current `TimerSettings`."""
        self._settings_dirty = False
        settings = self._settings_getter()
        await save_timer_settings(self._instance_id, settings)

    async def _sync_nodes(self) -> None:
        """Apply pending restored node baselines and persist current `NodeSettings`."""
        self._nodes_dirty = False
        nodes = tuple(self._nodes_getter())

        if self._pending_nodes and nodes and self._apply_pending_node is not None:
            ready_indices = [
                idx for idx in sorted(self._pending_nodes) if idx < len(nodes)
            ]

            for node_idx in ready_indices:
                raw_vals = self._pending_nodes.pop(node_idx)

                try:
                    await self._apply_pending_node(node_idx, raw_vals)
                except Exception:
                    logger.exception(
                        "Error applying pending node %d settings for timer %s (%s)",
                        node_idx,
                        self._uid,
                        self._instance_id,
                    )

            nodes = tuple(self._nodes_getter())

        if self._is_active():
            await save_all_nodes_settings(self._instance_id, nodes)

        if self._is_active() and self._post_nodes_sync is not None:
            try:
                await self._post_nodes_sync()
            except Exception:
                logger.exception(
                    "Error running post-nodes sync for timer %s (%s)",
                    self._uid,
                    self._instance_id,
                )

    async def _sync_loop(self) -> None:
        """Persist queued hardware-pushed settings until all dirty flags clear."""
        try:
            while self._is_active() and (self._settings_dirty or self._nodes_dirty):
                if self._settings_dirty:
                    await self._sync_timer_settings()

                if self._nodes_dirty:
                    await self._sync_nodes()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "Error persisting settings for timer %s (%s)",
                self._uid,
                self._instance_id,
            )
        finally:
            self._sync_task = None

    def cancel(self) -> None:
        """Detach and cancel any in-flight background persistence task."""
        self._detached = True
        self._settings_dirty = False
        self._nodes_dirty = False
        self._pending_nodes.clear()

        if self._sync_task is not None and not self._sync_task.done():
            self._sync_task.cancel()

        self._sync_task = None

    async def flush(self, *, detach: bool = False) -> None:
        """Await any in-flight background sync task, optionally detaching after."""
        task = self._sync_task

        if task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await task

        if detach:
            self._detached = True
            self._settings_dirty = False
            self._nodes_dirty = False
            self._pending_nodes.clear()
