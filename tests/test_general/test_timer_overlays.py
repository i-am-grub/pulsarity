"""Tests for NodeSettings overlay metadata, resolution, persistence, and lifecycle."""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Annotated, Any, ClassVar

import pytest
from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.database import Heat, Pilot, RaceFormat, Round, Slot
from pulsarity._core.permission import SystemPerms
from pulsarity._core.race._state import RaceStatus
from pulsarity._core.timing_interface._overlays import (
    ANY_NODE_INDEX,
    ANY_TIMER_UUID,
    HeatOverlaySnapshot,
    HeatSlotBinding,
    PilotOverrideRow,
    ResolvedNodeOverlay,
    SlotOverrideRow,
    delete_pilot_overrides,
    delete_slot_overrides,
    get_pilot_overrides,
    get_slot_overrides,
    load_heat_overlay_snapshot,
    merge_hardware_baseline,
    normalize_timer_uuid,
    resolve_effective_node_settings,
    resolve_node_overlay,
    set_pilot_overrides,
    set_slot_overrides,
    validate_overlay_fields,
)
from pulsarity._core.timing_interface._persistence import (
    load_persisted_timers,
    save_node_settings,
)
from pulsarity._core.timing_interface._ui_bindings import TIMERS_PAGE_NAME
from pulsarity._core.user_interface.elements import UIElementTree
from pulsarity._core.user_interface.value_field import UIValueField
from pulsarity._native.rulesets.most_progress import MostProgressRuleset
from pulsarity.api import timing as api_timing
from pulsarity.api.fields import (
    FieldChoice,
    choice_field,
    field_schema,
    int_field,
    str_field,
)
from pulsarity.api.localization import LocalizationKey
from pulsarity.api.timing import (
    ConnectionStatus,
    EmptyConfig,
    EmptyTimerSettings,
    NodeFieldOptions,
    NodeSettings,
    OverlayScope,
    TimerEmitter,
    TimerMeta,
    register_timer,
)


def test_public_timing_api_exports_overlay_types() -> None:
    """pulsarity.api.timing exports NodeFieldOptions and OverlayScope."""
    assert api_timing.NodeFieldOptions is NodeFieldOptions
    assert api_timing.OverlayScope is OverlayScope
    assert NodeFieldOptions().overlay is OverlayScope.NONE


def test_node_field_options_rejects_invalid_overlay_scope() -> None:
    """NodeFieldOptions rejects non-OverlayScope values with TypeError."""
    with pytest.raises(TypeError, match="overlay must be an OverlayScope member"):
        NodeFieldOptions(overlay="pilot")  # ty: ignore[invalid-argument-type]


def test_registry_extracts_node_field_options() -> None:
    """TimerRegistry extracts NodeFieldOptions from Annotated NodeSettings fields."""

    @field_schema
    class OverlayNodeSettings(NodeSettings):
        frequency: int = int_field(
            default=5800,
            display_name_key=LocalizationKey("freq"),
        )
        band: Annotated[str, NodeFieldOptions(overlay=OverlayScope.NONE)] = str_field(
            default="R",
            display_name_key=LocalizationKey("band"),
        )
        transponder_id: Annotated[
            Annotated[int, NodeFieldOptions(overlay=OverlayScope.PILOT)],
            "nested-meta",
        ] = int_field(
            default=0,
            display_name_key=LocalizationKey("transponder"),
        )
        rssi_threshold: Annotated[
            int,
            "extra-metadata",
            NodeFieldOptions(overlay=OverlayScope.PILOT_NODE),
        ] = int_field(
            default=100,
            display_name_key=LocalizationKey("rssi"),
        )

    @register_timer
    class OverlayMetaTimer:
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="overlay_meta_timer",
            display_name_key=LocalizationKey("overlay_meta_timer"),
            node_settings=OverlayNodeSettings,
        )

        def __init__(self, config: EmptyConfig, emitter: TimerEmitter) -> None:
            self._config = config
            self._emitter = emitter

        @property
        def connection_status(self) -> ConnectionStatus:
            return ConnectionStatus.CONNECTED

        @property
        def timer_settings(self) -> EmptyTimerSettings:
            return EmptyTimerSettings()

        @property
        def nodes(self) -> tuple[OverlayNodeSettings, ...]:
            return ()

        async def start(self) -> None:
            pass

        async def shutdown(self) -> None:
            pass

        async def apply_timer_settings(
            self, settings: EmptyTimerSettings, changed: frozenset[str]
        ) -> None:
            pass

        async def apply_node_settings(
            self,
            node_index: int,
            settings: OverlayNodeSettings,
            changed: frozenset[str],
        ) -> None:
            pass

    spec = ctx.timer_registry.get("overlay_meta_timer")

    assert dict(spec.node_field_options) == {
        "frequency": NodeFieldOptions(overlay=OverlayScope.NONE),
        "band": NodeFieldOptions(overlay=OverlayScope.NONE),
        "transponder_id": NodeFieldOptions(overlay=OverlayScope.PILOT),
        "rssi_threshold": NodeFieldOptions(overlay=OverlayScope.PILOT_NODE),
    }
    assert isinstance(spec.node_field_options, type(spec.timer_actions))


