"""Requirement-based tests for TimerInterface registration, lifecycle, and ingestion."""

import asyncio
import threading
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import FrozenInstanceError
from typing import TYPE_CHECKING, Any, ClassVar, override

import pytest
from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.database import Lap, RaceFormat, SignalHistory
from pulsarity._core.fields import (
    FieldChoice,
    bool_field,
    choice_field,
    field_schema,
    int_field,
)
from pulsarity._core.localization import LocalizationKey
from pulsarity._core.timing_interface import (
    ConnectionStatus,
    EmptyConfig,
    EmptyNodeSettings,
    EmptyTimerSettings,
    FullLapData,
    FullSignalData,
    NodeSettings,
    TimerConfig,
    TimerEmitter,
    TimerMeta,
    TimerMode,
    TimerRegistry,
    TimerSettings,
    node_action,
    register_timer,
    timer_action,
)
from pulsarity._core.utils.collections import ValueSortedDict
from pulsarity._native.rulesets.most_progress import MostProgressRuleset

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pulsarity._core.database import Slot


async def _async_port_choices() -> tuple[FieldChoice[str], ...]:
    return (
        FieldChoice("USB 0", "/dev/ttyUSB0"),
        FieldChoice("USB 1", "/dev/ttyUSB1"),
    )


@field_schema
class _FakeConfig(TimerConfig):
    port: str = choice_field(
        display_name_key=LocalizationKey("port"), choices=_async_port_choices
    )
    initial_nodes: int = int_field(
        default=0, display_name_key=LocalizationKey("initial_nodes"), min=0, max=8
    )


@field_schema
class _FakeTimerSettings(TimerSettings):
    min_lap_ms: int = int_field(
        default=3000, display_name_key=LocalizationKey("min_lap_ms"), min=0
    )
    led_enabled: bool = bool_field(
        default=True, display_name_key=LocalizationKey("led_enabled")
    )


@field_schema
class _FakeNodeSettings(NodeSettings):
    frequency: int = int_field(
        default=5800, display_name_key=LocalizationKey("frequency"), min=5300, max=5950
    )
    enter_at: int = int_field(
        default=120, display_name_key=LocalizationKey("enter_rssi"), min=0, max=255
    )


class _StructuralFakeTimer:
    """Structural Protocol-conforming fake timer (does not inherit any base)."""

    __meta__: ClassVar[TimerMeta] = TimerMeta(
        uid="fake_serial_timer",
        display_name_key=LocalizationKey("fake_serial_timer_name"),
        config_fields=_FakeConfig,
        timer_settings=_FakeTimerSettings,
        node_settings=_FakeNodeSettings,
    )

    instances: ClassVar[list[_StructuralFakeTimer]] = []

    def __init__(self, config: _FakeConfig, emitter: TimerEmitter) -> None:
        self.config = config
        self.emitter = emitter
        self._status = ConnectionStatus.DISCONNECTED
        self._timer_settings = _FakeTimerSettings()
        self._nodes = [_FakeNodeSettings() for _ in range(config.initial_nodes)]
        self.started = False
        self.shut_down = False
        self.timer_settings_calls: list[tuple[_FakeTimerSettings, frozenset[str]]] = []
        self.node_settings_calls: list[
            tuple[int, _FakeNodeSettings, frozenset[str]]
        ] = []
        self.timer_actions_called: list[str] = []
        self.node_actions_called: list[tuple[str, int]] = []
        type(self).instances.append(self)

    @property
    def connection_status(self) -> ConnectionStatus:
        return self._status

    @property
    def timer_settings(self) -> _FakeTimerSettings:
        return self._timer_settings

    @property
    def nodes(self) -> Sequence[_FakeNodeSettings]:
        return tuple(self._nodes)

    async def start(self) -> None:
        self.started = True
        self._status = ConnectionStatus.CONNECTED
        self.emitter.set_connection_status(self._status)

    async def shutdown(self) -> None:
        self.shut_down = True
        self._status = ConnectionStatus.DISCONNECTED

    async def apply_timer_settings(
        self, settings: _FakeTimerSettings, changed: frozenset[str]
    ) -> None:
        self._timer_settings = settings
        self.timer_settings_calls.append((settings, changed))

    async def apply_node_settings(
        self, node_index: int, settings: _FakeNodeSettings, changed: frozenset[str]
    ) -> None:
        self._nodes[node_index] = settings
        self.node_settings_calls.append((node_index, settings, changed))

    @timer_action(uid="calibrate", display_name_key=LocalizationKey("calibrate_all"))
    async def calibrate(self) -> None:
        self.timer_actions_called.append("calibrate")

    @node_action(uid="calibrate", display_name_key=LocalizationKey("calibrate_node"))
    async def calibrate_node(self, node_index: int) -> None:
        self.node_actions_called.append(("calibrate", node_index))

    def simulate_firmware_nodes(self, count: int) -> None:
        self._nodes = [_FakeNodeSettings() for _ in range(count)]
        self.emitter.notify_nodes_changed()

    def simulate_hardware_settings(self, min_lap_ms: int) -> None:
        self._timer_settings = _FakeTimerSettings(min_lap_ms=min_lap_ms)
        self.emitter.notify_settings_changed()


