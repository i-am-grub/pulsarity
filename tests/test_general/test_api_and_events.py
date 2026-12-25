"""Tests for public plugin API wrappers and client/server event models."""

import uuid
from typing import Any

from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID, WebsocketEvent
from pulsarity._core.events import client as client_events
from pulsarity._core.events import server as server_events
from pulsarity._core.user_interface.elements import UIButtonField
from pulsarity.api import events as api_events
from pulsarity.api import ui as api_ui


async def test_api_events_register_unregister_and_decorator() -> None:
    """Verify pulsarity.api.events wrappers register, invoke, and unregister."""
    seen: list[str] = []

    def direct_cb(_data: dict[str, object]) -> None:
        seen.append("direct")

    @api_events.register_as_callback(EventID.EVENT_STARTUP)
    async def decorated_cb(_data: dict[str, object]) -> None:
        seen.append("decorated")

    api_events.register_event_callback(
        direct_cb, EventID.EVENT_STARTUP, priority=api_events.EvtPriority.HIGH
    )

    await ctx.event_broker.trigger(server_events.ServerStartup())
    assert seen == ["direct", "decorated"]

    api_events.unregister_event_callback(direct_cb, EventID.EVENT_STARTUP)
    seen.clear()
    await ctx.event_broker.trigger(server_events.ServerStartup())
    assert seen == ["decorated"]


def test_api_ui_reexports_expected_symbols() -> None:
    """Verify pulsarity.api.ui exposes the public UI classes."""
    assert hasattr(api_ui, "UIPage")
    assert hasattr(api_ui, "UIETree")
    assert hasattr(api_ui, "UIButtonField")
    assert hasattr(api_ui, "SystemDefaultPerms")


async def test_client_events_parse_and_execute() -> None:
    """Verify ClientHeartbeat, ClientServerShutdown, and ClientServerRestart run."""
    sent: list[bytes] = []

    class _FakeWebsocket:
        async def send_bytes(self, data: bytes) -> None:
            sent.append(data)

    fake_ws: Any = _FakeWebsocket()
    ws_token = ctx.websocket_ctx.set(fake_ws)
    try:
        hb_uuid = uuid.uuid4()
        hb = client_events.ClientHeartbeat.from_ws_event(
            WebsocketEvent(uuid=hb_uuid.bytes, event_id=EventID.EVENT_HEARTBEAT)
        )
        await hb.execute()
        assert len(sent) == 1
        assert uuid.UUID(bytes=WebsocketEvent.FromString(sent[0]).uuid) == hb_uuid
    finally:
        ctx.websocket_ctx.reset(ws_token)

    shutdown_evt = client_events.ClientServerShutdown.from_ws_event(
        WebsocketEvent(uuid=uuid.uuid4().bytes, event_id=EventID.EVENT_SHUTDOWN)
    )
    assert not ctx.shutdown_app.is_set()
    await shutdown_evt.execute()
    assert ctx.shutdown_app.is_set()

    ctx.shutdown_app.clear()
    restart_evt = client_events.ClientServerRestart.from_ws_event(
        WebsocketEvent(uuid=uuid.uuid4().bytes, event_id=EventID.EVENT_RESTART)
    )
    await restart_evt.execute()
    assert ctx.restart_app is True
    assert ctx.shutdown_app.is_set()


def test_server_events_serialize_message() -> None:
    """Verify server event types serialize valid WebsocketEvent payloads."""
    button = UIButtonField(text="Go", callback=lambda: None)
    events = (
        server_events.ServerStartup(),
        server_events.ServerShutdown(),
        server_events.SystemHeartBeat(),
        server_events.UIElementUpdate(ui_element=button),  # ty: ignore[invalid-argument-type]
        server_events.RaceSchedule(),
        server_events.RaceStage(),
        server_events.RaceStart(),
        server_events.RaceFinish(),
        server_events.RaceStop(),
        server_events.RacePause(),
        server_events.RaceResume(),
        server_events.PilotAdd(pilot_id=1),
        server_events.PilotAlter(pilot_id=2),
        server_events.PilotDelete(pilot_id=3),
    )

    for evt in events:
        decoded = WebsocketEvent.FromString(evt.message_dump_protobuf())
        assert decoded.event_id == evt.event_id