def test_registry_rejects_duplicate_node_field_options() -> None:
    """TimerRegistry rejects NodeSettings fields with multiple NodeFieldOptions."""

    @field_schema
    class DuplicateOptionsNodeSettings(NodeSettings):
        rssi: Annotated[
            int,
            NodeFieldOptions(overlay=OverlayScope.PILOT),
            NodeFieldOptions(overlay=OverlayScope.PILOT_NODE),
        ] = int_field(
            default=100,
            display_name_key=LocalizationKey("rssi"),
        )

    class DuplicateOptionsTimer:
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="dup_options_timer",
            display_name_key=LocalizationKey("dup_options_timer"),
            node_settings=DuplicateOptionsNodeSettings,
        )

        def __init__(self, config: EmptyConfig, emitter: TimerEmitter) -> None:
            self._config = config
            self._emitter = emitter

        @property
        def connection_status(self) -> ConnectionStatus:
            return ConnectionStatus.CONNECTED

        @property
        def timer_settings(self) -> EmptyTimerSettings:
            return EmptyTimerSettings()

        @property
        def nodes(self) -> tuple[Any, ...]:
            return ()

        async def start(self) -> None:
            pass

        async def shutdown(self) -> None:
            pass

        async def apply_timer_settings(
            self, settings: EmptyTimerSettings, changed: frozenset[str]
        ) -> None:
            pass

        async def apply_node_settings(
            self, node_index: int, settings: Any, changed: frozenset[str]
        ) -> None:
            pass

    with pytest.raises(TypeError, match="may define at most one NodeFieldOptions"):
        ctx.timer_registry.register(DuplicateOptionsTimer)


@field_schema
class _ChoiceOverlayNodeSettings(NodeSettings):
    """NodeSettings with NONE, PILOT, PILOT_NODE, and dynamic choice fields."""

    frequency: int = int_field(
        default=5800,
        display_name_key=LocalizationKey("freq"),
    )
    transponder: Annotated[int, NodeFieldOptions(overlay=OverlayScope.PILOT)] = (
        int_field(
            default=0,
            display_name_key=LocalizationKey("transponder"),
            min=0,
            max=999,
        )
    )
    rssi_min: Annotated[int, NodeFieldOptions(overlay=OverlayScope.PILOT_NODE)] = (
        int_field(
            default=100,
            display_name_key=LocalizationKey("rssi_min"),
            min=0,
            max=255,
        )
    )
    profile: Annotated[str, NodeFieldOptions(overlay=OverlayScope.PILOT_NODE)] = (
        choice_field(
            default="default",
            display_name_key=LocalizationKey("profile"),
            choices=lambda: (
                FieldChoice(value="default", label=LocalizationKey("default")),
                FieldChoice(value="indoor", label=LocalizationKey("indoor")),
            ),
        )
    )


class _OverlayStubTimer:
    """Minimal registered timer for overlay unit and DB tests."""

    __meta__: ClassVar[TimerMeta] = TimerMeta(
        uid="overlay_stub_timer",
        display_name_key=LocalizationKey("overlay_stub_timer"),
        node_settings=_ChoiceOverlayNodeSettings,
    )

    def __init__(self, config: EmptyConfig, emitter: TimerEmitter) -> None:
        self._config = config
        self._emitter = emitter

    @property
    def connection_status(self) -> ConnectionStatus:
        return ConnectionStatus.CONNECTED

    @property
    def timer_settings(self) -> EmptyTimerSettings:
        return EmptyTimerSettings()

    @property
    def nodes(self) -> tuple[_ChoiceOverlayNodeSettings, ...]:
        return ()

    async def start(self) -> None:
        pass

    async def shutdown(self) -> None:
        pass

    async def apply_timer_settings(
        self, settings: EmptyTimerSettings, changed: frozenset[str]
    ) -> None:
        pass

    async def apply_node_settings(
        self,
        node_index: int,
        settings: _ChoiceOverlayNodeSettings,
        changed: frozenset[str],
    ) -> None:
        pass


def test_normalize_timer_uuid() -> None:
    """normalize_timer_uuid maps None to '' and UUID to 32-char lowercase hex."""
    sample = uuid.UUID("12345678-1234-5678-1234-567812345678")
    assert normalize_timer_uuid(None) == ANY_TIMER_UUID
    assert normalize_timer_uuid(sample) == sample.hex