@pytest.fixture
def fake_timer_cls() -> type[_StructuralFakeTimer]:
    """Provide a fresh isolated `_StructuralFakeTimer` subclass per test."""

    class _IsolatedFakeTimer(_StructuralFakeTimer):
        __meta__ = TimerMeta(
            uid="fake_serial_timer",
            display_name_key=LocalizationKey("fake_serial_timer_name"),
            config_fields=_FakeConfig,
            timer_settings=_FakeTimerSettings,
            node_settings=_FakeNodeSettings,
        )
        instances: ClassVar[list[_StructuralFakeTimer]] = []

    return _IsolatedFakeTimer


def test_full_lap_and_signal_data_contracts() -> None:
    """FullLapData & FullSignalData are frozen, kw_only, non-tuple, and sorted."""
    raw_lap_cls: Any = FullLapData
    with pytest.raises(TypeError):
        raw_lap_cls(1000, 0, "t1", 0)

    lap = FullLapData(millis=1000, node_index=1, timer_identifier="t1", timer_index=0)
    signal = FullSignalData(
        millis=1000, node_index=1, value=0.5, timer_uid="t1", timer_index=0
    )

    assert lap.timer_mode is TimerMode.PRIMARY
    assert signal.timer_mode is TimerMode.PRIMARY
    assert (lap == (1000, 1, "t1", 0)) is False
    assert lap in {
        lap,
        FullLapData(millis=999, node_index=0, timer_identifier="x", timer_index=0),
    }
    assert signal in {
        signal,
        FullSignalData(
            millis=999, node_index=0, value=0.0, timer_uid="x", timer_index=0
        ),
    }

    with pytest.raises(TypeError):
        _ = (*lap,)  # type: ignore[misc]  # ty: ignore[not-iterable]

    with pytest.raises(TypeError):
        _ = lap < signal  # type: ignore[operator]  # ty: ignore[unsupported-operator]

    with pytest.raises(FrozenInstanceError):
        lap.millis = 2000  # type: ignore[misc]  # ty: ignore[invalid-assignment]

    # Same millis on different nodes/timers are distinct (not ==)
    lap_other_node = FullLapData(
        millis=1000, node_index=2, timer_identifier="t1", timer_index=0
    )
    assert lap != lap_other_node

    # Primary sort key is millis across differing node/timer indices
    lap_early = FullLapData(
        millis=500, node_index=9, timer_identifier="z", timer_index=3
    )
    lap_late = FullLapData(
        millis=1500, node_index=0, timer_identifier="a", timer_index=0
    )
    assert lap_late.timer_mode is TimerMode.SPLIT or lap_late.timer_index == 0
    assert sorted([lap_late, lap, lap_early]) == [lap_early, lap, lap_late]

    # Compatible with ValueSortedDict
    vsd: ValueSortedDict[int, FullLapData] = ValueSortedDict()
    vsd[1] = lap_late
    vsd[2] = lap_early
    vsd[3] = lap
    assert list(vsd.values()) == [lap_early, lap, lap_late]


