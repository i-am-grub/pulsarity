"""Unit and vertical-slice tests for system-DB timer persistence and restoration."""

from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar, override

import pytest
from pulsarity._core import ctx
from pulsarity._core._protobuf import http_pb2
from pulsarity._core._protobuf.ui_pb2 import UIValueUpdateRequest
from pulsarity._core.database import TimerField, TimerFieldScope, TimerInstance
from pulsarity._core.fields import (
    FieldChoice,
    bool_field,
    choice_field,
    enum_field,
    field_schema,
    int_field,
    str_field,
)
from pulsarity._core.localization import LocalizationKey
from pulsarity._core.permission import SystemPerms
from pulsarity._core.timing_interface import (
    ConnectionStatus,
    NodeSettings,
    TimerConfig,
    TimerEmitter,
    TimerMeta,
    TimerMode,
    TimerSettings,
    register_timer,
)
from pulsarity._core.timing_interface._persistence import (
    save_all_nodes_settings,
    save_node_settings,
    save_timer_settings,
)
from pulsarity._core.timing_interface._ui_bindings import TIMERS_PAGE_NAME
from pulsarity._core.user_interface.value_field import UIValueField
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._native.timers.sinusoidal_timer import SinusoidalMockTimer

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

    from httpx2 import AsyncClient

pytestmark = pytest.mark.usefixtures("database_init")

_PROTO_HEADERS = {"Content-Type": "application/x-protobuf"}


class _ProtocolMode(StrEnum):
    FAST = "fast"
    LONG_RANGE = "long_range"


async def _port_choices() -> tuple[FieldChoice[str], ...]:
    return (
        FieldChoice("Port 0", "/dev/ttyUSB0"),
        FieldChoice("Port 1", "/dev/ttyUSB1"),
    )


@field_schema
class _PersistentConfig(TimerConfig):
    port: str = choice_field(
        default="/dev/ttyUSB0",
        display_name_key=LocalizationKey("port"),
        choices=_port_choices,
    )
    initial_nodes: int = int_field(
        default=2,
        display_name_key=LocalizationKey("initial_nodes"),
        min=0,
        max=8,
    )
    label: str = str_field(
        default="default",
        display_name_key=LocalizationKey("label"),
        max_length=32,
    )


@field_schema
class _PersistentTimerSettings(TimerSettings):
    min_lap_ms: int = int_field(
        default=3000,
        display_name_key=LocalizationKey("min_lap_ms"),
        min=0,
    )
    protocol: _ProtocolMode = enum_field(
        default=_ProtocolMode.FAST,
        display_name_key=LocalizationKey("protocol"),
    )
    led_enabled: bool = bool_field(
        default=True,
        display_name_key=LocalizationKey("led_enabled"),
    )


@field_schema
class _PersistentNodeSettings(NodeSettings):
    frequency: int = int_field(
        default=5800,
        display_name_key=LocalizationKey("frequency"),
        min=5300,
        max=5950,
    )
    enter_at: int = int_field(
        default=120,
        display_name_key=LocalizationKey("enter_at"),
        min=0,
        max=255,
    )