def test_validate_overlay_fields_contracts() -> None:
    """validate_overlay_fields enforces existence, OverlayScope, and node_index."""
    ctx.timer_registry.register(_OverlayStubTimer)
    spec = ctx.timer_registry.get("overlay_stub_timer")

    validate_overlay_fields(spec, ("transponder",), node_index=None, is_slot=False)
    validate_overlay_fields(spec, ("rssi_min",), node_index=0, is_slot=False)
    validate_overlay_fields(
        spec, ("transponder", "rssi_min"), node_index=None, is_slot=True
    )

    with pytest.raises(ValueError, match="node_index must be >= 0"):
        validate_overlay_fields(spec, ("rssi_min",), node_index=-1, is_slot=False)

    with pytest.raises(ValueError, match="Unknown NodeSettings field"):
        validate_overlay_fields(spec, ("missing",), node_index=None, is_slot=False)

    with pytest.raises(ValueError, match="is not overlayable"):
        validate_overlay_fields(spec, ("frequency",), node_index=None, is_slot=False)

    with pytest.raises(ValueError, match=r"has OverlayScope\.PILOT"):
        validate_overlay_fields(spec, ("transponder",), node_index=0, is_slot=False)


def test_resolve_node_overlay_precedence_and_fallback() -> None:
    """resolve_node_overlay applies 6-tier precedence and falls back safely."""
    ctx.timer_registry.register(_OverlayStubTimer)
    spec = ctx.timer_registry.get("overlay_stub_timer")
    timer_a = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
    timer_b = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
    choices = {
        "profile": (
            FieldChoice(value="default", label=LocalizationKey("default")),
            FieldChoice(value="indoor", label=LocalizationKey("indoor")),
        )
    }

    pilot_rows = (
        # Unrelated rows that must be ignored
        PilotOverrideRow(
            pilot_id=99,
            timer_uid="overlay_stub_timer",
            timer_uuid=ANY_TIMER_UUID,
            node_index=ANY_NODE_INDEX,
            name="rssi_min",
            value=10,
        ),
        PilotOverrideRow(
            pilot_id=1,
            timer_uid="other_timer",
            timer_uuid=ANY_TIMER_UUID,
            node_index=ANY_NODE_INDEX,
            name="rssi_min",
            value=10,
        ),
        PilotOverrideRow(
            pilot_id=1,
            timer_uid="overlay_stub_timer",
            timer_uuid=ANY_TIMER_UUID,
            node_index=ANY_NODE_INDEX,
            name="frequency",
            value=5900,
        ),
        PilotOverrideRow(
            pilot_id=1,
            timer_uid="overlay_stub_timer",
            timer_uuid=ANY_TIMER_UUID,
            node_index=ANY_NODE_INDEX,
            name="unknown_field",
            value=1,
        ),
        # PILOT-scoped field with per-node row must be ignored
        PilotOverrideRow(
            pilot_id=1,
            timer_uid="overlay_stub_timer",
            timer_uuid=ANY_TIMER_UUID,
            node_index=1,
            name="transponder",
            value=888,
        ),
        # Tier 0: pilot("", -1)
        PilotOverrideRow(
            pilot_id=1,
            timer_uid="overlay_stub_timer",
            timer_uuid=ANY_TIMER_UUID,
            node_index=ANY_NODE_INDEX,
            name="transponder",
            value=111,
        ),
        PilotOverrideRow(
            pilot_id=1,
            timer_uid="overlay_stub_timer",
            timer_uuid=ANY_TIMER_UUID,
            node_index=ANY_NODE_INDEX,
            name="rssi_min",
            value=110,
        ),
        PilotOverrideRow(
            pilot_id=1,
            timer_uid="overlay_stub_timer",
            timer_uuid=ANY_TIMER_UUID,
            node_index=ANY_NODE_INDEX,
            name="profile",
            value="indoor",
        ),
        # Tier 1: pilot("", node_index=1)
        PilotOverrideRow(
            pilot_id=1,
            timer_uid="overlay_stub_timer",
            timer_uuid=ANY_TIMER_UUID,
            node_index=1,
            name="rssi_min",
            value=120,
        ),
        # Tier 2: pilot(timer_a, -1)
        PilotOverrideRow(
            pilot_id=1,
            timer_uid="overlay_stub_timer",
            timer_uuid=timer_a.hex,
            node_index=ANY_NODE_INDEX,
            name="rssi_min",
            value=130,
        ),
        # Tier 3: pilot(timer_a, node_index=1) -> stale choice falls back to Tier 0!
        PilotOverrideRow(
            pilot_id=1,
            timer_uid="overlay_stub_timer",
            timer_uuid=timer_a.hex,
            node_index=1,
            name="profile",
            value="removed_choice",
        ),
        PilotOverrideRow(
            pilot_id=1,
            timer_uid="overlay_stub_timer",
            timer_uuid=timer_a.hex,
            node_index=1,
            name="rssi_min",
            value=140,
        ),
    )
    slot_rows = (
        # Unrelated slot / NONE field
        SlotOverrideRow(
            slot_id=99,
            timer_uid="overlay_stub_timer",
            timer_uuid=ANY_TIMER_UUID,
            name="transponder",
            value=777,
        ),
        SlotOverrideRow(
            slot_id=10,
            timer_uid="overlay_stub_timer",
            timer_uuid=ANY_TIMER_UUID,
            name="frequency",
            value=5700,
        ),
        # Tier 4: slot("",)
        SlotOverrideRow(
            slot_id=10,
            timer_uid="overlay_stub_timer",
            timer_uuid=ANY_TIMER_UUID,
            name="transponder",
            value=222,
        ),
        # Tier 5: slot(timer_a) -> out-of-range int falls back to Tier 3 (140)
        SlotOverrideRow(
            slot_id=10,
            timer_uid="overlay_stub_timer",
            timer_uuid=timer_a.hex,
            name="rssi_min",
            value=9999,
        ),
        SlotOverrideRow(
            slot_id=10,
            timer_uid="overlay_stub_timer",
            timer_uuid=timer_b.hex,
            name="transponder",
            value=333,
        ),
    )

    binding = HeatSlotBinding(slot_id=10, pilot_id=1, node_index=1)
    snapshot = HeatOverlaySnapshot(
        heat_id=1,
        slots_by_node={1: binding},
        pilot_overrides=pilot_rows,
        slot_overrides=slot_rows,
    )
    resolved = resolve_node_overlay(
        spec=spec,
        timer_uuid=timer_a,
        binding=binding,
        snapshot=snapshot,
        resolved_choices=choices,
    )

    assert dict(resolved.values) == {
        "transponder": 222,
        "rssi_min": 140,
        "profile": "indoor",
    }
    assert resolved.overlaid_fields == frozenset({"transponder", "rssi_min", "profile"})

    empty_resolved = resolve_node_overlay(
        spec=spec,
        timer_uuid=timer_a,
        binding=binding,
        snapshot=HeatOverlaySnapshot(
            heat_id=1,
            slots_by_node={1: binding},
            pilot_overrides=(),
            slot_overrides=(),
        ),
        resolved_choices=choices,
    )
    assert empty_resolved.values == {}
    assert empty_resolved.overlaid_fields == frozenset()


