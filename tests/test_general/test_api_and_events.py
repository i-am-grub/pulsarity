"""Tests for public plugin API wrappers and client/server event models."""

import ast
import importlib
import inspect
import math
import pkgutil
import uuid
from pathlib import Path
from typing import Any

import pytest
from pulsarity import api
from pulsarity._core import ctx
from pulsarity._core import fields as core_fields
from pulsarity._core._protobuf.websocket_pb2 import (
    EventID,
    HeartbeatData,
    WebsocketEvent,
)
from pulsarity._core.events import client as client_events
from pulsarity._core.events import server as server_events
from pulsarity._core.race.ruleset import (
    RaceRuleset,
    RulesetCustomFields,
    RulesetMeta,
    SafeRaceFormat,
    SlotResult,
    register_ruleset,
)
from pulsarity._core.timing_interface.timer_interface import (
    ConnectionStatus,
    FullLapData,
    TimerMode,
)
from pulsarity._core.user_interface.elements import UIButtonField
from pulsarity.api import events as api_events
from pulsarity.api import fields as api_fields
from pulsarity.api import ruleset as api_ruleset
from pulsarity.api import timing as api_timing
from pulsarity.api import utils as api_utils


async def test_api_events_register_and_decorator_pass_kwargs() -> None:
    """api.events wrappers invoke callbacks concurrently with default_kwargs."""
    seen: list[tuple[str, object]] = []

    async def direct_cb(data: dict[str, object]) -> None:
        seen.append(("direct", data["tag"]))

    @api_events.register_as_callback(
        EventID.EVENT_STARTUP, default_kwargs={"tag": "dec"}
    )
    async def decorated_cb(data: dict[str, object]) -> None:
        seen.append(("decorated", data["tag"]))

    api_events.register_event_callback(
        direct_cb,
        EventID.EVENT_STARTUP,
        default_kwargs={"tag": "dir"},
    )

    await ctx.event_broker.trigger(server_events.ServerStartup())

    assert sorted(seen) == [("decorated", "dec"), ("direct", "dir")]


async def test_api_events_unregister_stops_callback() -> None:
    """unregister_event_callback prevents subsequent invocations."""
    seen: list[str] = []

    async def callback(_data: dict[str, object]) -> None:
        seen.append("called")

    api_events.register_event_callback(callback, EventID.EVENT_STARTUP)
    api_events.unregister_event_callback(callback, EventID.EVENT_STARTUP)

    await ctx.event_broker.trigger(server_events.ServerStartup())

    assert seen == []


def test_api_events_rejects_sync_callbacks() -> None:
    """register_event_callback and register_as_callback reject sync functions."""

    def sync_cb(_data: dict[str, object]) -> None:
        pass

    with pytest.raises(TypeError, match="async coroutine functions"):
        api_events.register_event_callback(sync_cb, EventID.EVENT_STARTUP)  # ty: ignore[invalid-argument-type]

    with pytest.raises(TypeError, match="async coroutine functions"):
        api_events.register_as_callback(EventID.EVENT_STARTUP)(sync_cb)  # ty: ignore[invalid-argument-type]


async def test_api_events_priority_ordering_and_validation() -> None:
    """api.events priority runs CRITICAL before NORMAL and rejects invalid tiers."""
    order: list[str] = []

    @api_events.register_as_callback(
        EventID.EVENT_STARTUP,
        priority=api_events.CallbackPriority.NORMAL,
    )
    async def normal_cb(_data: dict[str, object]) -> None:
        order.append("normal")

    async def critical_cb(_data: dict[str, object]) -> None:
        order.append("critical")

    api_events.register_event_callback(
        critical_cb,
        EventID.EVENT_STARTUP,
        priority=api_events.CallbackPriority.CRITICAL,
    )

    with pytest.raises(TypeError, match="CallbackPriority"):
        api_events.register_event_callback(
            normal_cb,
            EventID.EVENT_SHUTDOWN,
            priority="critical",  # ty: ignore[invalid-argument-type]
        )

    await ctx.event_broker.trigger(server_events.ServerStartup())
    assert order == ["critical", "normal"]