class _PersistentFakeTimer:
    """Protocol-conforming fake timer tracking instantiation and settings calls."""

    __meta__: ClassVar[TimerMeta] = TimerMeta(
        uid="persistent_fake_timer",
        display_name_key=LocalizationKey("persistent_fake_timer_name"),
        config_fields=_PersistentConfig,
        timer_settings=_PersistentTimerSettings,
        node_settings=_PersistentNodeSettings,
    )

    instances: ClassVar[list[_PersistentFakeTimer]] = []

    def __init__(self, config: _PersistentConfig, emitter: TimerEmitter) -> None:
        self.config = config
        self.emitter = emitter
        self._status = ConnectionStatus.CONNECTED
        self._timer_settings = _PersistentTimerSettings()
        self._nodes = [_PersistentNodeSettings() for _ in range(config.initial_nodes)]
        self.timer_settings_calls: list[
            tuple[_PersistentTimerSettings, frozenset[str]]
        ] = []
        self.node_settings_calls: list[
            tuple[int, _PersistentNodeSettings, frozenset[str]]
        ] = []
        type(self).instances.append(self)

    @property
    def connection_status(self) -> ConnectionStatus:
        return self._status

    @property
    def timer_settings(self) -> _PersistentTimerSettings:
        return self._timer_settings

    @property
    def nodes(self) -> Sequence[_PersistentNodeSettings]:
        return tuple(self._nodes)

    async def start(self) -> None:
        self._status = ConnectionStatus.CONNECTED

    async def shutdown(self) -> None:
        self._status = ConnectionStatus.DISCONNECTED

    async def apply_timer_settings(
        self,
        settings: _PersistentTimerSettings,
        changed: frozenset[str],
    ) -> None:
        self._timer_settings = settings
        self.timer_settings_calls.append((settings, changed))

    async def apply_node_settings(
        self,
        node_index: int,
        settings: _PersistentNodeSettings,
        changed: frozenset[str],
    ) -> None:
        self._nodes[node_index] = settings
        self.node_settings_calls.append((node_index, settings, changed))

    def hardware_push_timer_settings(self, settings: _PersistentTimerSettings) -> None:
        self._timer_settings = settings
        self.emitter.notify_settings_changed()

    def hardware_replace_nodes(self, nodes: Sequence[_PersistentNodeSettings]) -> None:
        self._nodes = list(nodes)
        self.emitter.notify_nodes_changed()


@contextmanager
def _with_permissions(scopes: set[str]) -> Generator[None]:
    resolved = ctx.permission_registry.resolve_scopes(scopes)
    token = ctx.user_permissions_ctx.set(resolved)
    try:
        yield
    finally:
        ctx.user_permissions_ctx.reset(token)


async def test_full_round_trip_persistence_and_startup_restoration() -> None:
    """Timers, order, config, timer settings, node settings, and UI survive restart."""
    _PersistentFakeTimer.instances.clear()
    register_timer(_PersistentFakeTimer)
    register_timer(SinusoidalMockTimer)

    ctx.timer_manager.start()
    try:
        id_fake = await ctx.timer_manager.create_timer(
            "persistent_fake_timer",
            {"port": "/dev/ttyUSB1", "initial_nodes": 3, "label": "Track A"},
        )
        id_sine = await ctx.timer_manager.create_timer(
            "mock_sinusoidal",
            {"node_count": 2, "sample_rate_hz": 20.0},
        )

        await ctx.timer_manager.update_timer_settings(
            id_fake,
            {
                "min_lap_ms": 4500,
                "protocol": _ProtocolMode.LONG_RANGE,
                "led_enabled": False,
            },
        )
        await ctx.timer_manager.update_node_settings(
            id_fake, 0, {"frequency": 5658, "enter_at": 140}
        )
        await ctx.timer_manager.update_node_settings(id_fake, 2, {"frequency": 5917})
        await ctx.timer_manager.update_timer_settings(id_sine, {"frequency_hz": 1.5})
        await ctx.timer_manager.update_node_settings(
            id_sine, 1, {"amplitude": 180.0, "phase_deg": 90.0}
        )

        # Reorder so SinusoidalMockTimer becomes index 0 (PRIMARY)
        await ctx.timer_manager.reorder_timers([id_sine, id_fake])
    finally:
        await ctx.timer_manager.shutdown()

    assert ctx.timer_manager.list_active() == ()
    _PersistentFakeTimer.instances.clear()

    # Simulate server restart
    ctx.timer_manager.start()
    try:
        await ctx.timer_manager.restore_timers()

        active = ctx.timer_manager.list_active()
        assert [(a.instance_id, a.uid, a.index, a.timer_mode) for a in active] == [
            (id_sine, "mock_sinusoidal", 0, TimerMode.PRIMARY),
            (id_fake, "persistent_fake_timer", 1, TimerMode.SPLIT),
        ]

        restored_fake = _PersistentFakeTimer.instances[0]
        assert restored_fake.config == _PersistentConfig(
            port="/dev/ttyUSB1",
            initial_nodes=3,
            label="Track A",
        )
        assert restored_fake.timer_settings == _PersistentTimerSettings(
            min_lap_ms=4500,
            protocol=_ProtocolMode.LONG_RANGE,
            led_enabled=False,
        )
        assert restored_fake.nodes[0] == _PersistentNodeSettings(
            frequency=5658, enter_at=140
        )
        assert restored_fake.nodes[1] == _PersistentNodeSettings(
            frequency=5800, enter_at=120
        )
        assert restored_fake.nodes[2] == _PersistentNodeSettings(
            frequency=5917, enter_at=120
        )

        # Verify UI projection reflects restored settings and track order
        with _with_permissions({SystemPerms.TIMERS_READ}):
            root_ids = list(
                ctx.ui_registry.mappings_to_message()
                .mapping[TIMERS_PAGE_NAME]
                .element_ids
            )
        assert len(root_ids) == 2
        fake_tree = ctx.ui_registry.get_tree(root_ids[1])
        assert fake_tree is not None
        value_fields = {
            elem.label: elem for elem in fake_tree if isinstance(elem, UIValueField)
        }
        assert value_fields[LocalizationKey("min_lap_ms")].value == 4500
        assert value_fields[LocalizationKey("led_enabled")].value is False
    finally:
        await ctx.timer_manager.shutdown()