def test_resolve_effective_and_merge_hardware_baseline() -> None:
    """resolve_effective_node_settings and merge_hardware_baseline handle diffs."""
    baseline = _ChoiceOverlayNodeSettings()

    same, changed = resolve_effective_node_settings(baseline, None)
    assert same is baseline
    assert changed == frozenset()

    empty_overlay = ResolvedNodeOverlay(values={}, overlaid_fields=frozenset())
    same_empty, changed_empty = resolve_effective_node_settings(baseline, empty_overlay)
    assert same_empty is baseline
    assert changed_empty == frozenset()

    overlay = ResolvedNodeOverlay(
        values={"rssi_min": 175},
        overlaid_fields=frozenset({"rssi_min"}),
    )
    effective, changed_eff = resolve_effective_node_settings(baseline, overlay)
    assert effective.rssi_min == 175
    assert changed_eff == frozenset({"rssi_min"})

    # No non-overlaid hardware changes -> returns baseline unchanged
    assert (
        merge_hardware_baseline(baseline, effective, frozenset({"rssi_min"}))
        is baseline
    )

    # Non-overlaid field changed on hardware -> merged into baseline; overlaid preserved
    hw_changed = _ChoiceOverlayNodeSettings(frequency=5840, rssi_min=175)
    merged = merge_hardware_baseline(baseline, hw_changed, frozenset({"rssi_min"}))
    assert merged.frequency == 5840
    assert merged.rssi_min == 100