@pytest.mark.parametrize(
    ("timer_index", "expected_mode"),
    [
        pytest.param(0, TimerMode.PRIMARY, id="index-zero-primary"),
        pytest.param(1, TimerMode.SPLIT, id="index-one-split"),
        pytest.param(2, TimerMode.SPLIT, id="index-two-split"),
    ],
)
def test_timer_mode_from_timer_index(
    timer_index: int, expected_mode: TimerMode
) -> None:
    """FullLapData and FullSignalData derive TimerMode from timer_index."""
    lap = FullLapData(
        millis=1000, node_index=0, timer_identifier="t1", timer_index=timer_index
    )
    signal = FullSignalData(
        millis=1000,
        node_index=0,
        value=0.7,
        timer_uid="t1",
        timer_index=timer_index,
    )
    assert lap.timer_mode is expected_mode
    assert signal.timer_mode is expected_mode


def test_register_timer_and_lookup_contracts(
    fake_timer_cls: type[_StructuralFakeTimer],
) -> None:
    """@register_timer registers structural Protocols and indexes actions."""
    returned = register_timer(fake_timer_cls)
    assert returned is fake_timer_cls

    spec = ctx.timer_registry.get("fake_serial_timer")
    assert spec.cls is fake_timer_cls
    assert spec.meta.display_name_key == LocalizationKey("fake_serial_timer_name")
    assert set(spec.timer_actions) == {"calibrate"}
    assert set(spec.node_actions) == {"calibrate"}
    assert ctx.timer_registry.list_registered() == (spec,)

    with pytest.raises(ValueError, match="non-empty string"):
        timer_action(uid=" ", display_name_key=LocalizationKey("ok"))
    with pytest.raises(TypeError, match="LocalizationKey"):
        timer_action(uid="ok", display_name_key="not_a_key")  # ty: ignore[invalid-argument-type]

    with pytest.raises(KeyError):
        ctx.timer_registry.get("missing_uid")

    with pytest.raises(RuntimeError, match="already registered"):
        ctx.timer_registry.register(fake_timer_cls)


def test_timer_registry_instances_isolate_and_clear(
    fake_timer_cls: type[_StructuralFakeTimer],
) -> None:
    """Separate TimerRegistry instances isolate registrations and clear resets them."""
    reg_a = TimerRegistry()
    reg_b = TimerRegistry()

    reg_a.register(fake_timer_cls)
    assert len(reg_a.list_registered()) == 1
    assert reg_b.list_registered() == ()
    assert ctx.timer_registry.list_registered() == ()

    reg_a.clear()
    assert reg_a.list_registered() == ()
    with pytest.raises(KeyError):
        reg_a.get("fake_serial_timer")