def test_api_fields_reexports_public_contract_without_core_internals() -> None:
    """pulsarity.api.fields exports every symbol in __all__ and hides internals."""
    expected = (
        "ChoiceProvider",
        "FieldChoice",
        "TextFormat",
        "bool_field",
        "choice_field",
        "date_field",
        "datetime_field",
        "enum_field",
        "field_schema",
        "float_field",
        "int_field",
        "str_field",
        "time_field",
    )
    assert api_fields.__all__ == expected
    for name in expected:
        assert hasattr(api_fields, name), f"Missing exported symbol: {name}"

    assert api_fields.field_schema is core_fields.field_schema
    assert api_fields.bool_field is core_fields.bool_field
    assert api_fields.int_field is core_fields.int_field
    assert api_fields.float_field is core_fields.float_field
    assert api_fields.str_field is core_fields.str_field
    assert api_fields.date_field is core_fields.date_field
    assert api_fields.time_field is core_fields.time_field
    assert api_fields.datetime_field is core_fields.datetime_field
    assert api_fields.enum_field is core_fields.enum_field
    assert api_fields.choice_field is core_fields.choice_field
    assert api_fields.TextFormat is core_fields.TextFormat

    removed_and_internal = (
        "BoolFieldSpec",
        "IntFieldSpec",
        "FloatFieldSpec",
        "StrFieldSpec",
        "DateFieldSpec",
        "TimeFieldSpec",
        "DatetimeFieldSpec",
        "EnumFieldSpec",
        "ChoiceFieldSpec",
        "FieldSpec",
        "FieldSchema",
        "ChoiceValue",
        "FieldValue",
        "validate_field_value",
        "build_schema_instance",
        "apply_schema_updates",
        "get_field_specs",
        "is_field_schema",
        "resolve_field_choices",
        "resolve_schema_choices",
        "validate_schema_values",
        "has_dynamic_choices",
    )
    for name in removed_and_internal:
        assert not hasattr(api_fields, name), f"Unexpected exposed symbol: {name}"


def test_api_timing_reexports_public_contract_without_core_internals() -> None:
    """pulsarity.api.timing exports every symbol in __all__ and hides managers."""
    expected = (
        "ConnectionStatus",
        "EmptyConfig",
        "EmptyNodeSettings",
        "EmptyTimerSettings",
        "NodeFieldOptions",
        "NodeSettings",
        "OverlayScope",
        "TimerConfig",
        "TimerEmitter",
        "TimerInterface",
        "TimerMeta",
        "TimerSettings",
        "node_action",
        "register_timer",
        "timer_action",
    )
    assert api_timing.__all__ == expected
    for name in expected:
        assert hasattr(api_timing, name), f"Missing exported symbol: {name}"

    assert api_timing.ConnectionStatus is ConnectionStatus

    removed_and_internal = (
        "ActionSpec",
        "FullSignalData",
        "FullLapData",
        "TimerMode",
        "TimerInterfaceManager",
        "TimerRegistry",
        "_TimerSink",
        "field_schema",
    )
    for name in removed_and_internal:
        assert not hasattr(api_timing, name), f"Unexpected exposed symbol: {name}"


def test_api_ruleset_reexports_public_contract_without_core_internals() -> None:
    """pulsarity.api.ruleset exports every symbol in __all__ and hides managers."""
    expected = (
        "CombinedMetrics",
        "ConsecutiveMetric",
        "FullLapData",
        "RaceRuleset",
        "RulesetCustomFields",
        "RulesetMeta",
        "SafeRaceFormat",
        "SlotResult",
        "SoloLapsManager",
        "SoloResultData",
        "SoloRuleset",
        "SoloRulesetFields",
        "TimerMode",
        "calculate_average_lap_time_ms",
        "calculate_combined_metrics",
        "calculate_fastest_consecutive_metric",
        "calculate_fastest_time_ms",
        "calculate_num_laps",
        "calculate_total_time_ms",
        "register_ruleset",
    )
    assert api_ruleset.__all__ == expected
    for name in expected:
        assert hasattr(api_ruleset, name), f"Missing exported symbol: {name}"

    assert api_ruleset.RaceRuleset is RaceRuleset
    assert api_ruleset.RulesetCustomFields is RulesetCustomFields
    assert api_ruleset.RulesetMeta is RulesetMeta
    assert api_ruleset.SafeRaceFormat is SafeRaceFormat
    assert api_ruleset.SlotResult is SlotResult
    assert api_ruleset.register_ruleset is register_ruleset
    assert api_ruleset.FullLapData is FullLapData
    assert api_ruleset.TimerMode is TimerMode

    removed_and_internal = (
        "field_schema",
        "bool_field",
        "int_field",
        "date_field",
        "TextFormat",
        "RulesetRegistry",
    )
    for name in removed_and_internal:
        assert not hasattr(api_ruleset, name), f"Unexpected exposed symbol: {name}"