@pytest.mark.usefixtures("database_init")
async def test_overlay_crud_and_snapshot_offline(basic_heat: Heat) -> None:
    """Pilot/slot overlay CRUD and heat snapshot work offline via TimerRegistry."""
    ctx.timer_registry.register(_OverlayStubTimer)
    pilot = await Pilot.create(callsign="Ace")
    slot = await Slot.create(heat=basic_heat, index=2, pilot=pilot)
    timer_uuid = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")

    with pytest.raises(LookupError, match="Heat with id=99999"):
        await load_heat_overlay_snapshot(99999)

    with pytest.raises(LookupError, match="Pilot with id=99999"):
        await set_pilot_overrides(99999, "overlay_stub_timer", {"rssi_min": 150})

    with pytest.raises(LookupError, match="Slot with id=99999"):
        await set_slot_overrides(99999, "overlay_stub_timer", {"rssi_min": 150})

    with pytest.raises(KeyError):
        await set_pilot_overrides(pilot.id, "missing_timer", {"rssi_min": 150})

    with pytest.raises(ValueError, match="node_index must be >= 0"):
        await get_pilot_overrides(pilot.id, "overlay_stub_timer", node_index=-1)

    with pytest.raises(ValueError, match="node_index must be >= 0"):
        await set_pilot_overrides(pilot.id, "overlay_stub_timer", {}, node_index=-1)

    with pytest.raises(ValueError, match="node_index must be >= 0"):
        await delete_pilot_overrides(pilot.id, "overlay_stub_timer", node_index=-1)

    # Empty updates still validate timer_uid
    await set_pilot_overrides(pilot.id, "overlay_stub_timer", {})
    await set_slot_overrides(slot.id, "overlay_stub_timer", {})

    # Upsert create + update
    await set_pilot_overrides(
        pilot.id,
        "overlay_stub_timer",
        {"transponder": 42, "rssi_min": 130},
    )
    await set_pilot_overrides(
        pilot.id,
        "overlay_stub_timer",
        {"rssi_min": 135, "profile": "indoor"},
    )
    await set_pilot_overrides(
        pilot.id,
        "overlay_stub_timer",
        {"rssi_min": 145},
        timer_uuid=timer_uuid,
        node_index=2,
    )
    await set_slot_overrides(
        slot.id,
        "overlay_stub_timer",
        {"transponder": 99},
    )
    await set_slot_overrides(
        slot.id,
        "overlay_stub_timer",
        {"transponder": 100},
    )

    assert await get_pilot_overrides(pilot.id, "overlay_stub_timer") == {
        "transponder": 42,
        "rssi_min": 135,
        "profile": "indoor",
    }
    assert await get_slot_overrides(slot.id, "overlay_stub_timer") == {
        "transponder": 100,
    }

    snapshot = await load_heat_overlay_snapshot(basic_heat.id)
    assert snapshot.heat_id == basic_heat.id
    assert dict(snapshot.slot_id_by_node()) == {2: slot.id}
    assert snapshot.slots_by_node[2] == HeatSlotBinding(
        slot_id=slot.id, pilot_id=pilot.id, node_index=2
    )
    assert len(snapshot.pilot_overrides) == 4
    assert len(snapshot.slot_overrides) == 1

    # Empty field_names delete is a no-op
    assert await delete_pilot_overrides(pilot.id, "overlay_stub_timer", ()) == 0
    assert await delete_slot_overrides(slot.id, "overlay_stub_timer", ()) == 0

    # Selective & full delete
    assert (
        await delete_pilot_overrides(pilot.id, "overlay_stub_timer", ("profile",)) == 1
    )
    assert await delete_pilot_overrides(pilot.id, "overlay_stub_timer") == 2
    assert await delete_slot_overrides(slot.id, "overlay_stub_timer") == 1

    # Empty heat snapshot
    empty_heat = await Heat.create(round=await basic_heat.round, heat_num=99)
    empty_snap = await load_heat_overlay_snapshot(empty_heat.id)
    assert empty_snap.slots_by_node == {}
    assert empty_snap.pilot_overrides == ()
    assert empty_snap.slot_overrides == ()


class _LiveOverlayTimer:
    """Stateful fake timer tracking hardware nodes and emitting notify_nodes_changed."""

    __meta__: ClassVar[TimerMeta] = TimerMeta(
        uid="live_overlay_timer",
        display_name_key=LocalizationKey("live_overlay_timer"),
        node_settings=_ChoiceOverlayNodeSettings,
    )

    instances: ClassVar[list[_LiveOverlayTimer]] = []

    def __init__(self, config: EmptyConfig, emitter: TimerEmitter) -> None:
        self._config = config
        self.emitter = emitter
        self._status = ConnectionStatus.CONNECTED
        self._timer_settings = EmptyTimerSettings()
        self._nodes: list[_ChoiceOverlayNodeSettings] = [
            _ChoiceOverlayNodeSettings(frequency=5658 + idx * 37) for idx in range(4)
        ]
        self.apply_calls: list[tuple[int, frozenset[str]]] = []
        self.notify_on_apply = False
        _LiveOverlayTimer.instances.append(self)

    @property
    def connection_status(self) -> ConnectionStatus:
        return self._status

    @property
    def timer_settings(self) -> EmptyTimerSettings:
        return self._timer_settings

    @property
    def nodes(self) -> tuple[_ChoiceOverlayNodeSettings, ...]:
        return tuple(self._nodes)

    async def start(self) -> None:
        self.emitter.set_connection_status(ConnectionStatus.CONNECTED)

    async def shutdown(self) -> None:
        self._status = ConnectionStatus.DISCONNECTED

    async def apply_timer_settings(
        self, settings: EmptyTimerSettings, changed: frozenset[str]
    ) -> None:
        _ = changed
        self._timer_settings = settings

    async def apply_node_settings(
        self,
        node_index: int,
        settings: _ChoiceOverlayNodeSettings,
        changed: frozenset[str],
    ) -> None:
        self.apply_calls.append((node_index, changed))
        self._nodes[node_index] = settings

        if self.notify_on_apply:
            self.emitter.notify_nodes_changed()

    def push_hardware_node(
        self, node_index: int, node: _ChoiceOverlayNodeSettings
    ) -> None:
        self._nodes[node_index] = node
        self.emitter.notify_nodes_changed()

    def append_hardware_node(self, node: _ChoiceOverlayNodeSettings) -> None:
        self._nodes.append(node)
        self.emitter.notify_nodes_changed()