def test_register_timer_rejects_invalid_classes() -> None:
    """Registration rejects bad classes, meta, sync methods, and dup actions."""
    invalid_obj: Any = "not-a-class"
    with pytest.raises(TypeError, match="non-class"):
        ctx.timer_registry.register(invalid_obj)

    class _AbstractTimer(ABC):
        __meta__ = TimerMeta(uid="abs", display_name_key=LocalizationKey("abs_name"))

        @abstractmethod
        async def start(self) -> None: ...

    abs_cls: Any = _AbstractTimer
    with pytest.raises(TypeError, match="abstract"):
        ctx.timer_registry.register(abs_cls)

    class _MissingMeta:
        pass

    no_meta_cls: Any = _MissingMeta
    with pytest.raises(TypeError, match="TimerMeta"):
        ctx.timer_registry.register(no_meta_cls)

    class _EmptyUid(_StructuralFakeTimer):
        __meta__ = TimerMeta(uid="  ", display_name_key=LocalizationKey("bad_name"))

    with pytest.raises(ValueError, match="non-empty string"):
        ctx.timer_registry.register(_EmptyUid)

    class _InvalidDisplay(_StructuralFakeTimer):
        __meta__ = TimerMeta(
            uid="bad_disp",
            display_name_key="raw_string",  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        )

    with pytest.raises(TypeError, match=r"TimerMeta\.display_name_key"):
        ctx.timer_registry.register(_InvalidDisplay)

    class _InvalidDesc(_StructuralFakeTimer):
        __meta__ = TimerMeta(
            uid="bad_desc",
            display_name_key=LocalizationKey("good_name", "my_plugin"),
            description_key="raw_desc",  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        )

    with pytest.raises(TypeError, match=r"TimerMeta\.description_key"):
        ctx.timer_registry.register(_InvalidDesc)

    class _WrongSchema(_StructuralFakeTimer):
        __meta__ = TimerMeta(
            uid="bad_schema",
            display_name_key=LocalizationKey("bad_schema_name"),
            config_fields=EmptyTimerSettings,  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        )

    with pytest.raises(TypeError, match="TimerConfig"):
        ctx.timer_registry.register(_WrongSchema)

    class _SyncStart(_StructuralFakeTimer):
        __meta__ = TimerMeta(
            uid="sync_start", display_name_key=LocalizationKey("sync_name")
        )

        @override
        def start(self) -> None:  # type: ignore[override]  # ty: ignore[incompatible-method-override]
            pass

    sync_start_cls: Any = _SyncStart
    with pytest.raises(TypeError, match="must be async"):
        ctx.timer_registry.register(sync_start_cls)

    class _SyncTimerAction(_StructuralFakeTimer):
        __meta__ = TimerMeta(
            uid="sync_t_act", display_name_key=LocalizationKey("sync_t_name")
        )

        @timer_action(uid="sync_act", display_name_key=LocalizationKey("sync"))  # type: ignore[type-var]  # ty: ignore[invalid-argument-type]
        def do_sync(self) -> None:
            pass

    with pytest.raises(TypeError, match="must be an async method"):
        ctx.timer_registry.register(_SyncTimerAction)

    class _SyncNodeAction(_StructuralFakeTimer):
        __meta__ = TimerMeta(
            uid="sync_n_act", display_name_key=LocalizationKey("sync_n_name")
        )

        @node_action(uid="sync_act", display_name_key=LocalizationKey("sync"))  # type: ignore[type-var]  # ty: ignore[invalid-argument-type]
        def do_sync(self, node_index: int) -> None:
            pass

    with pytest.raises(TypeError, match="must be an async method"):
        ctx.timer_registry.register(_SyncNodeAction)

    class _DupTimerAction(_StructuralFakeTimer):
        __meta__ = TimerMeta(
            uid="dup_t_act", display_name_key=LocalizationKey("dup_t_name")
        )

        @timer_action(uid="dup", display_name_key=LocalizationKey("one"))
        async def act_one(self) -> None:
            pass

        @timer_action(uid="dup", display_name_key=LocalizationKey("two"))
        async def act_two(self) -> None:
            pass

    with pytest.raises(ValueError, match="Duplicate timer action uid"):
        ctx.timer_registry.register(_DupTimerAction)

    class _DupNodeAction(_StructuralFakeTimer):
        __meta__ = TimerMeta(
            uid="dup_n_act", display_name_key=LocalizationKey("dup_n_name")
        )

        @node_action(uid="dup", display_name_key=LocalizationKey("one"))
        async def n_one(self, node_index: int) -> None:
            pass

        @node_action(uid="dup", display_name_key=LocalizationKey("two"))
        async def n_two(self, node_index: int) -> None:
            pass

    with pytest.raises(ValueError, match="Duplicate node action uid"):
        ctx.timer_registry.register(_DupNodeAction)