def test_api_events_reexports_public_contract_without_core_internals() -> None:
    """pulsarity.api.events exports every symbol in __all__ and hides internals."""
    expected = (
        "CallbackPriority",
        "EventID",
        "register_as_callback",
        "register_event_callback",
        "unregister_event_callback",
    )
    assert api_events.__all__ == expected
    for name in expected:
        assert hasattr(api_events, name), f"Missing exported symbol: {name}"

    assert "EventBroker" not in api_events.__all__
    assert "EvtPriority" not in api_events.__all__
    assert not hasattr(api_events, "EvtPriority")
    assert not hasattr(api_events, "EventCallback")


def test_api_utils_reexports_public_contract_without_core_internals() -> None:
    """pulsarity.api.utils exports every symbol in __all__ and hides internals."""
    expected = (
        "ValueSortedDict",
        "run_coroutine_from_thread",
        "run_in_compute_pool",
    )
    assert api_utils.__all__ == expected
    for name in expected:
        assert hasattr(api_utils, name), f"Missing exported symbol: {name}"

    assert not hasattr(api_utils, "ensure_async")
    assert not hasattr(api_utils, "create_compute_executor")


async def test_client_heartbeat_echoes_event_id_and_uuid() -> None:
    """ClientHeartbeat.execute sends a matching heartbeat frame over the websocket."""
    sent: list[bytes] = []

    class _FakeWebsocket:
        async def send_bytes(self, data: bytes) -> None:
            sent.append(data)

    fake_ws: Any = _FakeWebsocket()
    hb_uuid = uuid.uuid4()
    ws_token = ctx.websocket_ctx.set(fake_ws)
    try:
        hb = client_events.ClientHeartbeat.from_ws_event(
            WebsocketEvent(uuid=hb_uuid.bytes, event_id=EventID.EVENT_HEARTBEAT)
        )
        await hb.execute()
    finally:
        ctx.websocket_ctx.reset(ws_token)

    assert len(sent) == 1
    decoded = WebsocketEvent.FromString(sent[0])
    assert decoded.event_id == EventID.EVENT_HEARTBEAT
    assert uuid.UUID(bytes=decoded.uuid) == hb_uuid


async def test_client_server_shutdown_sets_shutdown_event() -> None:
    """ClientServerShutdown.execute signals application shutdown without restart."""
    evt = client_events.ClientServerShutdown.from_ws_event(
        WebsocketEvent(uuid=uuid.uuid4().bytes, event_id=EventID.EVENT_SHUTDOWN)
    )
    assert not ctx.shutdown_app.is_set()

    await evt.execute()

    assert ctx.shutdown_app.is_set()
    assert ctx.restart_app is False


async def test_client_server_restart_sets_restart_and_shutdown() -> None:
    """ClientServerRestart.execute sets both restart_app and shutdown_app."""
    evt = client_events.ClientServerRestart.from_ws_event(
        WebsocketEvent(uuid=uuid.uuid4().bytes, event_id=EventID.EVENT_RESTART)
    )

    await evt.execute()

    assert ctx.restart_app is True
    assert ctx.shutdown_app.is_set()


@pytest.mark.parametrize(
    ("event_cls", "server_evt", "expected_pilot_id"),
    [
        pytest.param(
            client_events.ClientPilotAdd,
            server_events.PilotAdd(pilot_id=10),
            10,
            id="pilot-add",
        ),
        pytest.param(
            client_events.ClientPilotAlter,
            server_events.PilotAlter(pilot_id=20),
            20,
            id="pilot-alter",
        ),
        pytest.param(
            client_events.ClientPilotDelete,
            server_events.PilotDelete(pilot_id=30),
            30,
            id="pilot-delete",
        ),
    ],
)
def test_client_pilot_events_parse_pilot_id(
    event_cls: type[
        client_events.ClientPilotAdd
        | client_events.ClientPilotAlter
        | client_events.ClientPilotDelete
    ],
    server_evt: server_events.ServerEventData,
    expected_pilot_id: int,
) -> None:
    """Client pilot events parse pilot_id and uuid from WebsocketEvent."""
    ws_msg = WebsocketEvent.FromString(server_evt.message_dump_protobuf())
    parsed = event_cls.from_ws_event(ws_msg)

    assert parsed.pilot_id == expected_pilot_id
    assert parsed.uuid == server_evt.uuid


