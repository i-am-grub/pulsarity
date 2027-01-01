"""Unit and vertical-slice integration tests for TimerInterfaceManager UI bindings."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, ClassVar

import pytest
from pulsarity._core import ctx
from pulsarity._core._protobuf.ui_pb2 import (
    UIData,
    UIValueUpdateRequest,
)
from pulsarity._core.database import Role, User
from pulsarity._core.events.server import UIElementUpdate, UIETreeMappingUpdate
from pulsarity._core.fields import (
    FieldChoice,
    bool_field,
    choice_field,
    field_schema,
    int_field,
)
from pulsarity._core.permission import SystemPerms
from pulsarity._core.timing_interface import (
    ConnectionStatus,
    NodeSettings,
    TimerConfig,
    TimerEmitter,
    TimerMeta,
    TimerSettings,
    node_action,
    register_timer,
    timer_action,
)
from pulsarity._core.timing_interface._ui_bindings import TIMERS_PAGE_NAME
from pulsarity._core.user_interface.elements import UIElementTree
from pulsarity._core.user_interface.value_field import UIValueField
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity.api.localization import (
    LocalizationKey,
    LocalizationPack,
    register_localizations,
)

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

    from httpx2 import AsyncClient

_PROTO_HEADERS = {"Content-Type": "application/x-protobuf"}

pytestmark = pytest.mark.usefixtures("database_init")


@contextmanager
def _with_permissions(scopes: set[str]) -> Generator[None]:
    resolved = ctx.permission_registry.resolve_scopes(scopes)
    token = ctx.user_permissions_ctx.set(resolved)
    try:
        yield
    finally:
        ctx.user_permissions_ctx.reset(token)


@field_schema
class _BindingConfig(TimerConfig):
    initial_nodes: int = int_field(
        default=2, display_name_key=LocalizationKey("initial_nodes"), min=0, max=8
    )
    start_connected: bool = bool_field(
        default=True, display_name_key=LocalizationKey("start_connected")
    )


@field_schema
class _BindingTimerSettings(TimerSettings):
    min_lap_ms: int = int_field(
        default=3000, display_name_key=LocalizationKey("min_lap_ms"), min=0
    )
    led_enabled: bool = bool_field(
        default=True, display_name_key=LocalizationKey("led_enabled")
    )


@field_schema
class _BindingNodeSettings(NodeSettings):
    frequency: int = int_field(
        default=5800, display_name_key=LocalizationKey("frequency"), min=5300, max=5950
    )
    enter_at: int = int_field(
        default=120, display_name_key=LocalizationKey("enter_rssi"), min=0, max=255
    )


class _BindingFakeTimer:
    """Protocol-conforming fake timer for LiveSchemaBinding lifecycle tests."""

    __meta__: ClassVar[TimerMeta] = TimerMeta(
        uid="binding_fake_timer",
        display_name_key=LocalizationKey("name", "fake_timer"),
        config_fields=_BindingConfig,
        timer_settings=_BindingTimerSettings,
        node_settings=_BindingNodeSettings,
    )

    instances: ClassVar[list[_BindingFakeTimer]] = []

    def __init__(self, config: _BindingConfig, emitter: TimerEmitter) -> None:
        self.config = config
        self.emitter = emitter
        self._status = ConnectionStatus.DISCONNECTED
        self._timer_settings = _BindingTimerSettings()
        self._nodes = [_BindingNodeSettings() for _ in range(config.initial_nodes)]
        self.shut_down = False
        self.timer_actions_called: list[str] = []
        self.node_actions_called: list[tuple[str, int]] = []
        type(self).instances.append(self)

    @property
    def connection_status(self) -> ConnectionStatus:
        return self._status

    @property
    def timer_settings(self) -> _BindingTimerSettings:
        return self._timer_settings

    @property
    def nodes(self) -> Sequence[_BindingNodeSettings]:
        return tuple(self._nodes)

    async def start(self) -> None:
        if self.config.start_connected:
            self._status = ConnectionStatus.CONNECTED
            self.emitter.set_connection_status(self._status)

    async def shutdown(self) -> None:
        self.shut_down = True
        self._status = ConnectionStatus.DISCONNECTED

    async def apply_timer_settings(
        self, settings: _BindingTimerSettings, changed: frozenset[str]
    ) -> None:
        _ = changed
        self._timer_settings = settings

    async def apply_node_settings(
        self, node_index: int, settings: _BindingNodeSettings, changed: frozenset[str]
    ) -> None:
        _ = changed
        self._nodes[node_index] = settings

    @timer_action(uid="calibrate", display_name_key=LocalizationKey("calibrate_all"))
    async def calibrate(self) -> None:
        self.timer_actions_called.append("calibrate")

    @node_action(uid="calibrate", display_name_key=LocalizationKey("calibrate_node"))
    async def calibrate_node(self, node_index: int) -> None:
        self.node_actions_called.append(("calibrate", node_index))

    def push_hardware_timer_settings(self, min_lap_ms: int) -> None:
        self._timer_settings = _BindingTimerSettings(
            min_lap_ms=min_lap_ms,
            led_enabled=self._timer_settings.led_enabled,
        )
        self.emitter.notify_settings_changed()

    def push_hardware_node_frequency(self, node_index: int, frequency: int) -> None:
        current = self._nodes[node_index]
        self._nodes[node_index] = _BindingNodeSettings(
            frequency=frequency, enter_at=current.enter_at
        )
        self.emitter.notify_nodes_changed()

    def push_node_count(self, count: int) -> None:
        self._nodes = [_BindingNodeSettings() for _ in range(count)]
        self.emitter.notify_nodes_changed()


@pytest.fixture
def binding_timer_cls() -> type[_BindingFakeTimer]:
    """Provide an isolated fake timer class per test."""
    l10n = register_localizations(
        "fake_timer",
        en_us=LocalizationPack(messages={"name": "Fake Timer"}),
    )

    class _IsolatedTimer(_BindingFakeTimer):
        __meta__ = TimerMeta(
            uid="binding_fake_timer",
            display_name_key=l10n.key("name"),
            config_fields=_BindingConfig,
            timer_settings=_BindingTimerSettings,
            node_settings=_BindingNodeSettings,
        )
        instances: ClassVar[list[_BindingFakeTimer]] = []

    return _IsolatedTimer


def _assert_ui_stores_empty() -> None:
    assert ctx.ui_registry.trees == {}
    assert ctx.ui_registry.page_mappings == {}
    assert ctx.ui_registry.value_fields == {}
    assert ctx.ui_registry.button_fields == {}
    assert ctx.ui_registry.markdown_fields == {}


async def test_timer_ui_binding_creation_permissions_and_teardown(
    binding_timer_cls: type[_BindingFakeTimer],
) -> None:
    """Creating a timer binds WRITE_TIMERS depth-0/1 trees; removal cleans up."""
    register_timer(binding_timer_cls)
    ctx.timer_manager.start()
    try:
        timer_id = await ctx.timer_manager.create_timer(
            "binding_fake_timer", {"initial_nodes": 2}
        )

        with _with_permissions({SystemPerms.TIMERS_WRITE}):
            mappings = ctx.ui_registry.mappings_to_message().mapping
            assert TIMERS_PAGE_NAME in mappings
            root_ids = list(mappings[TIMERS_PAGE_NAME].element_ids)
            assert len(root_ids) == 1

        with _with_permissions(set()):
            assert TIMERS_PAGE_NAME not in ctx.ui_registry.mappings_to_message().mapping

        root_tree = ctx.ui_registry.get_tree(root_ids[0])
        assert root_tree is not None
        assert root_tree.label == "Fake Timer #1"
        assert root_tree.permission is SystemPerms.TIMERS_READ

        child_trees = [elem for elem in root_tree if isinstance(elem, UIElementTree)]
        assert [child.label for child in child_trees] == ["Node 1", "Node 2"]
        for child in child_trees:
            assert child.permission is SystemPerms.TIMERS_READ

        # All projected value fields and buttons carry TIMERS_READ / TIMERS_WRITE
        assert len(ctx.ui_registry.value_fields) == 2 + (2 * 2)
        assert len(ctx.ui_registry.button_fields) == 1 + 2
        for elem in (
            *ctx.ui_registry.value_fields.values(),
            *ctx.ui_registry.button_fields.values(),
        ):
            assert elem.permission is SystemPerms.TIMERS_READ
            assert elem.effective_write_permission is SystemPerms.TIMERS_WRITE

        await ctx.timer_manager.remove_timer(timer_id)
        _assert_ui_stores_empty()
    finally:
        await ctx.timer_manager.shutdown()


async def test_timer_ui_binding_live_sync_and_connection_status_disable(
    binding_timer_cls: type[_BindingFakeTimer],
) -> None:
    """Settings, same-count node updates, and offline/online status sync live to UI."""
    register_timer(binding_timer_cls)
    ctx.timer_manager.start()
    try:
        await ctx.timer_manager.create_timer(
            "binding_fake_timer", {"initial_nodes": 2, "start_connected": False}
        )
        timer = binding_timer_cls.instances[-1]

        # Starts disconnected -> all value fields and buttons are disabled
        assert all(f.disabled for f in ctx.ui_registry.value_fields.values())
        assert all(b.disabled for b in ctx.ui_registry.button_fields.values())

        # Transitioning to CONNECTED enables all controls
        timer.emitter.set_connection_status(ConnectionStatus.CONNECTED)
        assert all(not f.disabled for f in ctx.ui_registry.value_fields.values())
        assert all(not b.disabled for b in ctx.ui_registry.button_fields.values())

        # Hardware settings push updates live UIValueField
        timer.push_hardware_timer_settings(1750)
        min_lap_fields = [
            f
            for f in ctx.ui_registry.value_fields.values()
            if f.label == LocalizationKey("min_lap_ms")
        ]
        assert len(min_lap_fields) == 1
        assert min_lap_fields[0].value == 1750

        # Same-count hardware node update syncs in place without changing tree UIDs
        with _with_permissions({SystemPerms.TIMERS_WRITE}):
            root_id = (
                ctx.ui_registry.mappings_to_message()
                .mapping[TIMERS_PAGE_NAME]
                .element_ids[0]
            )
        root_tree = ctx.ui_registry.get_tree(root_id)
        assert root_tree is not None
        node_trees_before = [e.uid for e in root_tree if isinstance(e, UIElementTree)]

        timer.push_hardware_node_frequency(1, 5740)
        node_trees_after = [e.uid for e in root_tree if isinstance(e, UIElementTree)]
        assert node_trees_after == node_trees_before

        node_1_tree = ctx.ui_registry.get_tree(node_trees_after[1])
        assert node_1_tree is not None
        freq_fields = [
            e
            for e in node_1_tree
            if isinstance(e, UIValueField) and e.label == LocalizationKey("frequency")
        ]
        assert freq_fields[0].value == 5740

        # Transitioning to RECONNECTING disables controls again
        timer.emitter.set_connection_status(ConnectionStatus.RECONNECTING)
        assert all(f.disabled for f in ctx.ui_registry.value_fields.values())
    finally:
        await ctx.timer_manager.shutdown()

    _assert_ui_stores_empty()


async def test_timer_ui_binding_rebuilds_nodes_on_count_change_including_async_choices(
    binding_timer_cls: type[_BindingFakeTimer],
) -> None:
    """Changing node count unregisters old node trees and attaches rebuilt ones."""
    register_timer(binding_timer_cls)
    ctx.timer_manager.start()
    try:
        await ctx.timer_manager.create_timer("binding_fake_timer", {"initial_nodes": 0})
        timer = binding_timer_cls.instances[-1]

        with _with_permissions({SystemPerms.TIMERS_WRITE}):
            root_id = (
                ctx.ui_registry.mappings_to_message()
                .mapping[TIMERS_PAGE_NAME]
                .element_ids[0]
            )
        root_tree = ctx.ui_registry.get_tree(root_id)
        assert root_tree is not None
        assert [e for e in root_tree if isinstance(e, UIElementTree)] == []

        # 0 -> 3 nodes (rebuilds synchronously in place without a background task)
        entry = ctx.timer_manager._get_active(
            ctx.timer_manager.list_active()[0].instance_id
        )
        timer.push_node_count(3)
        assert entry.ui_binding is not None
        assert entry.ui_binding._nodes.rebuild_task is None
        node_trees = [e for e in root_tree if isinstance(e, UIElementTree)]
        assert [t.label for t in node_trees] == ["Node 1", "Node 2", "Node 3"]
        old_uids = {t.uid for t in node_trees}
        assert len(ctx.ui_registry.value_fields) == 2 + (3 * 2)
        assert len(ctx.ui_registry.button_fields) == 1 + 3

        # 3 -> 1 node: old node trees/fields/buttons are unregistered cleanly
        events: list[UIElementUpdate] = []

        async def _capture() -> None:
            async with ctx.event_broker.subscribe() as stream:
                async for evt in stream:
                    if isinstance(evt, UIElementUpdate) and evt.ui_element is root_tree:
                        events.append(evt)
                        break

        sub = asyncio.create_task(_capture(), eager_start=True)
        timer.push_node_count(1)
        await asyncio.wait_for(sub, timeout=1.0)

        assert len(events) == 1
        new_node_trees = [e for e in root_tree if isinstance(e, UIElementTree)]
        assert [t.label for t in new_node_trees] == ["Node 1"]
        for old_uid in old_uids:
            assert ctx.ui_registry.get_tree(old_uid) is None
        assert len(ctx.ui_registry.value_fields) == 2 + (1 * 2)
        assert len(ctx.ui_registry.button_fields) == 1 + 1
    finally:
        await ctx.timer_manager.shutdown()

    _assert_ui_stores_empty()


def _make_async_choice_timer(gate: asyncio.Event) -> tuple[type[Any], type[Any]]:
    async def _slow_bands() -> tuple[FieldChoice[str], ...]:
        await gate.wait()
        return (FieldChoice("Raceband", "R"), FieldChoice("Fatshark", "F"))

    @field_schema
    class _AsyncNodeSettings(NodeSettings):
        band: str = choice_field(
            display_name_key=LocalizationKey("band"), choices=_slow_bands, default="R"
        )

    class _AsyncChoiceTimer:
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="async_choice_timer",
            display_name_key=LocalizationKey("async_choice_timer_name"),
            config_fields=_BindingConfig,
            timer_settings=_BindingTimerSettings,
            node_settings=_AsyncNodeSettings,
        )

        def __init__(self, config: _BindingConfig, emitter: TimerEmitter) -> None:
            self.emitter = emitter
            self._status = ConnectionStatus.CONNECTED
            self._timer_settings = _BindingTimerSettings()
            self._nodes = [_AsyncNodeSettings() for _ in range(config.initial_nodes)]

        @property
        def connection_status(self) -> ConnectionStatus:
            return self._status

        @property
        def timer_settings(self) -> _BindingTimerSettings:
            return self._timer_settings

        @property
        def nodes(self) -> Sequence[_AsyncNodeSettings]:
            return tuple(self._nodes)

        async def start(self) -> None:
            self.emitter.set_connection_status(ConnectionStatus.CONNECTED)

        async def shutdown(self) -> None:
            pass

        async def apply_timer_settings(
            self, settings: _BindingTimerSettings, changed: frozenset[str]
        ) -> None:
            _ = changed
            self._timer_settings = settings

        async def apply_node_settings(
            self, node_index: int, settings: _AsyncNodeSettings, changed: frozenset[str]
        ) -> None:
            _ = changed
            self._nodes[node_index] = settings

    return _AsyncChoiceTimer, _AsyncNodeSettings


async def test_timer_ui_binding_async_node_rebuild_coalesces_without_leaks() -> None:
    """Async ChoiceProvider node rebuilds complete cleanly and coalesce updates."""
    gate = asyncio.Event()
    timer_cls, node_cls = _make_async_choice_timer(gate)

    register_timer(timer_cls)
    ctx.timer_manager.start()
    try:
        timer_id = await ctx.timer_manager.create_timer(
            "async_choice_timer", {"initial_nodes": 0}
        )
        entry = ctx.timer_manager._get_active(timer_id)
        timer: Any = entry.interface

        # Trigger 0 -> 2 while gate is closed, then 2 -> 1 before gate opens
        timer._nodes = [node_cls(), node_cls()]
        timer.emitter.notify_nodes_changed()
        timer._nodes = [node_cls()]
        timer.emitter.notify_nodes_changed()

        gate.set()
        assert entry.ui_binding is not None
        await asyncio.wait_for(entry.ui_binding.wait_for_node_sync(), timeout=1.0)

        node_trees = [e for e in entry.ui_binding.tree if isinstance(e, UIElementTree)]
        assert [t.label for t in node_trees] == ["Node 1"]
        assert len(ctx.ui_registry.value_fields) == 2 + 1
    finally:
        await ctx.timer_manager.shutdown()

    _assert_ui_stores_empty()


async def test_timer_ui_binding_reorder_and_insert_at_zero(
    binding_timer_cls: type[_BindingFakeTimer],
) -> None:
    """Inserting at index 0 and reordering update labels and publish one mapping."""
    register_timer(binding_timer_cls)
    ctx.timer_manager.start()
    try:
        id_a = await ctx.timer_manager.create_timer(
            "binding_fake_timer", {"initial_nodes": 0}
        )
        id_b = await ctx.timer_manager.create_timer(
            "binding_fake_timer", {"initial_nodes": 0}
        )
        id_c = await ctx.timer_manager.create_timer(
            "binding_fake_timer", {"initial_nodes": 0}, index=0
        )

        with _with_permissions({SystemPerms.TIMERS_WRITE}):
            root_ids = list(
                ctx.ui_registry.mappings_to_message()
                .mapping[TIMERS_PAGE_NAME]
                .element_ids
            )
        trees = [ctx.ui_registry.get_tree(uid) for uid in root_ids]
        assert [t.label for t in trees if t is not None] == [
            "Fake Timer #1",
            "Fake Timer #2",
            "Fake Timer #3",
        ]
        tree_c, tree_a, tree_b = trees
        assert tree_c is not None
        assert tree_a is not None
        assert tree_b is not None

        mapping_events: list[UIETreeMappingUpdate] = []

        async def _capture_mapping() -> None:
            async with ctx.event_broker.subscribe() as stream:
                async for evt in stream:
                    if isinstance(evt, UIETreeMappingUpdate):
                        mapping_events.append(evt)
                        break

        sub = asyncio.create_task(_capture_mapping(), eager_start=True)
        await ctx.timer_manager.reorder_timers([id_b, id_a, id_c])
        await asyncio.wait_for(sub, timeout=1.0)

        assert len(mapping_events) == 1
        assert mapping_events[0].page_name == TIMERS_PAGE_NAME
        assert mapping_events[0].trees == (tree_b, tree_a, tree_c)
        assert tree_b.label == "Fake Timer #1"
        assert tree_a.label == "Fake Timer #2"
        assert tree_c.label == "Fake Timer #3"

        # Removing the leading timer shifts remaining labels cleanly
        await ctx.timer_manager.remove_timer(id_b)
        assert tree_a.label == "Fake Timer #1"
        assert tree_c.label == "Fake Timer #2"
    finally:
        await ctx.timer_manager.shutdown()

    _assert_ui_stores_empty()


async def test_timer_ui_binding_failure_rolls_back_and_shuts_down_timer() -> None:
    """If LiveSchemaBinding.create fails, the timer is shut down and zero UI leaks."""

    async def _broken_choices() -> tuple[FieldChoice[str], ...]:
        msg = "device enumeration failed"
        raise RuntimeError(msg)

    @field_schema
    class _BrokenNodeSettings(NodeSettings):
        channel: str = choice_field(
            display_name_key=LocalizationKey("channel"), choices=_broken_choices
        )

    class _BrokenBindingTimer:
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="broken_binding_timer",
            display_name_key=LocalizationKey("broken_binding_timer_name"),
            config_fields=_BindingConfig,
            timer_settings=_BindingTimerSettings,
            node_settings=_BrokenNodeSettings,
        )

        shut_down_called: ClassVar[bool] = False

        def __init__(self, config: _BindingConfig, emitter: TimerEmitter) -> None:
            _ = config
            self.emitter = emitter
            self._status = ConnectionStatus.CONNECTED
            self._timer_settings = _BindingTimerSettings()
            self._nodes = [_BrokenNodeSettings(channel="1")]

        @property
        def connection_status(self) -> ConnectionStatus:
            return self._status

        @property
        def timer_settings(self) -> _BindingTimerSettings:
            return self._timer_settings

        @property
        def nodes(self) -> Sequence[_BrokenNodeSettings]:
            return tuple(self._nodes)

        async def start(self) -> None:
            self.emitter.set_connection_status(ConnectionStatus.CONNECTED)

        async def shutdown(self) -> None:
            type(self).shut_down_called = True

        async def apply_timer_settings(
            self, settings: _BindingTimerSettings, changed: frozenset[str]
        ) -> None:
            _ = settings, changed

        async def apply_node_settings(
            self,
            node_index: int,
            settings: _BrokenNodeSettings,
            changed: frozenset[str],
        ) -> None:
            _ = node_index, settings, changed

    register_timer(_BrokenBindingTimer)
    ctx.timer_manager.start()
    try:
        with pytest.raises(RuntimeError, match="device enumeration failed"):
            await ctx.timer_manager.create_timer("broken_binding_timer")

        assert _BrokenBindingTimer.shut_down_called is True
        assert ctx.timer_manager.list_active() == ()
        _assert_ui_stores_empty()
    finally:
        await ctx.timer_manager.shutdown()


async def test_vertical_slice_http_writeback_and_rbac_for_active_timer(
    authed_client: AsyncClient,
    binding_timer_cls: type[_BindingFakeTimer],
) -> None:
    """HTTP GET /all-elements + POST value-fields/button-fields drive active timer."""
    register_timer(binding_timer_cls)
    ctx.timer_manager.start()
    try:
        await ctx.timer_manager.create_timer("binding_fake_timer", {"initial_nodes": 1})
        timer = binding_timer_cls.instances[-1]

        all_resp = await authed_client.get("/all-elements")
        assert all_resp.status_code == HTTPStatusCodes.OK
        ui_data = UIData.FromString(all_resp.content)
        assert TIMERS_PAGE_NAME in ui_data.mappings.mapping

        # Find timer setting field, node setting field, timer action, and node action
        values_by_label = {
            f.label.key or f.label.literal: f.element_id for f in ui_data.values.fields
        }
        buttons_by_text = {
            b.text.key or b.text.literal: b.element_id for b in ui_data.buttons.fields
        }

        min_lap_id = values_by_label["min_lap_ms"]
        freq_id = values_by_label["frequency"]
        timer_btn_id = buttons_by_text["calibrate_all"]
        node_btn_id = buttons_by_text["calibrate_node"]

        # Update timer setting via HTTP
        resp = await authed_client.post(
            f"/value-fields/{min_lap_id}",
            content=UIValueUpdateRequest(number=2200).SerializeToString(),
            headers=_PROTO_HEADERS,
        )
        assert resp.status_code == HTTPStatusCodes.NO_CONTENT
        assert timer.timer_settings.min_lap_ms == 2200

        # Update node setting via HTTP
        resp = await authed_client.post(
            f"/value-fields/{freq_id}",
            content=UIValueUpdateRequest(number=5740).SerializeToString(),
            headers=_PROTO_HEADERS,
        )
        assert resp.status_code == HTTPStatusCodes.NO_CONTENT
        assert timer.nodes[0].frequency == 5740

        # Trigger timer action and node action via HTTP
        resp = await authed_client.post(f"/button-fields/{timer_btn_id}/trigger")
        assert resp.status_code == HTTPStatusCodes.NO_CONTENT
        resp = await authed_client.post(f"/button-fields/{node_btn_id}/trigger")
        assert resp.status_code == HTTPStatusCodes.NO_CONTENT
        assert timer.timer_actions_called == ["calibrate"]
        assert timer.node_actions_called == [("calibrate", 0)]

        # Going offline rejects writeback with 422
        timer.emitter.set_connection_status(ConnectionStatus.DISCONNECTED)
        resp = await authed_client.post(
            f"/value-fields/{min_lap_id}",
            content=UIValueUpdateRequest(number=1500).SerializeToString(),
            headers=_PROTO_HEADERS,
        )
        assert resp.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT
        assert timer.timer_settings.min_lap_ms == 2200

        # Revoking TIMERS_WRITE blocks access with 403
        timer.emitter.set_connection_status(ConnectionStatus.CONNECTED)
        viewer_role = await Role.create(name="TimerViewer")
        await viewer_role.set_permissions((SystemPerms.TIMERS_READ,))
        admin_role = await Role.get(name="SYSTEM_ADMIN")
        backup_admin = await User.create(username="backup_admin")
        await backup_admin.set_roles((admin_role,))
        default_admin = await User.get(persistent=True)
        await default_admin.set_roles((viewer_role,))

        resp = await authed_client.post(
            f"/value-fields/{min_lap_id}",
            content=UIValueUpdateRequest(number=1500).SerializeToString(),
            headers=_PROTO_HEADERS,
        )
        assert resp.status_code == HTTPStatusCodes.FORBIDDEN
    finally:
        await ctx.timer_manager.shutdown()

    _assert_ui_stores_empty()