async def test_remove_timer_cascades_fields_and_compacts_indices() -> None:
    """Removing a timer deletes its DB rows, compacts indices, and stays gone."""
    _PersistentFakeTimer.instances.clear()
    register_timer(_PersistentFakeTimer)

    ctx.timer_manager.start()
    try:
        id_a = await ctx.timer_manager.create_timer(
            "persistent_fake_timer", {"initial_nodes": 1}
        )
        id_b = await ctx.timer_manager.create_timer(
            "persistent_fake_timer", {"initial_nodes": 1}
        )
        await ctx.timer_manager.remove_timer(id_a)

        remaining_rows = await TimerInstance.all().order_by("index")
        assert [(r.uuid, r.index) for r in remaining_rows] == [(id_b, 0)]
        assert await TimerField.filter(timer__uuid=id_a).count() == 0
    finally:
        await ctx.timer_manager.shutdown()

    ctx.timer_manager.start()
    try:
        await ctx.timer_manager.restore_timers()
        active = ctx.timer_manager.list_active()
        assert [(a.instance_id, a.index) for a in active] == [(id_b, 0)]
    finally:
        await ctx.timer_manager.shutdown()


async def test_hardware_pushed_updates_persist_and_preserve_disconnect_nodes() -> None:
    """Hardware-pushed settings/nodes persist in background and survive 0-node drops."""
    _PersistentFakeTimer.instances.clear()
    register_timer(_PersistentFakeTimer)

    ctx.timer_manager.start()
    try:
        timer_id = await ctx.timer_manager.create_timer(
            "persistent_fake_timer", {"initial_nodes": 3}
        )
        driver = _PersistentFakeTimer.instances[0]

        # Coalesced rapid hardware pushes
        driver.hardware_push_timer_settings(
            _PersistentTimerSettings(min_lap_ms=1111, led_enabled=False)
        )
        driver.hardware_push_timer_settings(
            _PersistentTimerSettings(min_lap_ms=2222, led_enabled=False)
        )
        driver.hardware_replace_nodes(
            [
                _PersistentNodeSettings(frequency=5658, enter_at=110),
                _PersistentNodeSettings(frequency=5740, enter_at=130),
            ]
        )
        await ctx.timer_manager.wait_for_persistence()

        # Stale node 2 should be pruned when active node count shrank from 3 to 2
        node_indices = sorted(
            set(
                await TimerField.filter(
                    timer__uuid=timer_id,
                    scope=TimerFieldScope.NODE,
                ).values_list("node_index", flat=True)
            )
        )
        assert node_indices == [0, 1]

        # Transient disconnect reports 0 nodes -> saved node rows must be preserved
        driver.hardware_replace_nodes([])
        await ctx.timer_manager.wait_for_persistence()

        preserved_indices = sorted(
            set(
                await TimerField.filter(
                    timer__uuid=timer_id,
                    scope=TimerFieldScope.NODE,
                ).values_list("node_index", flat=True)
            )
        )
        assert preserved_indices == [0, 1]
    finally:
        await ctx.timer_manager.shutdown()

    # Restart and verify the hardware-pushed values were restored
    _PersistentFakeTimer.instances.clear()
    ctx.timer_manager.start()
    try:
        await ctx.timer_manager.restore_timers()
        restored = _PersistentFakeTimer.instances[0]
        assert restored.timer_settings.min_lap_ms == 2222
        assert restored.timer_settings.led_enabled is False
        assert restored.nodes[0].frequency == 5658
        assert restored.nodes[1].frequency == 5740
    finally:
        await ctx.timer_manager.shutdown()