@pytest.mark.parametrize(
    "evt",
    [
        pytest.param(server_events.ServerStartup(), id="server-startup"),
        pytest.param(server_events.ServerShutdown(), id="server-shutdown"),
        pytest.param(server_events.ServerRestart(), id="server-restart"),
        pytest.param(server_events.SystemHeartBeat(), id="system-heartbeat"),
        pytest.param(
            server_events.SystemPermissionUpdate(), id="system-permission-update"
        ),
        pytest.param(server_events.RaceSchedule(), id="race-schedule"),
        pytest.param(server_events.RaceStage(), id="race-stage"),
        pytest.param(server_events.RaceStart(), id="race-start"),
        pytest.param(server_events.RaceFinish(), id="race-finish"),
        pytest.param(server_events.RaceStop(), id="race-stop"),
        pytest.param(server_events.RacePause(), id="race-pause"),
        pytest.param(server_events.RaceResume(), id="race-resume"),
    ],
)
def test_server_events_serialize_event_id_and_uuid(
    evt: server_events.ServerEventData,
) -> None:
    """Server events serialize matching event_id and uuid into WebsocketEvent."""
    decoded = WebsocketEvent.FromString(evt.message_dump_protobuf())

    assert decoded.event_id == evt.event_id
    assert uuid.UUID(bytes=decoded.uuid) == evt.uuid


def test_server_payload_events_serialize_nested_fields() -> None:
    """Server events with nested payloads preserve their domain fields in protobuf."""
    button = UIButtonField(text="Go", callback=lambda: None)
    ui_evt = server_events.UIElementUpdate(ui_element=button)
    add_evt = server_events.PilotAdd(pilot_id=1)
    alter_evt = server_events.PilotAlter(pilot_id=2)
    delete_evt = server_events.PilotDelete(pilot_id=3)

    ui_decoded = WebsocketEvent.FromString(ui_evt.message_dump_protobuf())
    assert ui_decoded.event_id == EventID.EVENT_UI_ELEMENT_UPDATE
    assert uuid.UUID(bytes=ui_decoded.uuid) == ui_evt.uuid
    assert ui_decoded.ui_element_update.element_id == button.uid
    assert ui_decoded.ui_element_update.button.text.literal == "Go"

    assert (
        WebsocketEvent.FromString(add_evt.message_dump_protobuf()).pilot_add.pilot_id
        == 1
    )
    assert (
        WebsocketEvent.FromString(
            alter_evt.message_dump_protobuf()
        ).pilot_alter.pilot_id
        == 2
    )
    assert (
        WebsocketEvent.FromString(
            delete_evt.message_dump_protobuf()
        ).pilot_delete.pilot_id
        == 3
    )


async def test_client_heartbeat_with_timestamps_echoes_ntp_fields() -> None:
    """ClientHeartbeat echoes client_send_ms and records server_recv/send_ms."""
    sent_packets: list[bytes] = []

    class _FakeWebSocket:
        async def send_bytes(self, data: bytes) -> None:
            sent_packets.append(data)

    hb_uuid = uuid.uuid4()
    token = ctx.websocket_ctx.set(_FakeWebSocket())  # ty: ignore[invalid-argument-type]
    try:
        hb = client_events.ClientHeartbeat.from_ws_event(
            WebsocketEvent(
                uuid=hb_uuid.bytes,
                event_id=EventID.EVENT_HEARTBEAT,
                heartbeat=HeartbeatData(client_send_ms=1234.5),
            )
        )
        await hb.execute()
    finally:
        ctx.websocket_ctx.reset(token)

    assert len(sent_packets) == 1
    decoded = WebsocketEvent.FromString(sent_packets[0])
    assert decoded.event_id == EventID.EVENT_HEARTBEAT
    assert uuid.UUID(bytes=decoded.uuid) == hb_uuid
    assert decoded.WhichOneof("event_data") == "heartbeat"
    assert decoded.heartbeat.client_send_ms == 1234.5
    assert decoded.heartbeat.server_recv_ms > 0.0
    assert decoded.heartbeat.server_send_ms >= decoded.heartbeat.server_recv_ms


