"""Manage active timer interface lifecycle, indexing, and reading dispatch."""

import logging
import threading
import uuid
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Any, NamedTuple, final

from pulsarity._core import ctx
from pulsarity._core.fields import (
    apply_schema_updates,
    build_schema_instance,
    has_dynamic_choices,
    resolve_schema_choices,
    validate_schema_values,
)
from pulsarity._core.timing_interface._overlays import (
    HeatOverlaySnapshot,
    ResolvedNodeOverlay,
    delete_pilot_overrides,
    delete_slot_overrides,
    load_heat_overlay_snapshot,
    merge_hardware_baseline,
    resolve_effective_node_settings,
    resolve_node_overlay,
    set_pilot_overrides,
    set_slot_overrides,
)
from pulsarity._core.timing_interface._persistence import (
    NewTimerSnapshot,
    PersistedTimerRecord,
    TimerPersistenceSync,
    apply_restored_node_settings,
    apply_restored_settings,
    delete_timer_instance,
    load_persisted_timers,
    resolve_restored_config,
    save_node_settings,
    save_timer_instance,
    save_timer_order,
    save_timer_settings,
)
from pulsarity._core.timing_interface._ui_bindings import (
    TimerBindingContext,
    TimerUIBinding,
    sync_timers_page_order,
)
from pulsarity._core.timing_interface.timer_interface import (
    ConnectionStatus,
    FullLapData,
    FullSignalData,
    TimerInterface,
    TimerMode,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from pulsarity._core.fields import FieldChoice
    from pulsarity._core.timing_interface.registry import RegisteredTimerSpec
    from pulsarity._core.timing_interface.timer_interface import (
        NodeSettings,
        TimerConfig,
    )

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class ActiveTimerInfo:
    """Snapshot of an active timer instance managed by `TimerInterfaceManager`."""

    instance_id: uuid.UUID
    """Unique UUID identifying the active timer instance."""
    uid: str
    """Registered timer type identifier (`TimerMeta.uid`)."""
    index: int
    """Zero-based track index (`0` is `PRIMARY`, `>= 1` is `SPLIT`)."""
    timer_mode: TimerMode
    """Effective `TimerMode` derived from `index`."""
    connection_status: ConnectionStatus
    """Most recently reported hardware connection status."""
    node_count: int
    """Current number of hardware nodes exposed by the timer."""


@dataclass(slots=True)
class _ActiveTimer:
    """Internal runtime record for an instantiated timer."""

    instance_id: uuid.UUID
    """Unique UUID identifying this active timer instance."""
    uid: str
    """Registered timer type identifier (`TimerMeta.uid`)."""
    spec: RegisteredTimerSpec
    """Registered class, metadata, and action specs for this timer."""
    interface: TimerInterface[Any, Any, Any]
    """Live `TimerInterface` instance."""
    sink: _TimerSink
    """Per-instance emitter sink bound to `interface`."""
    index: int
    """Current zero-based track index kept updated on reorder/removal."""
    connection_status: ConnectionStatus
    """Latest hardware `ConnectionStatus` pushed through `sink`."""
    persistence_sync: TimerPersistenceSync
    """Coalesced background persistence coordinator for hardware-pushed updates."""
    baselines: list[NodeSettings] = field(default_factory=list)
    """Authoritative `system.db` baseline `NodeSettings` per node index."""
    active_overlays: dict[int, ResolvedNodeOverlay] = field(default_factory=dict)
    """Active `event.db` overlays keyed by `node_index`."""
    applying_overlay: bool = False
    """Re-entrancy guard set while pushing effective settings to hardware."""
    ui_binding: TimerUIBinding | None = None
    """Attached UI projection coordinator, or `None` during startup/rollback."""
    restoring: bool = False
    """True while applying persisted settings during startup restoration."""


class _PreparedTimer(NamedTuple):
    """Validated startup inputs for instantiating a timer."""

    spec: RegisteredTimerSpec
    """Registered timer specification."""
    instance_id: uuid.UUID
    """Assigned UUID for the timer instance."""
    config: TimerConfig
    """Validated startup `TimerConfig`."""
    loop_thread_id: int
    """Thread ID of the active event loop."""


@final
class _TimerSink:
    """Per-instance `TimerEmitter` bound to a single `_ActiveTimer`."""

    __slots__ = ("_active", "_entry", "_loop_thread_id", "_manager")

    def __init__(
        self,
        manager: TimerInterfaceManager,
        loop_thread_id: int,
    ) -> None:
        self._manager = manager
        """Owning `TimerInterfaceManager` receiving emitted events."""
        self._loop_thread_id = loop_thread_id
        """Thread ID of the asyncio event loop that started `manager`."""
        self._entry: _ActiveTimer | None = None
        """Bound `_ActiveTimer` record set immediately after sink construction."""
        self._active = True
        """Cleared by `deactivate()` to ignore late emissions after teardown."""

    def bind(self, entry: _ActiveTimer) -> None:
        """Bind this sink to its `_ActiveTimer` record."""
        self._entry = entry

    def deactivate(self) -> None:
        """Stop accepting emissions after decommissioning or startup rollback."""
        self._active = False

    def _check_thread(self) -> None:
        """Verify that emitter calls occur on the manager's event loop thread.

        Raises:
            RuntimeError: If called from a thread other than `_loop_thread_id`.
        """
        if threading.get_ident() != self._loop_thread_id:
            msg = "TimerEmitter methods must be called on the asyncio event loop thread"
            raise RuntimeError(msg)

    def emit_lap(self, *, millis: int, node_index: int) -> None:
        """Emit a race-relative lap crossing timestamp for `node_index`."""
        self._check_thread()

        if not self._active or self._entry is None:
            return

        record = FullLapData(
            millis=millis,
            node_index=node_index,
            timer_identifier=self._entry.instance_id.hex,
            timer_index=self._entry.index,
        )
        self._manager._on_lap(record)

    def emit_signal(self, *, millis: int, node_index: int, value: float) -> None:
        """Emit a signal sample for `node_index`."""
        self._check_thread()

        if not self._active or self._entry is None:
            return

        record = FullSignalData(
            millis=millis,
            node_index=node_index,
            value=value,
            timer_uid=self._entry.uid,
            timer_index=self._entry.index,
        )
        self._manager._on_signal(record)

    def set_connection_status(self, status: ConnectionStatus) -> None:
        """Report a hardware connection status change."""
        self._check_thread()

        if not isinstance(status, ConnectionStatus):
            msg = "status must be a ConnectionStatus member"
            raise TypeError(msg)

        if not self._active or self._entry is None:
            return

        self._entry.connection_status = status
        self._manager._on_connection_status_changed(self._entry)

    def notify_nodes_changed(self) -> None:
        """Notify the manager that `timer.nodes` was updated by hardware."""
        self._check_thread()

        if not self._active or self._entry is None:
            return

        self._manager._on_nodes_changed(self._entry)

    def notify_settings_changed(self) -> None:
        """Notify the manager that `timer.timer_settings` changed on hardware."""
        self._check_thread()

        if not self._active or self._entry is None:
            return

        self._manager._on_settings_changed(self._entry)


@final
class TimerInterfaceManager:
    """Manages active timer instances, track indexing, and reading dispatch."""

    __slots__ = (
        "_active_by_id",
        "_active_heat",
        "_loop_thread_id",
        "_ordered_timers",
        "_started",
    )

    def __init__(self) -> None:
        self._active_by_id: dict[uuid.UUID, _ActiveTimer] = {}
        """Active timer records indexed by instance UUID."""
        self._ordered_timers: list[_ActiveTimer] = []
        """Active timer records ordered by zero-based track index."""
        self._active_heat: HeatOverlaySnapshot | None = None
        """Currently loaded heat overlay snapshot, or `None` when unloaded."""
        self._started: bool = False
        """Whether `start()` has bound this manager to an active event loop."""
        self._loop_thread_id: int | None = None
        """Thread ID of the asyncio event loop captured in `start()`."""

    def start(self) -> None:
        """Mark the manager as started on the active asyncio event loop thread."""
        if self._started:
            msg = "Timer instance manager already started"
            raise RuntimeError(msg)

        self._started = True
        self._loop_thread_id = threading.get_ident()

    def _reindex(self) -> None:
        """Recompute zero-based `index` values across `_ordered_timers`."""
        for idx, entry in enumerate(self._ordered_timers):
            entry.index = idx

    def _get_active(self, uuid_: uuid.UUID) -> _ActiveTimer:
        """Look up an active timer record by `uuid_`.

        Args:
            uuid_: Instance UUID of the active timer.

        Returns:
            The matching `_ActiveTimer` entry.

        Raises:
            KeyError: If no active timer exists for `uuid_`.
        """
        entry = self._active_by_id.get(uuid_)

        if entry is None:
            msg = f"Timer instance '{uuid_}' is not active"
            raise KeyError(msg)

        return entry

    async def create_timer(
        self,
        uid: str,
        config_values: Mapping[str, object] | None = None,
        *,
        uuid_: uuid.UUID | None = None,
        index: int | None = None,
        resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
    ) -> uuid.UUID:
        """Instantiate, start, persist, and register an active timer instance.

        Args:
            uid: Registered timer interface identifier.
            config_values: Configuration values matching `meta.config_fields`.
            uuid_: Optional explicit instance UUID (generates UUIDv7 if omitted).
            index: Optional zero-based insertion index (`0` is `PRIMARY`).
            resolved_choices: Optional pre-resolved dynamic choices for
                `meta.config_fields` when already resolved by the caller.

        Returns:
            The UUID assigned to the created timer instance.

        Raises:
            RuntimeError: If the manager is not started or `uuid_` is already active.
            KeyError: If `uid` is not registered.
            ValueError: If `index` or `config_values` are invalid.
            TypeError: If any config value has an incompatible type.
        """
        prepared = await self._prepare_timer_config(
            uid,
            config_values,
            uuid_=uuid_,
            index=index,
            resolved_choices=resolved_choices,
        )
        return await self._activate_timer(prepared, index=index)

    async def restore_timers(self) -> None:
        """Restore persisted timers, config, and baseline settings from the system DB.

        Missing plugin UIDs or failed timer activations are logged and skipped
        without deleting their database records.
        """
        if not self._started or self._loop_thread_id is None:
            msg = "Timer instance manager not started"
            raise RuntimeError(msg)

        records = await load_persisted_timers()

        for record in records:
            await self._restore_timer(record)

    async def _restore_timer(self, record: PersistedTimerRecord) -> None:
        """Restore a single persisted timer record, isolating failures."""
        try:
            spec = ctx.timer_registry.get(record.uid)
        except KeyError:
            logger.warning(
                "Skipping persisted timer %s (%s): interface uid is not registered",
                record.uid,
                record.uuid,
            )
            return

        try:
            config_values, resolved_choices = await resolve_restored_config(
                spec.meta.config_fields, record.config_values
            )
            prepared = await self._prepare_timer_config(
                record.uid,
                config_values,
                uuid_=record.uuid,
                index=None,
                resolved_choices=resolved_choices,
            )
            await self._activate_timer(prepared, restore_record=record)
        except Exception:
            logger.exception(
                "Failed to restore persisted timer %s (%s)",
                record.uid,
                record.uuid,
            )

    async def _prepare_timer_config(
        self,
        uid: str,
        config_values: Mapping[str, object] | None,
        *,
        uuid_: uuid.UUID | None,
        index: int | None,
        resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None,
    ) -> _PreparedTimer:
        """Validate manager state, registration, index, and `TimerConfig`."""
        if not self._started or self._loop_thread_id is None:
            msg = "Timer instance manager not started"
            raise RuntimeError(msg)

        try:
            spec = ctx.timer_registry.get(uid)
        except KeyError as exc:
            msg = f"Interface class '{uid}' is not registered"
            raise KeyError(msg) from exc

        instance_id = uuid.uuid7() if uuid_ is None else uuid_

        if instance_id in self._active_by_id:
            msg = "Attempted to register with an already allocated uuid"
            raise RuntimeError(msg)

        if index is not None and (index < 0 or index > len(self._ordered_timers)):
            msg = f"Timer index {index} out of range"
            raise ValueError(msg)

        raw_config = config_values if config_values is not None else {}

        if resolved_choices is None and has_dynamic_choices(spec.meta.config_fields):
            resolved_choices = await resolve_schema_choices(spec.meta.config_fields)

        validated = validate_schema_values(
            spec.meta.config_fields,
            raw_config,
            resolved_choices=resolved_choices,
        )
        config = build_schema_instance(spec.meta.config_fields, validated)
        return _PreparedTimer(
            spec=spec,
            instance_id=instance_id,
            config=config,
            loop_thread_id=self._loop_thread_id,
        )

    def _register_entry(
        self,
        prepared: _PreparedTimer,
        *,
        index: int | None,
        restoring: bool,
    ) -> _ActiveTimer:
        """Instantiate the timer, wire its sink/sync, and insert into registries."""
        spec, instance_id, config, loop_thread_id = prepared
        uid = spec.meta.uid

        sink = _TimerSink(self, loop_thread_id)
        instance = spec.cls(config, sink)
        baselines = list(instance.nodes)
        persistence_sync = TimerPersistenceSync(
            instance_id=instance_id,
            uid=uid,
            settings_getter=lambda: instance.timer_settings,
            nodes_getter=lambda: baselines,
        )
        entry = _ActiveTimer(
            instance_id=instance_id,
            uid=uid,
            spec=spec,
            interface=instance,
            sink=sink,
            index=0,
            connection_status=instance.connection_status,
            persistence_sync=persistence_sync,
            baselines=baselines,
            restoring=restoring,
        )
        persistence_sync.bind_pending_callback(
            partial(self._apply_pending_node_settings, entry)
        )
        persistence_sync.bind_post_nodes_callback(
            partial(self._sync_entry_overlays, entry)
        )
        sink.bind(entry)

        if index is None:
            self._ordered_timers.append(entry)
        else:
            self._ordered_timers.insert(index, entry)

        self._active_by_id[instance_id] = entry
        self._reindex()
        return entry

    async def _start_and_sync_entry(
        self,
        entry: _ActiveTimer,
        config: TimerConfig,
        restore_record: PersistedTimerRecord | None,
    ) -> None:
        """Start `entry.interface` and persist or restore its settings."""
        try:
            await entry.interface.start()
        except Exception:
            self._rollback_entry(entry)
            raise

        entry.connection_status = entry.interface.connection_status

        try:
            if restore_record is None:
                entry.baselines[:] = entry.interface.nodes
                await save_timer_instance(
                    NewTimerSnapshot(
                        instance_id=entry.instance_id,
                        uid=entry.uid,
                        index=entry.index,
                        config=config,
                        timer_settings=entry.interface.timer_settings,
                        nodes=entry.baselines,
                    ),
                    tuple(t.instance_id for t in self._ordered_timers),
                )
            else:
                await apply_restored_settings(
                    entry.spec,
                    entry.interface,
                    restore_record,
                    entry.persistence_sync,
                )
                entry.baselines[:] = entry.interface.nodes
        except Exception:
            self._rollback_entry(entry)
            await self._shutdown_interface_safely(entry)
            raise

    async def _activate_timer(
        self,
        prepared: _PreparedTimer,
        *,
        index: int | None = None,
        restore_record: PersistedTimerRecord | None = None,
    ) -> uuid.UUID:
        """Instantiate, start, persist or restore, and bind a timer."""
        persist = restore_record is None
        entry = self._register_entry(prepared, index=index, restoring=not persist)
        await self._start_and_sync_entry(entry, prepared.config, restore_record)
        await self._attach_timer_ui(entry, delete_on_failure=persist)
        entry.restoring = False

        if self._active_heat is not None:
            await self._apply_snapshot_to_entry(entry, self._active_heat)

        return entry.instance_id

    async def _attach_timer_ui(
        self,
        entry: _ActiveTimer,
        *,
        delete_on_failure: bool,
    ) -> None:
        """Attach `TimerUIBinding` for `entry`, rolling back cleanly on failure."""
        try:
            is_trailing = entry.index == len(self._ordered_timers) - 1
            entry.ui_binding = await TimerUIBinding.attach(
                TimerBindingContext(
                    manager=self,
                    timer_id=entry.instance_id,
                    spec=entry.spec,
                    nodes=entry.baselines,
                ),
                entry.interface,
                index=entry.index,
                status_getter=lambda: entry.connection_status,
                publish_mapping=is_trailing,
            )

            if not is_trailing:
                self._sync_timer_ui_order(publish=True)
        except Exception:
            self._rollback_entry(entry)

            if delete_on_failure:
                await self._delete_timer_safely(entry)

            await self._shutdown_interface_safely(entry)
            raise

    async def _apply_pending_node_settings(
        self,
        entry: _ActiveTimer,
        node_index: int,
        raw_values: Mapping[str, object],
    ) -> None:
        """Push saved `NodeSettings` to a newly discovered node and sync its UI."""
        applied = await apply_restored_node_settings(
            entry.spec,
            entry.interface,
            node_index,
            raw_values,
        )

        if applied and node_index < len(entry.interface.nodes):
            if node_index < len(entry.baselines):
                entry.baselines[node_index] = entry.interface.nodes[node_index]

            if entry.ui_binding is not None and node_index < len(entry.baselines):
                entry.ui_binding.sync_single_node(
                    node_index, entry.baselines[node_index]
                )

    def _rollback_entry(self, entry: _ActiveTimer) -> None:
        """Roll back a partially created timer entry and detach any UI bindings."""
        entry.persistence_sync.cancel()

        if entry.ui_binding is not None:
            entry.ui_binding.detach()
            entry.ui_binding = None

        entry.sink.deactivate()
        self._active_by_id.pop(entry.instance_id, None)

        if entry in self._ordered_timers:
            self._ordered_timers.remove(entry)

        self._reindex()
        self._sync_timer_ui_order(publish=False)

    async def _delete_timer_safely(self, entry: _ActiveTimer) -> None:
        """Delete a persisted timer record during rollback, suppressing exceptions."""
        try:
            await delete_timer_instance(
                entry.instance_id,
                tuple(t.instance_id for t in self._ordered_timers),
            )
        except Exception:
            logger.exception(
                "Error deleting rolled-back timer %s (%s)",
                entry.uid,
                entry.instance_id,
            )

    async def _shutdown_interface_safely(self, entry: _ActiveTimer) -> None:
        """Shut down `entry.interface`, logging and suppressing any exception."""
        try:
            await entry.interface.shutdown()
        except Exception:
            logger.exception(
                "Error shutting down timer %s (%s)",
                entry.uid,
                entry.instance_id,
            )

    async def remove_timer(self, uuid_: uuid.UUID) -> None:
        """Decommission, delete from the system DB, and shut down an active timer.

        Args:
            uuid_: Instance UUID of the timer to remove.

        Raises:
            KeyError: If no active timer exists for `uuid_`.
        """
        entry = self._get_active(uuid_)
        entry.persistence_sync.cancel()
        entry.sink.deactivate()

        self._active_by_id.pop(uuid_)
        self._ordered_timers.remove(entry)

        self._reindex()

        if entry.ui_binding is not None:
            entry.ui_binding.detach()
            entry.ui_binding = None

        self._sync_timer_ui_order(publish=False)
        await delete_timer_instance(
            uuid_, tuple(t.instance_id for t in self._ordered_timers)
        )

        await entry.interface.shutdown()

    async def reorder_timers(self, order: Sequence[uuid.UUID]) -> None:
        """Reorder active timers, persist track indices, and update UI order.

        Args:
            order: Complete permutation of active timer UUIDs.

        Raises:
            ValueError: If `order` omits active timers, adds unknown UUIDs, or
                contains duplicates.
        """
        if len(order) != len(self._ordered_timers) or set(order) != set(
            self._active_by_id
        ):
            msg = "Timer reorder sequence must contain each active UUID exactly once"
            raise ValueError(msg)

        await save_timer_order(order)
        self._ordered_timers = [self._active_by_id[item] for item in order]
        self._reindex()
        self._sync_timer_ui_order(publish=True)

    def list_active(self) -> tuple[ActiveTimerInfo, ...]:
        """Return ordered snapshots of all active timer instances."""
        return tuple(
            ActiveTimerInfo(
                instance_id=entry.instance_id,
                uid=entry.uid,
                index=entry.index,
                timer_mode=(TimerMode.SPLIT if entry.index else TimerMode.PRIMARY),
                connection_status=entry.connection_status,
                node_count=len(entry.interface.nodes),
            )
            for entry in self._ordered_timers
        )

    async def update_timer_settings(
        self, uuid_: uuid.UUID, updates: Mapping[str, object]
    ) -> None:
        """Validate and apply timer-level settings updates to an active timer.

        Args:
            uuid_: Target timer instance UUID.
            updates: Mapping of setting names to new values.

        Raises:
            KeyError: If `uuid_` is not active.
            ValueError: If any field name or value violates schema constraints.
            TypeError: If any value has an incompatible type.
        """
        entry = self._get_active(uuid_)
        resolved_choices = (
            await resolve_schema_choices(entry.spec.meta.timer_settings)
            if has_dynamic_choices(entry.spec.meta.timer_settings)
            else None
        )
        validated = validate_schema_values(
            entry.spec.meta.timer_settings,
            updates,
            resolved_choices=resolved_choices,
        )
        new_settings, changed = apply_schema_updates(
            entry.interface.timer_settings, validated
        )

        if changed:
            await entry.interface.apply_timer_settings(new_settings, changed)
            await save_timer_settings(entry.instance_id, entry.interface.timer_settings)

            if entry.ui_binding is not None:
                entry.ui_binding.sync_timer_settings(entry.interface.timer_settings)

    async def update_node_settings(
        self,
        uuid_: uuid.UUID,
        node_index: int,
        updates: Mapping[str, object],
    ) -> None:
        """Validate and apply baseline per-node settings updates to an active timer.

        Updates the `system.db` baseline and Timers UI, and pushes any non-overlaid
        changes to hardware while keeping active overlays layered on top.

        Args:
            uuid_: Target timer instance UUID.
            node_index: Zero-based node index on the target timer.
            updates: Mapping of setting names to new values.

        Raises:
            KeyError: If `uuid_` is not active.
            IndexError: If `node_index` is outside `0 <= node_index < len(nodes)`.
            ValueError: If any field name or value violates schema constraints.
            TypeError: If any value has an incompatible type.
        """
        entry = self._get_active(uuid_)

        if node_index < 0 or node_index >= len(entry.baselines):
            msg = f"Node index {node_index} out of range"
            raise IndexError(msg)

        resolved_choices = (
            await resolve_schema_choices(entry.spec.meta.node_settings)
            if has_dynamic_choices(entry.spec.meta.node_settings)
            else None
        )
        validated = validate_schema_values(
            entry.spec.meta.node_settings,
            updates,
            resolved_choices=resolved_choices,
        )
        new_baseline, changed = apply_schema_updates(
            entry.baselines[node_index], validated
        )

        if changed:
            overlay = entry.active_overlays.get(node_index)
            effective, _ = resolve_effective_node_settings(new_baseline, overlay)
            await self._push_node_settings(entry, node_index, effective)

            if node_index < len(entry.interface.nodes):
                overlaid_fields = (
                    overlay.overlaid_fields if overlay is not None else frozenset()
                )
                entry.baselines[node_index] = merge_hardware_baseline(
                    new_baseline,
                    entry.interface.nodes[node_index],
                    overlaid_fields,
                )
                await save_node_settings(
                    entry.instance_id, node_index, entry.baselines[node_index]
                )

                if entry.ui_binding is not None:
                    entry.ui_binding.sync_single_node(
                        node_index, entry.baselines[node_index]
                    )

    async def _push_node_settings(
        self,
        entry: _ActiveTimer,
        node_index: int,
        target: NodeSettings,
    ) -> None:
        """Push `target` to hardware `node_index` if any field differs."""
        hw_nodes = entry.interface.nodes

        if node_index >= len(hw_nodes):
            return

        current_hw = hw_nodes[node_index]
        diff = frozenset(
            name
            for name in entry.spec.node_field_options
            if getattr(target, name) != getattr(current_hw, name)
        )

        if not diff:
            return

        entry.applying_overlay = True
        try:
            await entry.interface.apply_node_settings(node_index, target, diff)
        finally:
            entry.applying_overlay = False

    async def _apply_snapshot_to_entry(
        self,
        entry: _ActiveTimer,
        snapshot: HeatOverlaySnapshot,
        resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
    ) -> None:
        """Apply `snapshot` overlays (or revert unslotted nodes) on `entry`."""
        if not entry.baselines:
            return

        if resolved_choices is None and has_dynamic_choices(
            entry.spec.meta.node_settings
        ):
            resolved_choices = await resolve_schema_choices(
                entry.spec.meta.node_settings
            )

        for node_index in range(len(entry.baselines)):
            binding = snapshot.slots_by_node.get(node_index)

            if binding is None:
                entry.active_overlays.pop(node_index, None)
                await self._push_node_settings(
                    entry, node_index, entry.baselines[node_index]
                )
            else:
                overlay = resolve_node_overlay(
                    spec=entry.spec,
                    timer_uuid=entry.instance_id,
                    binding=binding,
                    snapshot=snapshot,
                    resolved_choices=resolved_choices,
                )

                if overlay.overlaid_fields:
                    entry.active_overlays[node_index] = overlay
                else:
                    entry.active_overlays.pop(node_index, None)

                effective, _ = resolve_effective_node_settings(
                    entry.baselines[node_index], overlay
                )
                await self._push_node_settings(entry, node_index, effective)

    async def _sync_entry_overlays(self, entry: _ActiveTimer) -> None:
        """Re-apply active heat overlays after late-discovered node syncs."""
        if self._active_heat is None:
            return

        await self._apply_snapshot_to_entry(entry, self._active_heat)

    async def apply_heat_overlays(self, heat_id: int) -> Mapping[int, int]:
        """Load `heat_id` overlays and push effective `NodeSettings` to active timers.

        Returns:
            Immutable mapping from `node_index` to `Slot.id` for `heat_id`.

        Raises:
            LookupError: If no `Heat` exists with `heat_id`.
        """
        snapshot = await load_heat_overlay_snapshot(heat_id)
        self._active_heat = snapshot
        choices_cache: dict[str, Mapping[str, Sequence[FieldChoice[Any]]] | None] = {}

        for entry in tuple(self._ordered_timers):
            if entry.uid not in choices_cache:
                choices_cache[entry.uid] = (
                    await resolve_schema_choices(entry.spec.meta.node_settings)
                    if has_dynamic_choices(entry.spec.meta.node_settings)
                    else None
                )

            await self._apply_snapshot_to_entry(
                entry, snapshot, choices_cache[entry.uid]
            )

        return snapshot.slot_id_by_node()

    async def clear_heat_overlays(self) -> None:
        """Clear active overlays and revert all overlaid hardware nodes to baseline."""
        self._active_heat = None

        for entry in tuple(self._ordered_timers):
            overlaid_indices = sorted(entry.active_overlays)
            entry.active_overlays.clear()

            for node_index in overlaid_indices:
                if node_index < len(entry.baselines):
                    await self._push_node_settings(
                        entry, node_index, entry.baselines[node_index]
                    )

    async def _refresh_active_heat_for_timer(
        self,
        timer_uid: str,
        timer_uuid: uuid.UUID | None,
    ) -> None:
        """Reload `_active_heat` and push updated overlays to matching timers."""
        if self._active_heat is None:
            return

        snapshot = await load_heat_overlay_snapshot(self._active_heat.heat_id)
        self._active_heat = snapshot

        for entry in tuple(self._ordered_timers):
            if entry.uid != timer_uid:
                continue

            if timer_uuid is not None and entry.instance_id != timer_uuid:
                continue

            await self._apply_snapshot_to_entry(entry, snapshot)

    async def set_pilot_node_overrides(
        self,
        pilot_id: int,
        timer_uid: str,
        updates: Mapping[str, object],
        *,
        timer_uuid: uuid.UUID | None = None,
        node_index: int | None = None,
    ) -> None:
        """Persist pilot overrides to `event.db` and live-push if pilot is loaded."""
        await set_pilot_overrides(
            pilot_id,
            timer_uid,
            updates,
            timer_uuid=timer_uuid,
            node_index=node_index,
        )

        if self._active_heat is not None and any(
            b.pilot_id == pilot_id for b in self._active_heat.slots_by_node.values()
        ):
            await self._refresh_active_heat_for_timer(timer_uid, timer_uuid)

    async def delete_pilot_node_overrides(
        self,
        pilot_id: int,
        timer_uid: str,
        field_names: Iterable[str] | None = None,
        *,
        timer_uuid: uuid.UUID | None = None,
        node_index: int | None = None,
    ) -> int:
        """Delete pilot overrides from `event.db` and live-push if pilot is loaded."""
        deleted = await delete_pilot_overrides(
            pilot_id,
            timer_uid,
            field_names,
            timer_uuid=timer_uuid,
            node_index=node_index,
        )

        if (
            deleted
            and self._active_heat is not None
            and any(
                b.pilot_id == pilot_id for b in self._active_heat.slots_by_node.values()
            )
        ):
            await self._refresh_active_heat_for_timer(timer_uid, timer_uuid)

        return deleted

    async def set_slot_node_overrides(
        self,
        slot_id: int,
        timer_uid: str,
        updates: Mapping[str, object],
        *,
        timer_uuid: uuid.UUID | None = None,
    ) -> None:
        """Persist slot overrides to `event.db` and live-push if slot is loaded."""
        await set_slot_overrides(
            slot_id,
            timer_uid,
            updates,
            timer_uuid=timer_uuid,
        )

        if self._active_heat is not None and any(
            b.slot_id == slot_id for b in self._active_heat.slots_by_node.values()
        ):
            await self._refresh_active_heat_for_timer(timer_uid, timer_uuid)

    async def delete_slot_node_overrides(
        self,
        slot_id: int,
        timer_uid: str,
        field_names: Iterable[str] | None = None,
        *,
        timer_uuid: uuid.UUID | None = None,
    ) -> int:
        """Delete slot overrides from `event.db` and live-push if slot is loaded."""
        deleted = await delete_slot_overrides(
            slot_id,
            timer_uid,
            field_names,
            timer_uuid=timer_uuid,
        )

        if (
            deleted
            and self._active_heat is not None
            and any(
                b.slot_id == slot_id for b in self._active_heat.slots_by_node.values()
            )
        ):
            await self._refresh_active_heat_for_timer(timer_uid, timer_uuid)

        return deleted

    async def run_timer_action(self, uuid_: uuid.UUID, action_uid: str) -> None:
        """Invoke a registered timer-level action on an active timer.

        Args:
            uuid_: Target timer instance UUID.
            action_uid: Identifier of the `@timer_action` method.

        Raises:
            KeyError: If `uuid_` is not active or `action_uid` is not defined.
        """
        entry = self._get_active(uuid_)
        action_spec = entry.spec.timer_actions[action_uid]
        await getattr(entry.interface, action_spec.attr_name)()

    async def run_node_action(
        self, uuid_: uuid.UUID, node_index: int, action_uid: str
    ) -> None:
        """Invoke a registered per-node action on an active timer.

        Args:
            uuid_: Target timer instance UUID.
            node_index: Zero-based node index on the target timer.
            action_uid: Identifier of the `@node_action` method.

        Raises:
            KeyError: If `uuid_` is not active or `action_uid` is not defined.
            IndexError: If `node_index` is outside `0 <= node_index < len(nodes)`.
        """
        entry = self._get_active(uuid_)

        if node_index < 0 or node_index >= len(entry.interface.nodes):
            msg = f"Node index {node_index} out of range"
            raise IndexError(msg)

        action_spec = entry.spec.node_actions[action_uid]
        await getattr(entry.interface, action_spec.attr_name)(node_index)

    async def shutdown(self) -> None:
        """Shut down all active timers, isolating exceptions per timer."""
        if not self._started:
            msg = "Timer instance manager not started"
            raise RuntimeError(msg)

        entries = tuple(self._ordered_timers)

        for entry in entries:
            entry.sink.deactivate()

        self._active_by_id.clear()
        self._ordered_timers.clear()
        self._active_heat = None
        self._started = False
        self._loop_thread_id = None

        for entry in entries:
            if entry.ui_binding is not None:
                entry.ui_binding.detach()
                entry.ui_binding = None

        for entry in entries:
            await entry.persistence_sync.flush(detach=True)

        for entry in entries:
            await self._shutdown_interface_safely(entry)

    async def wait_for_persistence(self) -> None:
        """Await any in-flight background persistence tasks across active timers."""
        for entry in tuple(self._ordered_timers):
            await entry.persistence_sync.flush(detach=False)

    def _sync_timer_ui_order(self, *, publish: bool) -> None:
        """Refresh timer `#N` labels and optionally publish updated page order."""
        bindings: list[TimerUIBinding] = []

        for entry in self._ordered_timers:
            if entry.ui_binding is not None:
                entry.ui_binding.update_index_label(entry.index)
                bindings.append(entry.ui_binding)

        if publish:
            sync_timers_page_order(bindings, publish=True)

    def _on_lap(self, record: FullLapData) -> None:
        """Forward an emitted lap crossing `record` to `ctx.race_manager`."""
        ctx.race_manager.status_aware_lap_record(record.node_index, record)

    def _on_signal(self, record: FullSignalData) -> None:
        """Forward an emitted signal `record` to `ctx.race_manager`."""
        ctx.race_manager.status_aware_signal_record(record)

    def _on_connection_status_changed(self, entry: _ActiveTimer) -> None:
        """Disable or re-enable timer and node UI controls on status change."""
        if entry.ui_binding is not None:
            entry.ui_binding.sync_connection_status(entry.connection_status)

    def _on_nodes_changed(self, entry: _ActiveTimer) -> None:
        """Merge non-overlaid hardware changes into baselines, sync UI, and persist."""
        if entry.applying_overlay:
            return

        hw_nodes = tuple(entry.interface.nodes)
        old_len = len(entry.baselines)
        new_len = len(hw_nodes)
        merged: list[NodeSettings] = [
            merge_hardware_baseline(
                entry.baselines[idx],
                hw_nodes[idx],
                entry.active_overlays[idx].overlaid_fields
                if idx in entry.active_overlays
                else frozenset(),
            )
            for idx in range(min(old_len, new_len))
        ]

        if new_len > old_len:
            merged.extend(hw_nodes[old_len:])
        elif new_len < old_len:
            for stale_idx in [idx for idx in entry.active_overlays if idx >= new_len]:
                entry.active_overlays.pop(stale_idx, None)

        entry.baselines[:] = merged

        if entry.ui_binding is not None:
            entry.ui_binding.sync_nodes(
                lambda: entry.baselines,
                lambda: entry.connection_status,
            )

        if not entry.restoring:
            entry.persistence_sync.schedule_nodes()

    def _on_settings_changed(self, entry: _ActiveTimer) -> None:
        """Push updated timer-level settings to UI and schedule persistence."""
        if entry.ui_binding is not None:
            entry.ui_binding.sync_timer_settings(entry.interface.timer_settings)

        if not entry.restoring:
            entry.persistence_sync.schedule_timer_settings()