async def test_late_discovered_nodes_receive_saved_baseline_on_restore() -> None:
    """Saved node baselines are pushed to nodes discovered after restore_timers()."""
    _PersistentFakeTimer.instances.clear()
    register_timer(_PersistentFakeTimer)

    ctx.timer_manager.start()
    try:
        timer_id = await ctx.timer_manager.create_timer(
            "persistent_fake_timer", {"initial_nodes": 2}
        )
        await ctx.timer_manager.update_node_settings(
            timer_id, 0, {"frequency": 5658, "enter_at": 150}
        )
        await ctx.timer_manager.update_node_settings(
            timer_id, 1, {"frequency": 5917, "enter_at": 180}
        )
    finally:
        await ctx.timer_manager.shutdown()

    # Simulate restart where hardware starts disconnected with 0 nodes
    class _ZeroStartTimer(_PersistentFakeTimer):
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="persistent_fake_timer",
            display_name_key=LocalizationKey("persistent_fake_timer_name"),
            config_fields=_PersistentConfig,
            timer_settings=_PersistentTimerSettings,
            node_settings=_PersistentNodeSettings,
        )

        def __init__(self, config: _PersistentConfig, emitter: TimerEmitter) -> None:
            super().__init__(config, emitter)
            self._nodes = []
            self._status = ConnectionStatus.CONNECTING

    _PersistentFakeTimer.instances.clear()
    ctx.timer_registry.clear()
    register_timer(_ZeroStartTimer)

    ctx.timer_manager.start()
    try:
        await ctx.timer_manager.restore_timers()
        restored = _PersistentFakeTimer.instances[0]
        assert restored.nodes == ()

        # Hardware finishes connecting and reports 2 default-initialized nodes
        restored.hardware_replace_nodes(
            [_PersistentNodeSettings(), _PersistentNodeSettings()]
        )
        await ctx.timer_manager.wait_for_persistence()

        # Saved baselines from system.db were applied instead of overwritten
        assert restored.nodes[0] == _PersistentNodeSettings(
            frequency=5658, enter_at=150
        )
        assert restored.nodes[1] == _PersistentNodeSettings(
            frequency=5917, enter_at=180
        )

        # Subsequent hardware push persists normally
        restored.hardware_replace_nodes(
            [
                _PersistentNodeSettings(frequency=5700, enter_at=155),
                _PersistentNodeSettings(frequency=5917, enter_at=180),
            ]
        )
        await ctx.timer_manager.wait_for_persistence()

        freq_row = await TimerField.get(
            timer__uuid=timer_id,
            scope=TimerFieldScope.NODE,
            node_index=0,
            name="frequency",
        )
        assert freq_row.get_value() == 5700
    finally:
        await ctx.timer_manager.shutdown()