@pytest.mark.usefixtures("database_init")
async def test_manager_lifecycle_guards_and_create_validation(
    fake_timer_cls: type[_StructuralFakeTimer],
) -> None:
    """Manager enforces start/shutdown state, valid UIDs/UUIDs, and config checks."""
    register_timer(fake_timer_cls)

    with pytest.raises(RuntimeError, match="not started"):
        await ctx.timer_manager.create_timer(
            "fake_serial_timer", {"port": "/dev/ttyUSB0"}
        )

    with pytest.raises(RuntimeError, match="not started"):
        await ctx.timer_manager.shutdown()

    ctx.timer_manager.start()
    try:
        with pytest.raises(RuntimeError, match="already started"):
            ctx.timer_manager.start()

        with pytest.raises(KeyError, match="unregistered"):
            await ctx.timer_manager.create_timer("unregistered")

        with pytest.raises(ValueError, match="not a valid choice"):
            await ctx.timer_manager.create_timer(
                "fake_serial_timer", {"port": "/dev/ttyUSB9"}
            )

        with pytest.raises(ValueError, match="out of range"):
            await ctx.timer_manager.create_timer(
                "fake_serial_timer", {"port": "/dev/ttyUSB0"}, index=1
            )

        fixed_id = uuid.uuid4()
        created_id = await ctx.timer_manager.create_timer(
            "fake_serial_timer",
            {"port": "/dev/ttyUSB0"},
            uuid_=fixed_id,
        )
        assert created_id == fixed_id

        with pytest.raises(RuntimeError, match="already allocated uuid"):
            await ctx.timer_manager.create_timer(
                "fake_serial_timer",
                {"port": "/dev/ttyUSB1"},
                uuid_=fixed_id,
            )
    finally:
        await ctx.timer_manager.shutdown()


@pytest.mark.usefixtures("database_init")
async def test_create_timer_rollback_and_isolated_shutdown(
    fake_timer_cls: type[_StructuralFakeTimer],
) -> None:
    """Startup failures roll back cleanly and shutdown isolates failing drivers."""

    class _FailingStartTimer(_StructuralFakeTimer):
        __meta__ = TimerMeta(
            uid="fail_start",
            display_name_key=LocalizationKey("fail_start_name"),
            config_fields=_FakeConfig,
        )

        @override
        async def start(self) -> None:
            msg = "hardware offline"
            raise OSError(msg)

    class _FailingShutdownTimer:
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="fail_shutdown",
            display_name_key=LocalizationKey("fail_shutdown_name"),
        )

        def __init__(self, config: EmptyConfig, emitter: TimerEmitter) -> None:
            self.config = config
            self.emitter = emitter
            self.shut_down = False

        @property
        def connection_status(self) -> ConnectionStatus:
            return ConnectionStatus.CONNECTED

        @property
        def timer_settings(self) -> EmptyTimerSettings:
            return EmptyTimerSettings()

        @property
        def nodes(self) -> Sequence[EmptyNodeSettings]:
            return ()

        async def start(self) -> None:
            pass

        async def shutdown(self) -> None:
            self.shut_down = True
            msg = "port hung"
            raise OSError(msg)

        async def apply_timer_settings(
            self, settings: EmptyTimerSettings, changed: frozenset[str]
        ) -> None:
            pass

        async def apply_node_settings(
            self, node_index: int, settings: EmptyNodeSettings, changed: frozenset[str]
        ) -> None:
            pass

    register_timer(fake_timer_cls)
    register_timer(_FailingStartTimer)
    register_timer(_FailingShutdownTimer)

    ctx.timer_manager.start()
    try:
        with pytest.raises(OSError, match="hardware offline"):
            await ctx.timer_manager.create_timer("fail_start", {"port": "/dev/ttyUSB0"})
        assert ctx.timer_manager.list_active() == ()

        id1 = await ctx.timer_manager.create_timer("fail_shutdown")
        id2 = await ctx.timer_manager.create_timer(
            "fake_serial_timer", {"port": "/dev/ttyUSB0"}
        )
        assert [info.instance_id for info in ctx.timer_manager.list_active()] == [
            id1,
            id2,
        ]
    finally:
        await ctx.timer_manager.shutdown()

    # Second timer still shut down despite first timer's shutdown() raising
    assert fake_timer_cls.instances[-1].shut_down is True