def _read_ui_node_values(node_index: int) -> dict[str, object]:
    """Read current UI element values for `node_index` on the timers page."""
    token = ctx.user_permissions_ctx.set(frozenset({SystemPerms.TIMERS_READ}))
    try:
        root_ids = list(
            ctx.ui_registry.mappings_to_message().mapping[TIMERS_PAGE_NAME].element_ids
        )
    finally:
        ctx.user_permissions_ctx.reset(token)

    assert len(root_ids) == 1
    timer_tree = ctx.ui_registry.get_tree(root_ids[0])
    assert timer_tree is not None
    node_trees = [el for el in timer_tree if isinstance(el, UIElementTree)]
    node_tree = node_trees[node_index]
    values: dict[str, object] = {}

    for el in node_tree:
        if isinstance(el, UIValueField):
            key = el.label.key if isinstance(el.label, LocalizationKey) else el.label
            values[key] = el.value

    return values


@pytest.mark.usefixtures("database_init")
async def test_vertical_slice_heat_load_baseline_ui_and_hardware_sync(
    basic_round: Round,
) -> None:
    """Loading a heat overlays hardware while keeping system.db & Timers UI baseline."""
    _LiveOverlayTimer.instances.clear()
    ctx.timer_registry.register(_LiveOverlayTimer)
    ctx.timer_manager.start()

    pilot_a = await Pilot.create(callsign="Alpha")
    pilot_b = await Pilot.create(callsign="Bravo")
    heat_4 = await Heat.create(round=basic_round, heat_num=10)
    slot_a = await Slot.create(heat=heat_4, index=0, pilot=pilot_a)
    await Slot.create(heat=heat_4, index=1, pilot=pilot_b)

    await set_pilot_overrides(
        pilot_a.id,
        "live_overlay_timer",
        {"transponder": 111, "rssi_min": 150, "profile": "indoor"},
    )
    await set_slot_overrides(slot_a.id, "live_overlay_timer", {"rssi_min": 165})
    await set_pilot_overrides(
        pilot_b.id, "live_overlay_timer", {"rssi_min": 180}, node_index=1
    )

    try:
        timer_id = await ctx.timer_manager.create_timer("live_overlay_timer")
        hw = _LiveOverlayTimer.instances[-1]
        hw.notify_on_apply = True  # Verify re-entrancy guard prevents feedback loop

        await ctx.race_manager.load_heat(heat_4.id)

        # Hardware has effective overlaid values
        assert hw.nodes[0].transponder == 111
        assert hw.nodes[0].rssi_min == 165
        assert hw.nodes[0].profile == "indoor"
        assert hw.nodes[0].frequency == 5658
        assert hw.nodes[1].rssi_min == 180

        # system.db and Timers UI still reflect baseline values
        persisted = (await load_persisted_timers())[0]
        assert persisted.node_settings[0]["rssi_min"] == 100
        assert persisted.node_settings[0]["transponder"] == 0
        ui_node_0 = _read_ui_node_values(0)
        assert ui_node_0["rssi_min"] == 100
        assert ui_node_0["transponder"] == 0
        assert ui_node_0["freq"] == 5658

        # Editing overlaid baseline field updates system.db + UI, not hardware
        await ctx.timer_manager.update_node_settings(timer_id, 0, {"rssi_min": 120})
        persisted = (await load_persisted_timers())[0]
        assert persisted.node_settings[0]["rssi_min"] == 120
        assert _read_ui_node_values(0)["rssi_min"] == 120
        assert hw.nodes[0].rssi_min == 165

        # Editing non-overlaid baseline field updates system.db + UI AND hardware
        await ctx.timer_manager.update_node_settings(timer_id, 0, {"frequency": 5695})
        persisted = (await load_persisted_timers())[0]
        assert persisted.node_settings[0]["frequency"] == 5695
        assert _read_ui_node_values(0)["freq"] == 5695
        assert hw.nodes[0].frequency == 5695

        # Hardware push: non-overlaid frequency persists; overlaid rssi_min does not
        hw.push_hardware_node(
            0,
            _ChoiceOverlayNodeSettings(
                frequency=5732, transponder=111, rssi_min=199, profile="indoor"
            ),
        )
        await ctx.timer_manager.wait_for_persistence()
        persisted = (await load_persisted_timers())[0]
        assert persisted.node_settings[0]["frequency"] == 5732
        assert persisted.node_settings[0]["rssi_min"] == 120
        assert _read_ui_node_values(0)["freq"] == 5732
        assert _read_ui_node_values(0)["rssi_min"] == 120
    finally:
        await ctx.timer_manager.shutdown()


