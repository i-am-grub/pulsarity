"""Manage timer interface registration, lifecycle, and reading dispatch."""

import inspect
import logging
import threading
import uuid
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, final

from pulsarity._core import ctx
from pulsarity._core.fields import (
    FieldSchema,
    apply_schema_updates,
    build_schema_instance,
    has_dynamic_choices,
    is_field_schema,
    resolve_schema_choices,
    validate_schema_values,
)
from pulsarity._core.timing_interface._ui_bindings import (
    TimerBindingContext,
    TimerUIBinding,
    sync_timers_page_order,
)
from pulsarity._core.timing_interface.timer_interface import (
    _NODE_ACTION_ATTR,
    _TIMER_ACTION_ATTR,
    ActionSpec,
    ConnectionStatus,
    FullLapData,
    FullSignalData,
    NodeSettings,
    TimerConfig,
    TimerInterface,
    TimerMeta,
    TimerMode,
    TimerSettings,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pulsarity._core.fields import FieldChoice

logger = logging.getLogger(__name__)

_REQUIRED_ASYNC_METHODS = (
    "start",
    "shutdown",
    "apply_timer_settings",
    "apply_node_settings",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RegisteredTimerSpec:
    """Registered timer interface class along with its static metadata and actions."""

    cls: type[TimerInterface[Any, Any, Any]]
    """Concrete `TimerInterface` subclass registered for instantiation."""

    meta: TimerMeta
    """Static `TimerMeta` declared on `cls`."""

    timer_actions: Mapping[str, ActionSpec]
    """Read-only mapping of timer-level `@timer_action` specs keyed by UID."""

    node_actions: Mapping[str, ActionSpec]
    """Read-only mapping of per-node `@node_action` specs keyed by UID."""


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

    ui_binding: TimerUIBinding | None = None
    """Attached UI projection coordinator, or `None` during startup/rollback."""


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
            timer_identifier=self._entry.instance_id.hex,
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


def _validate_schema_type(
    schema: object, expected_base: type[FieldSchema], label: str
) -> None:
    """Ensure `schema` is a `@field_schema` subclass of `expected_base`.

    Args:
        schema: Candidate schema class from `TimerMeta`.
        expected_base: Required base marker (`TimerConfig`, `TimerSettings`, or
            `NodeSettings`).
        label: Attribute name used in error messages.

    Raises:
        TypeError: If `schema` is not a `@field_schema` subclass of
            `expected_base`.
    """
    if (
        not isinstance(schema, type)
        or not issubclass(schema, expected_base)
        or not is_field_schema(schema)
    ):
        msg = f"{label} must be a @field_schema subclass of {expected_base.__name__}"
        raise TypeError(msg)


def _collect_actions(
    interface: type[Any],
) -> tuple[Mapping[str, ActionSpec], Mapping[str, ActionSpec]]:
    """Discover and validate `@timer_action` and `@node_action` methods on `interface`.

    Args:
        interface: Concrete `TimerInterface` class being registered.

    Returns:
        Tuple of `(timer_actions, node_actions)` immutable mappings keyed by UID.

    Raises:
        TypeError: If any decorated action is not an `async def` coroutine.
        ValueError: If duplicate action UIDs exist within timer or node scope.
    """
    timer_actions: dict[str, ActionSpec] = {}
    node_actions: dict[str, ActionSpec] = {}

    for attr_name, member in inspect.getmembers_static(interface):
        t_spec = getattr(member, _TIMER_ACTION_ATTR, None)

        if isinstance(t_spec, ActionSpec):
            if not inspect.iscoroutinefunction(member):
                msg = f"Timer action '{attr_name}' must be an async method"
                raise TypeError(msg)

            if t_spec.uid in timer_actions:
                msg = f"Duplicate timer action uid '{t_spec.uid}'"
                raise ValueError(msg)

            timer_actions[t_spec.uid] = replace(t_spec, attr_name=attr_name)

        n_spec = getattr(member, _NODE_ACTION_ATTR, None)

        if isinstance(n_spec, ActionSpec):
            if not inspect.iscoroutinefunction(member):
                msg = f"Node action '{attr_name}' must be an async method"
                raise TypeError(msg)

            if n_spec.uid in node_actions:
                msg = f"Duplicate node action uid '{n_spec.uid}'"
                raise ValueError(msg)

            node_actions[n_spec.uid] = replace(n_spec, attr_name=attr_name)

    return MappingProxyType(timer_actions), MappingProxyType(node_actions)


@final
class TimerInterfaceManager:
    """Manages registered timer interfaces, active instances, and reading dispatch."""

    __slots__ = (
        "_active_by_id",
        "_loop_thread_id",
        "_ordered_timers",
        "_started",
    )

    _registered: ClassVar[dict[str, RegisteredTimerSpec]] = {}
    """Class-level registry of `RegisteredTimerSpec` keyed by `TimerMeta.uid`."""

    def __init__(self) -> None:
        self._active_by_id: dict[uuid.UUID, _ActiveTimer] = {}
        """Active timer records indexed by instance UUID."""

        self._ordered_timers: list[_ActiveTimer] = []
        """Active timer records ordered by zero-based track index."""

        self._started: bool = False
        """Whether `start()` has bound this manager to an active event loop."""

        self._loop_thread_id: int | None = None
        """Thread ID of the asyncio event loop captured in `start()`."""

    @classmethod
    def register[T: TimerInterface[Any, Any, Any]](cls, interface: type[T]) -> type[T]:
        """Register a `TimerInterface`-conforming class for instantiation.

        Can be used directly or via `@register_timer`.

        Args:
            interface: Concrete asyncio timer interface class to register.

        Returns:
            The registered `interface` class.

        Raises:
            TypeError: If `interface` is not a concrete class with valid
                `TimerMeta`, `@field_schema` types, and async methods.
            ValueError: If metadata identifiers or action UIDs are invalid.
            RuntimeError: If an interface with the same `uid` is already registered.
        """
        if not isinstance(interface, type):
            msg = "Attempted to register a non-class timer interface"
            raise TypeError(msg)

        if inspect.isabstract(interface):
            msg = "Attempted to register an abstract timing interface type"
            raise TypeError(msg)

        meta = getattr(interface, "__meta__", None)
        if not isinstance(meta, TimerMeta):
            msg = "Timer interface must define a TimerMeta '__meta__' attribute"
            raise TypeError(msg)

        if not isinstance(meta.uid, str) or not meta.uid.strip():
            msg = "TimerMeta.uid must be a non-empty string"
            raise ValueError(msg)

        if not isinstance(meta.display_name, str) or not meta.display_name.strip():
            msg = "TimerMeta.display_name must be a non-empty string"
            raise ValueError(msg)

        if meta.uid in cls._registered:
            msg = "Interface type with matching identifier already registered"
            raise RuntimeError(msg)

        _validate_schema_type(meta.config_fields, TimerConfig, "config_fields")
        _validate_schema_type(meta.timer_settings, TimerSettings, "timer_settings")
        _validate_schema_type(meta.node_settings, NodeSettings, "node_settings")

        for method_name in _REQUIRED_ASYNC_METHODS:
            member = getattr(interface, method_name, None)

            if not inspect.iscoroutinefunction(member):
                msg = f"Timer interface method '{method_name}' must be async"
                raise TypeError(msg)

        timer_actions, node_actions = _collect_actions(interface)
        cls._registered[meta.uid] = RegisteredTimerSpec(
            cls=interface,
            meta=meta,
            timer_actions=timer_actions,
            node_actions=node_actions,
        )

        return interface

    @classmethod
    def list_registered(cls) -> tuple[RegisteredTimerSpec, ...]:
        """Return all registered timer interface specifications."""
        return tuple(cls._registered.values())

    @classmethod
    def get_registered(cls, uid: str) -> RegisteredTimerSpec:
        """Return the registered specification for `uid`.

        Args:
            uid: Registered timer interface identifier.

        Returns:
            The matching `RegisteredTimerSpec`.

        Raises:
            KeyError: If no interface is registered under `uid`.
        """
        return cls._registered[uid]

    @classmethod
    def _clear_registered(cls) -> None:
        """UNIT TESTING ONLY: Clears all registered interfaces."""
        cls._registered.clear()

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
        """Instantiate, start, and register an active timer instance.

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
        if not self._started or self._loop_thread_id is None:
            msg = "Timer instance manager not started"
            raise RuntimeError(msg)

        spec = self._registered.get(uid)
        if spec is None:
            msg = f"Interface class '{uid}' is not registered"
            raise KeyError(msg)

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

        sink = _TimerSink(self, self._loop_thread_id)
        instance = spec.cls(config, sink)
        entry = _ActiveTimer(
            instance_id=instance_id,
            uid=uid,
            spec=spec,
            interface=instance,
            sink=sink,
            index=0,
            connection_status=instance.connection_status,
        )
        sink.bind(entry)

        if index is None:
            self._ordered_timers.append(entry)
        else:
            self._ordered_timers.insert(index, entry)

        self._active_by_id[instance_id] = entry
        self._reindex()

        try:
            await instance.start()
        except Exception:
            self._rollback_entry(entry)
            raise

        entry.connection_status = instance.connection_status

        try:
            is_trailing = entry.index == len(self._ordered_timers) - 1
            entry.ui_binding = await TimerUIBinding.attach(
                TimerBindingContext(
                    manager=self,
                    timer_id=entry.instance_id,
                    spec=entry.spec,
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
            await self._shutdown_interface_safely(entry)
            raise

        return instance_id

    def _rollback_entry(self, entry: _ActiveTimer) -> None:
        """Roll back a partially created timer entry and detach any UI bindings.

        Args:
            entry: Active timer record being rolled back.
        """
        if entry.ui_binding is not None:
            entry.ui_binding.detach()
            entry.ui_binding = None

        entry.sink.deactivate()
        self._active_by_id.pop(entry.instance_id, None)

        if entry in self._ordered_timers:
            self._ordered_timers.remove(entry)

        self._reindex()
        self._sync_timer_ui_order(publish=False)

    async def _shutdown_interface_safely(self, entry: _ActiveTimer) -> None:
        """Shut down `entry.interface`, logging and suppressing any exception.

        Args:
            entry: Active timer record whose interface should be shut down.
        """
        try:
            await entry.interface.shutdown()
        except Exception:
            logger.exception(
                "Error shutting down timer %s (%s)",
                entry.uid,
                entry.instance_id,
            )

    async def remove_timer(self, uuid_: uuid.UUID) -> None:
        """Decommission and shut down an active timer instance.

        Args:
            uuid_: Instance UUID of the timer to remove.

        Raises:
            KeyError: If no active timer exists for `uuid_`.
        """
        entry = self._get_active(uuid_)
        entry.sink.deactivate()

        self._active_by_id.pop(uuid_)
        self._ordered_timers.remove(entry)

        self._reindex()

        if entry.ui_binding is not None:
            entry.ui_binding.detach()
            entry.ui_binding = None

        self._sync_timer_ui_order(publish=False)

        await entry.interface.shutdown()

    def reorder_timers(self, order: Sequence[uuid.UUID]) -> None:
        """Reorder active timers and update their `timer_index` values live.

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

            if entry.ui_binding is not None:
                entry.ui_binding.sync_timer_settings(entry.interface.timer_settings)

    async def update_node_settings(
        self,
        uuid_: uuid.UUID,
        node_index: int,
        updates: Mapping[str, object],
    ) -> None:
        """Validate and apply per-node settings updates to an active timer.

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
        nodes = entry.interface.nodes

        if node_index < 0 or node_index >= len(nodes):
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
        new_settings, changed = apply_schema_updates(nodes[node_index], validated)

        if changed:
            await entry.interface.apply_node_settings(node_index, new_settings, changed)

            if entry.ui_binding is not None and node_index < len(entry.interface.nodes):
                entry.ui_binding.sync_single_node(
                    node_index, entry.interface.nodes[node_index]
                )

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
        self._started = False
        self._loop_thread_id = None

        for entry in entries:
            if entry.ui_binding is not None:
                entry.ui_binding.detach()
                entry.ui_binding = None

        for entry in entries:
            await self._shutdown_interface_safely(entry)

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
        """Sync or rebuild per-node UI bindings when hardware nodes change."""
        if entry.ui_binding is not None:
            entry.ui_binding.sync_nodes(
                lambda: entry.interface.nodes,
                lambda: entry.connection_status,
            )

    def _on_settings_changed(self, entry: _ActiveTimer) -> None:
        """Push updated timer-level settings into the live UI binding."""
        if entry.ui_binding is not None:
            entry.ui_binding.sync_timer_settings(entry.interface.timer_settings)


def register_timer[T: TimerInterface[Any, Any, Any]](
    interface_class: type[T],
) -> type[T]:
    """Decorator used for registering `TimerInterface`-conforming classes.

    Args:
        interface_class: The timer interface class to register.

    Returns:
        The registered timer interface class.
    """
    return TimerInterfaceManager.register(interface_class)