@pytest.mark.usefixtures("database_init")
async def test_remove_and_reorder_maintain_contiguous_indices(
    fake_timer_cls: type[_StructuralFakeTimer],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Removing or reordering timers updates timer_index and TimerMode live."""
    register_timer(fake_timer_cls)
    laps: list[FullLapData] = []
    monkeypatch.setattr(
        ctx.race_manager,
        "status_aware_lap_record",
        lambda _slot, record: laps.append(record),
    )

    ctx.timer_manager.start()
    try:
        id_a = await ctx.timer_manager.create_timer(
            "fake_serial_timer", {"port": "/dev/ttyUSB0"}
        )
        id_b = await ctx.timer_manager.create_timer(
            "fake_serial_timer", {"port": "/dev/ttyUSB1"}
        )
        id_c = await ctx.timer_manager.create_timer(
            "fake_serial_timer", {"port": "/dev/ttyUSB0"}, index=0
        )
        assert [i.instance_id for i in ctx.timer_manager.list_active()] == [
            id_c,
            id_a,
            id_b,
        ]
        await ctx.timer_manager.remove_timer(id_c)
        timer_a, timer_b = fake_timer_cls.instances[-3], fake_timer_cls.instances[-2]

        timer_a.emitter.emit_lap(millis=100, node_index=0)
        timer_b.emitter.emit_lap(millis=200, node_index=0)
        assert [(lap.timer_index, lap.timer_mode) for lap in laps] == [
            (0, TimerMode.PRIMARY),
            (1, TimerMode.SPLIT),
        ]

        # Reorder live without restarting timers
        await ctx.timer_manager.reorder_timers([id_b, id_a])
        laps.clear()
        timer_a.emitter.emit_lap(millis=300, node_index=0)
        timer_b.emitter.emit_lap(millis=400, node_index=0)
        assert [(lap.timer_index, lap.timer_mode) for lap in laps] == [
            (1, TimerMode.SPLIT),
            (0, TimerMode.PRIMARY),
        ]

        with pytest.raises(ValueError, match="exactly once"):
            await ctx.timer_manager.reorder_timers([id_a, id_a])

        # Remove primary (id_b); id_a is promoted to index 0 (PRIMARY)
        await ctx.timer_manager.remove_timer(id_b)
        assert timer_b.shut_down is True
        assert [
            (i.instance_id, i.index, i.timer_mode)
            for i in ctx.timer_manager.list_active()
        ] == [(id_a, 0, TimerMode.PRIMARY)]

        # Late emissions from removed timer are dropped silently
        laps.clear()
        timer_b.emitter.emit_lap(millis=500, node_index=0)
        timer_b.emitter.emit_signal(millis=500, node_index=0, value=0.9)
        timer_b.emitter.set_connection_status(ConnectionStatus.ERROR)
        timer_b.emitter.notify_nodes_changed()
        timer_b.emitter.notify_settings_changed()
        assert laps == []

        # Active timer now emits as PRIMARY
        timer_a.emitter.emit_lap(millis=600, node_index=0)
        assert [(lap.timer_index, lap.timer_mode) for lap in laps] == [
            (0, TimerMode.PRIMARY)
        ]

        with pytest.raises(KeyError):
            await ctx.timer_manager.remove_timer(id_b)
    finally:
        await ctx.timer_manager.shutdown()


@pytest.mark.usefixtures("database_init")
async def test_per_instance_nodes_settings_actions_and_notifications(
    fake_timer_cls: type[_StructuralFakeTimer],
) -> None:
    """Instances track firmware node counts, settings diffs, actions, and hooks."""
    register_timer(fake_timer_cls)
    ctx.timer_manager.start()
    try:
        id_a = await ctx.timer_manager.create_timer(
            "fake_serial_timer", {"port": "/dev/ttyUSB0", "initial_nodes": 0}
        )
        id_b = await ctx.timer_manager.create_timer(
            "fake_serial_timer", {"port": "/dev/ttyUSB1", "initial_nodes": 8}
        )
        timer_a, timer_b = fake_timer_cls.instances[-2:]

        # Disconnected/empty timer rejects node settings/actions out of range
        with pytest.raises(IndexError):
            await ctx.timer_manager.update_node_settings(id_a, 0, {"frequency": 5740})
        with pytest.raises(IndexError):
            await ctx.timer_manager.run_node_action(id_a, 0, "calibrate")

        # Firmware reports 4 nodes on timer_a while timer_b has 8
        timer_a.simulate_firmware_nodes(4)
        active = ctx.timer_manager.list_active()
        assert [(info.instance_id, info.node_count) for info in active] == [
            (id_a, 4),
            (id_b, 8),
        ]

        # Timer-level settings: no-op skipped, real change forwarded with diff
        await ctx.timer_manager.update_timer_settings(id_a, {"min_lap_ms": 3000})
        assert timer_a.timer_settings_calls == []

        await ctx.timer_manager.update_timer_settings(id_a, {"min_lap_ms": 2500})
        assert len(timer_a.timer_settings_calls) == 1
        assert timer_a.timer_settings_calls[0][0].min_lap_ms == 2500
        assert timer_a.timer_settings_calls[0][1] == frozenset({"min_lap_ms"})

        # Per-node settings on distinct per-instance node counts
        await ctx.timer_manager.update_node_settings(id_a, 3, {"frequency": 5800})
        assert timer_a.node_settings_calls == []

        await ctx.timer_manager.update_node_settings(id_a, 3, {"frequency": 5740})
        await ctx.timer_manager.update_node_settings(id_b, 7, {"enter_at": 150})
        assert timer_a.node_settings_calls[-1][0] == 3
        assert timer_a.node_settings_calls[-1][1].frequency == 5740
        assert timer_a.node_settings_calls[-1][2] == frozenset({"frequency"})
        assert timer_b.node_settings_calls[-1][0] == 7
        assert timer_b.node_settings_calls[-1][1].enter_at == 150

        # Same action uid works independently across timer vs. node scopes
        await ctx.timer_manager.run_timer_action(id_a, "calibrate")
        await ctx.timer_manager.run_node_action(id_a, 2, "calibrate")
        assert timer_a.timer_actions_called == ["calibrate"]
        assert timer_a.node_actions_called == [("calibrate", 2)]

        # Connection status & hardware-pushed settings notifications
        bad_status: Any = "connected"
        with pytest.raises(TypeError, match="ConnectionStatus"):
            timer_a.emitter.set_connection_status(bad_status)

        timer_a.emitter.set_connection_status(ConnectionStatus.RECONNECTING)
        assert (
            ctx.timer_manager.list_active()[0].connection_status
            is ConnectionStatus.RECONNECTING
        )
        timer_a.simulate_hardware_settings(1800)
        assert timer_a.timer_settings.min_lap_ms == 1800
    finally:
        await ctx.timer_manager.shutdown()


@pytest.mark.usefixtures("database_init")
async def test_emitter_enforces_event_loop_thread_boundary(
    fake_timer_cls: type[_StructuralFakeTimer],
) -> None:
    """Calling TimerEmitter off the event loop raises; marshaling succeeds."""
    register_timer(fake_timer_cls)
    ctx.timer_manager.start()
    try:
        await ctx.timer_manager.create_timer(
            "fake_serial_timer", {"port": "/dev/ttyUSB0"}
        )
        timer = fake_timer_cls.instances[-1]
        errors: list[Exception] = []
        loop = asyncio.get_running_loop()
        marshaled = asyncio.Event()

        def _off_loop_worker() -> None:
            for call in (
                lambda: timer.emitter.emit_lap(millis=100, node_index=0),
                lambda: timer.emitter.emit_signal(millis=100, node_index=0, value=0.5),
                lambda: timer.emitter.set_connection_status(ConnectionStatus.ERROR),
                timer.emitter.notify_nodes_changed,
                timer.emitter.notify_settings_changed,
            ):
                try:
                    call()
                except RuntimeError as exc:
                    errors.append(exc)

            def _on_loop() -> None:
                timer.emitter.set_connection_status(ConnectionStatus.CONNECTED)
                marshaled.set()

            loop.call_soon_threadsafe(_on_loop)

        worker = threading.Thread(target=_off_loop_worker)
        worker.start()
        worker.join(timeout=2.0)
        await asyncio.wait_for(marshaled.wait(), timeout=2.0)

        assert len(errors) == 5
        assert (
            ctx.timer_manager.list_active()[0].connection_status
            is ConnectionStatus.CONNECTED
        )
    finally:
        await ctx.timer_manager.shutdown()


async def test_vertical_slice_timer_ingestion_through_race_manager(
    fake_timer_cls: type[_StructuralFakeTimer],
    basic_slot: Slot,
) -> None:
    """End-to-end: registered timer -> RaceManager -> SQLite Lap & SignalHistory."""
    ctx.ruleset_registry.register(MostProgressRuleset)
    race_format = await RaceFormat.create(
        name="timer-slice",
        stage_time_sec=0,
        random_stage_delay=0,
        unlimited_time=True,
        race_time_sec=10,
        overtime_sec=0,
        ruleset_id="most_progress",
    )
    await race_format.fetch_related("ruleset_fields")

    register_timer(fake_timer_cls)
    ctx.timer_manager.start()
    try:
        await ctx.timer_manager.create_timer(
            "fake_serial_timer", {"port": "/dev/ttyUSB0"}
        )
        timer = fake_timer_cls.instances[-1]

        # Signals while READY do not crash and are not persisted to RaceManager
        timer.emitter.emit_signal(millis=50, node_index=basic_slot.index, value=0.2)

        await ctx.race_manager.load_heat((await basic_slot.heat).id)

        started = asyncio.Event()

        async def _on_start(_data: object) -> None:
            started.set()

        ctx.event_broker.register_event_callback(_on_start, EventID.EVENT_RACE_START)
        ctx.race_manager.schedule_race(
            race_format, assigned_start=time.monotonic() + 0.01
        )
        await asyncio.wait_for(started.wait(), timeout=2.0)

        timer.emitter.emit_lap(millis=1500, node_index=basic_slot.index)
        timer.emitter.emit_signal(millis=1500, node_index=basic_slot.index, value=0.75)

        ctx.race_manager.stop_race()
        await ctx.race_manager.save_race_data()
    finally:
        await ctx.timer_manager.shutdown()

    saved_laps = await Lap.all()
    assert len(saved_laps) == 1
    assert saved_laps[0].millis == 1500
    assert saved_laps[0].timer_index == 0

    saved_signals = await SignalHistory.all()
    assert len(saved_signals) == 1
    assert saved_signals[0].timer_index == 0
    assert saved_signals[0].timer_uid == "fake_serial_timer"
    assert list(saved_signals[0].history.millis) == [1500]
    assert list(saved_signals[0].history.value) == pytest.approx([0.75])