@pytest.mark.usefixtures("database_init")
async def test_vertical_slice_heat_swap_and_unload_reverts_to_baseline(
    basic_round: Round,
) -> None:
    """Swapping 4-slot -> 2-slot heat and unloading reverts unslotted nodes."""
    _LiveOverlayTimer.instances.clear()
    ctx.timer_registry.register(_LiveOverlayTimer)
    ctx.timer_manager.start()

    pilot_a = await Pilot.create(callsign="Alpha")
    pilot_b = await Pilot.create(callsign="Bravo")
    heat_4 = await Heat.create(round=basic_round, heat_num=12)
    slot_a = await Slot.create(heat=heat_4, index=0, pilot=pilot_a)
    await Slot.create(heat=heat_4, index=1, pilot=pilot_b)
    slot_c = await Slot.create(
        heat=heat_4, index=2, pilot=await Pilot.create(callsign="Charlie")
    )
    slot_d = await Slot.create(
        heat=heat_4, index=3, pilot=await Pilot.create(callsign="Delta")
    )

    heat_2 = await Heat.create(round=basic_round, heat_num=13)
    await Slot.create(heat=heat_2, index=0, pilot=pilot_a)
    await Slot.create(heat=heat_2, index=1, pilot=pilot_b)

    await set_pilot_overrides(
        pilot_a.id,
        "live_overlay_timer",
        {"transponder": 111, "rssi_min": 150, "profile": "indoor"},
    )
    await set_slot_overrides(slot_a.id, "live_overlay_timer", {"rssi_min": 165})
    await set_pilot_overrides(
        pilot_b.id, "live_overlay_timer", {"rssi_min": 180}, node_index=1
    )
    await set_slot_overrides(slot_c.id, "live_overlay_timer", {"transponder": 333})
    await set_slot_overrides(slot_d.id, "live_overlay_timer", {"transponder": 444})

    try:
        await ctx.timer_manager.create_timer("live_overlay_timer")
        hw = _LiveOverlayTimer.instances[-1]

        await ctx.race_manager.load_heat(heat_4.id)
        assert hw.nodes[0].rssi_min == 165
        assert hw.nodes[2].transponder == 333
        assert hw.nodes[3].transponder == 444

        # Heat swap (4-slot -> 2-slot) keeps nodes 0-1 overlaid and reverts nodes 2-3
        await ctx.race_manager.load_heat(heat_2.id)
        assert hw.nodes[0].rssi_min == 150
        assert hw.nodes[0].transponder == 111
        assert hw.nodes[1].rssi_min == 180
        assert hw.nodes[2].transponder == 0
        assert hw.nodes[3].transponder == 0

        # Unload reverts all overlaid nodes back to system.db baseline
        await ctx.race_manager.unload_heat()
        assert hw.nodes[0].transponder == 0
        assert hw.nodes[0].rssi_min == 100
        assert hw.nodes[0].profile == "default"
        assert hw.nodes[1].rssi_min == 100
    finally:
        await ctx.timer_manager.shutdown()