async def test_restore_resilience_missing_uid_failing_start_and_schema_evolution(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Missing UIDs, failing starts, and invalid fields never block valid restores."""
    _PersistentFakeTimer.instances.clear()
    register_timer(_PersistentFakeTimer)

    class _FlakyStartTimer(_PersistentFakeTimer):
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="flaky_start_timer",
            display_name_key=LocalizationKey("flaky_start_timer_name"),
            config_fields=_PersistentConfig,
            timer_settings=_PersistentTimerSettings,
            node_settings=_PersistentNodeSettings,
        )
        fail_start: ClassVar[bool] = False

        @override
        async def start(self) -> None:
            if type(self).fail_start:
                msg = "serial port missing"
                raise OSError(msg)

            await super().start()

    register_timer(_FlakyStartTimer)

    ctx.timer_manager.start()
    try:
        id_valid = await ctx.timer_manager.create_timer(
            "persistent_fake_timer", {"initial_nodes": 1}
        )
        id_flaky = await ctx.timer_manager.create_timer(
            "flaky_start_timer", {"initial_nodes": 1}
        )
        id_missing_plugin = uuid.uuid7()
        await TimerInstance.create(
            uuid=id_missing_plugin, uid="removed_plugin_timer", index=2
        )

        # Inject schema-evolution stale/invalid rows on id_valid
        valid_db = await TimerInstance.get(uuid=id_valid)
        await TimerField.create(
            timer=valid_db,
            scope=TimerFieldScope.TIMER,
            node_index=-1,
            name="obsolete_removed_field",
            **TimerField.encode_value_columns("legacy"),
        )
        min_lap_row = await TimerField.get(
            timer=valid_db,
            scope=TimerFieldScope.TIMER,
            node_index=-1,
            name="min_lap_ms",
        )
        for col, val in TimerField.encode_value_columns(-50).items():
            setattr(min_lap_row, col, val)
        await min_lap_row.save()
    finally:
        await ctx.timer_manager.shutdown()

    _FlakyStartTimer.fail_start = True
    _PersistentFakeTimer.instances.clear()

    ctx.timer_manager.start()
    try:
        with caplog.at_level(logging.WARNING):
            await ctx.timer_manager.restore_timers()

        # Only id_valid activated; id_flaky and id_missing_plugin skipped but preserved
        active = ctx.timer_manager.list_active()
        assert [(a.instance_id, a.index) for a in active] == [(id_valid, 0)]
        assert _PersistentFakeTimer.instances[0].timer_settings.min_lap_ms == 3000

        assert await TimerInstance.filter(uuid=id_flaky).exists()
        assert await TimerInstance.filter(uuid=id_missing_plugin).exists()
        assert any("removed_plugin_timer" in rec.message for rec in caplog.records)
        assert any("flaky_start_timer" in rec.message for rec in caplog.records)
    finally:
        await ctx.timer_manager.shutdown()


async def _broken_choices() -> tuple[FieldChoice[str], ...]:
    msg = "ui projection boom"
    raise RuntimeError(msg)


@field_schema
class _BrokenUISettings(TimerSettings):
    mode: str = choice_field(
        display_name_key=LocalizationKey("mode"), choices=_broken_choices
    )


class _FailingUITimer:
    __meta__: ClassVar[TimerMeta] = TimerMeta(
        uid="failing_ui_timer",
        display_name_key=LocalizationKey("failing_ui_timer_name"),
        timer_settings=_BrokenUISettings,
    )

    def __init__(self, config: TimerConfig, emitter: TimerEmitter) -> None:
        _ = (config, emitter)
        self._broken_settings = _BrokenUISettings(mode="a")

    @property
    def connection_status(self) -> ConnectionStatus:
        return ConnectionStatus.CONNECTED

    @property
    def timer_settings(self) -> _BrokenUISettings:
        return self._broken_settings

    @property
    def nodes(self) -> Sequence[NodeSettings]:
        return ()

    async def start(self) -> None:
        pass

    async def shutdown(self) -> None:
        pass

    async def apply_timer_settings(
        self, settings: _BrokenUISettings, changed: frozenset[str]
    ) -> None:
        _ = (settings, changed)

    async def apply_node_settings(
        self, node_index: int, settings: NodeSettings, changed: frozenset[str]
    ) -> None:
        _ = (node_index, settings, changed)


async def test_create_timer_failure_leaves_no_orphan_db_rows() -> None:
    """Failed start() or TimerUIBinding.attach() leaves zero TimerInstance rows."""

    class _FailingStartTimer(_PersistentFakeTimer):
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="failing_start_timer",
            display_name_key=LocalizationKey("failing_start_timer_name"),
            config_fields=_PersistentConfig,
        )

        @override
        async def start(self) -> None:
            msg = "start failed"
            raise OSError(msg)

    register_timer(_FailingStartTimer)
    register_timer(_FailingUITimer)

    ctx.timer_manager.start()
    try:
        with pytest.raises(OSError, match="start failed"):
            await ctx.timer_manager.create_timer("failing_start_timer")

        with pytest.raises(RuntimeError, match="ui projection boom"):
            await ctx.timer_manager.create_timer("failing_ui_timer")

        assert await TimerInstance.all().count() == 0
        assert await TimerField.all().count() == 0
    finally:
        await ctx.timer_manager.shutdown()


async def test_persistence_helpers_ignore_missing_timer_and_empty_changes() -> None:
    """Direct persistence helpers handle unknown timer UUIDs and empty change sets."""
    unknown_id = uuid.uuid7()
    settings = _PersistentTimerSettings()
    node = _PersistentNodeSettings()

    await save_timer_settings(unknown_id, settings, changed=frozenset())
    await save_timer_settings(unknown_id, settings)
    await save_node_settings(unknown_id, 0, node, changed=frozenset())
    await save_node_settings(unknown_id, 0, node)
    await save_all_nodes_settings(unknown_id, [node])

    assert await TimerInstance.all().count() == 0


async def test_http_vertical_slice_persists_across_manager_restart(
    authed_client: AsyncClient,
) -> None:
    """Timers created, reordered, and edited via HTTP restore in the same order."""
    _PersistentFakeTimer.instances.clear()
    register_timer(_PersistentFakeTimer)
    register_timer(SinusoidalMockTimer)

    ctx.timer_manager.start()
    try:
        resp_a = await authed_client.post(
            "/timers",
            content=http_pb2.CreateTimerRequest(
                uid="persistent_fake_timer"
            ).SerializeToString(),
            headers=_PROTO_HEADERS,
        )
        assert resp_a.status_code == HTTPStatusCodes.CREATED
        id_a = http_pb2.CreateTimerResponse.FromString(resp_a.content).id

        resp_b = await authed_client.post(
            "/timers",
            content=http_pb2.CreateTimerRequest(
                uid="mock_sinusoidal"
            ).SerializeToString(),
            headers=_PROTO_HEADERS,
        )
        assert resp_b.status_code == HTTPStatusCodes.CREATED
        id_b = http_pb2.CreateTimerResponse.FromString(resp_b.content).id

        reorder_resp = await authed_client.put(
            "/timers/order",
            content=http_pb2.ReorderTimersRequest(
                timer_ids=[id_b, id_a]
            ).SerializeToString(),
            headers=_PROTO_HEADERS,
        )
        assert reorder_resp.status_code == HTTPStatusCodes.NO_CONTENT

        # Update min_lap_ms through the live UI value-field endpoint
        with _with_permissions({SystemPerms.TIMERS_READ}):
            root_ids = list(
                ctx.ui_registry.mappings_to_message()
                .mapping[TIMERS_PAGE_NAME]
                .element_ids
            )
        fake_tree = ctx.ui_registry.get_tree(root_ids[1])
        assert fake_tree is not None
        min_lap_field = next(
            elem
            for elem in fake_tree
            if isinstance(elem, UIValueField)
            and elem.label == LocalizationKey("min_lap_ms")
        )
        update_resp = await authed_client.post(
            f"/value-fields/{min_lap_field.uid}",
            content=UIValueUpdateRequest(number=7777).SerializeToString(),
            headers=_PROTO_HEADERS,
        )
        assert update_resp.status_code == HTTPStatusCodes.NO_CONTENT
    finally:
        await ctx.timer_manager.shutdown()

    _PersistentFakeTimer.instances.clear()
    ctx.timer_manager.start()
    try:
        await ctx.timer_manager.restore_timers()

        active_resp = await authed_client.get("/timers")
        assert active_resp.status_code == HTTPStatusCodes.OK
        timers = http_pb2.ActiveTimers.FromString(active_resp.content).timers
        assert [(t.id, t.uid, t.index) for t in timers] == [
            (id_b, "mock_sinusoidal", 0),
            (id_a, "persistent_fake_timer", 1),
        ]
        assert _PersistentFakeTimer.instances[0].timer_settings.min_lap_ms == 7777
    finally:
        await ctx.timer_manager.shutdown()