@pytest.mark.parametrize(
    "invalid_client_send_ms",
    [
        pytest.param(math.nan, id="nan"),
        pytest.param(math.inf, id="pos-inf"),
        pytest.param(-math.inf, id="neg-inf"),
        pytest.param(-1.0, id="negative"),
    ],
)
def test_client_heartbeat_rejects_invalid_timestamp(
    invalid_client_send_ms: float,
) -> None:
    """ClientHeartbeat.from_ws_event rejects non-finite or negative timestamps."""
    msg = WebsocketEvent(
        uuid=uuid.uuid4().bytes,
        event_id=EventID.EVENT_HEARTBEAT,
        heartbeat=HeartbeatData(client_send_ms=invalid_client_send_ms),
    )

    with pytest.raises(ValueError, match="client_send_ms"):
        client_events.ClientHeartbeat.from_ws_event(msg)


def test_server_heartbeat_and_race_stage_protobuf_roundtrip() -> None:
    """SystemHeartBeat and RaceStage serialize their optional/timing payloads."""
    plain_hb = server_events.SystemHeartBeat()
    plain_decoded = WebsocketEvent.FromString(plain_hb.message_dump_protobuf())
    assert plain_decoded.WhichOneof("event_data") is None

    sync_hb = server_events.SystemHeartBeat(
        client_send_ms=10.0, server_recv_ms=20.0, server_send_ms=21.0
    )
    sync_decoded = WebsocketEvent.FromString(sync_hb.message_dump_protobuf())
    assert sync_decoded.WhichOneof("event_data") == "heartbeat"
    assert sync_decoded.heartbeat.client_send_ms == 10.0
    assert sync_decoded.heartbeat.server_recv_ms == 20.0
    assert sync_decoded.heartbeat.server_send_ms == 21.0

    stage_evt = server_events.RaceStage(
        stage_start_ms=5000.0,
        target_start_ms=8500.0,
        stage_time_sec=3,
        random_stage_delay_ms=500,
    )
    stage_decoded = WebsocketEvent.FromString(stage_evt.message_dump_protobuf())
    assert stage_decoded.WhichOneof("event_data") == "race_stage"
    assert stage_decoded.race_stage.stage_start_ms == 5000.0
    assert stage_decoded.race_stage.target_start_ms == 8500.0
    assert stage_decoded.race_stage.stage_time_sec == 3
    assert stage_decoded.race_stage.random_stage_delay_ms == 500


def test_api_modules_are_self_describing_without_runtime_doc_patching() -> None:
    """Every pulsarity.api module is self-describing and free of __doc__ patching."""
    api_doc = inspect.getdoc(api)
    assert api_doc is not None
    assert "pulsarity docs" in api_doc
    assert "pulsarity skill" in api_doc
    assert "register" in api_doc.lower()

    api_dir = Path(api.__file__).parent
    submodules = list(pkgutil.iter_modules(api.__path__, f"{api.__name__}."))
    assert submodules

    for modinfo in submodules:
        topic = modinfo.name.rsplit(".", maxsplit=1)[-1]
        assert modinfo.name in api_doc, (
            f"{modinfo.name} missing from pulsarity.api.__doc__"
        )

        mod = importlib.import_module(modinfo.name)
        mod_doc = inspect.getdoc(mod)
        assert mod_doc is not None
        assert len(mod_doc.splitlines()) >= 5, (
            f"{modinfo.name} module docstring must be multi-line and self-describing"
        )
        assert f"pulsarity docs {topic}" in mod_doc, (
            f"{modinfo.name} docstring must reference 'pulsarity docs {topic}'"
        )

        for export_name in getattr(mod, "__all__", ()):
            obj = getattr(mod, export_name)
            obj_doc = inspect.getdoc(obj)
            assert obj_doc is not None, f"{modinfo.name}.{export_name} has no docstring"
            assert obj_doc != "", f"{modinfo.name}.{export_name} has an empty docstring"
            assert "pulsarity._core" not in obj_doc
            assert "_core." not in obj_doc

    for py_file in sorted(api_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    assert not (
                        isinstance(target, ast.Attribute) and target.attr == "__doc__"
                    ), f"Runtime __doc__ patching found in {py_file}"