@pytest.mark.usefixtures("database_init")
async def test_live_overlay_mutations_during_racing_and_paused(
    basic_slot: Slot,
) -> None:
    """Pilot and slot overlay updates/deletes push immediately while RACING/PAUSED."""
    _LiveOverlayTimer.instances.clear()
    ctx.timer_registry.register(_LiveOverlayTimer)
    ctx.ruleset_registry.register(MostProgressRuleset)
    race_format = await RaceFormat.create(
        name="overlay-race",
        stage_time_sec=0,
        random_stage_delay=0,
        unlimited_time=True,
        race_time_sec=10,
        overtime_sec=0,
        ruleset_id="most_progress",
    )
    await race_format.fetch_related("ruleset_fields")
    ctx.timer_manager.start()

    pilot = await basic_slot.pilot
    heat = await basic_slot.heat
    started = asyncio.Event()

    async def _on_start(_data: object) -> None:
        started.set()

    ctx.event_broker.register_event_callback(_on_start, EventID.EVENT_RACE_START)

    try:
        timer_id = await ctx.timer_manager.create_timer("live_overlay_timer")
        hw = _LiveOverlayTimer.instances[-1]
        await ctx.race_manager.load_heat(heat.id)

        ctx.race_manager.schedule_race(
            race_format, assigned_start=time.monotonic() + 0.01
        )
        await asyncio.wait_for(started.wait(), timeout=2.0)
        assert ctx.race_manager.status is RaceStatus.RACING

        await ctx.timer_manager.set_pilot_node_overrides(
            pilot.id, "live_overlay_timer", {"rssi_min": 145}, timer_uuid=timer_id
        )
        assert hw.nodes[0].rssi_min == 145

        ctx.race_manager.pause_race()
        assert ctx.race_manager.status is RaceStatus.PAUSED

        await ctx.timer_manager.set_slot_node_overrides(
            basic_slot.id, "live_overlay_timer", {"rssi_min": 175}
        )
        assert hw.nodes[0].rssi_min == 175

        deleted = await ctx.timer_manager.delete_slot_node_overrides(
            basic_slot.id, "live_overlay_timer"
        )
        assert deleted == 1
        assert hw.nodes[0].rssi_min == 145

        deleted_pilot = await ctx.timer_manager.delete_pilot_node_overrides(
            pilot.id, "live_overlay_timer", timer_uuid=timer_id
        )
        assert deleted_pilot == 1
        assert hw.nodes[0].rssi_min == 100

        # system.db baseline untouched
        persisted = (await load_persisted_timers())[0]
        assert persisted.node_settings[0]["rssi_min"] == 100
    finally:
        if ctx.race_manager.status not in (RaceStatus.READY, RaceStatus.STOPPED):
            ctx.race_manager.stop_race()
        await ctx.timer_manager.shutdown()


@pytest.mark.usefixtures("database_init")
async def test_late_discovered_nodes_and_new_timers_receive_active_overlays(
    basic_round: Round,
) -> None:
    """Late-discovered nodes and timers added mid-heat receive baseline + overlay."""
    _LiveOverlayTimer.instances.clear()
    ctx.timer_registry.register(_LiveOverlayTimer)
    ctx.timer_manager.start()

    pilot_4 = await Pilot.create(callsign="Echo")
    pilot_5 = await Pilot.create(callsign="Foxtrot")
    heat = await Heat.create(round=basic_round, heat_num=20)
    await Slot.create(heat=heat, index=4, pilot=pilot_4)
    await Slot.create(heat=heat, index=5, pilot=pilot_5)

    await set_pilot_overrides(pilot_4.id, "live_overlay_timer", {"rssi_min": 210})
    await set_pilot_overrides(pilot_5.id, "live_overlay_timer", {"rssi_min": 220})

    try:
        # Create timer and seed a pending system.db baseline for node 4
        timer_id = await ctx.timer_manager.create_timer("live_overlay_timer")
        await save_node_settings(
            timer_id,
            4,
            _ChoiceOverlayNodeSettings(frequency=5917, rssi_min=90),
        )
        # Re-create via shutdown + restore_timers so node 4 is pending
        await ctx.timer_manager.shutdown()
        ctx.timer_manager.start()
        await ctx.timer_manager.restore_timers()
        hw = _LiveOverlayTimer.instances[-1]

        # Load heat while node 4 is pending, then discover node 4 and node 5
        await ctx.race_manager.load_heat(heat.id)
        hw.append_hardware_node(_ChoiceOverlayNodeSettings())
        hw.append_hardware_node(_ChoiceOverlayNodeSettings(frequency=5954))
        await ctx.timer_manager.wait_for_persistence()

        # Node 4 has restored baseline frequency (5917) + overlaid rssi_min (210)
        assert hw.nodes[4].frequency == 5917
        assert hw.nodes[4].rssi_min == 210
        # Node 5 has hardware frequency (5954) + overlaid rssi_min (220)
        assert hw.nodes[5].frequency == 5954
        assert hw.nodes[5].rssi_min == 220

        # system.db preserves baselines (90 and 100), not overlaid values
        persisted = (await load_persisted_timers())[0]
        assert persisted.node_settings[4]["rssi_min"] == 90
        assert persisted.node_settings[5]["rssi_min"] == 100

        # Creating a new timer while heat is loaded also applies active overlays
        await set_pilot_overrides(pilot_4.id, "live_overlay_timer", {"rssi_min": 215})
        # Use a 2-slot heat for node 0 on a newly created timer
        pilot_0 = await Pilot.create(callsign="AlphaNew")
        heat_0 = await Heat.create(round=basic_round, heat_num=21)
        await Slot.create(heat=heat_0, index=0, pilot=pilot_0)
        await set_pilot_overrides(pilot_0.id, "live_overlay_timer", {"rssi_min": 185})
        await ctx.race_manager.load_heat(heat_0.id)
        await ctx.timer_manager.create_timer("live_overlay_timer")
        hw2 = _LiveOverlayTimer.instances[-1]
        assert hw2.nodes[0].rssi_min == 185
    finally:
        await ctx.timer_manager.shutdown()
