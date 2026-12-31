"""Tests for simplex and duplex WebSocket endpoints."""

import asyncio
import uuid
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import pytest
from httpx2 import AsyncClient
from httpx2.websockets import ASGIWebSocketTransport, WebSocketDisconnect
from pulsarity._core import ctx
from pulsarity._core._protobuf import ui_pb2, websocket_pb2
from pulsarity._core.database import User
from pulsarity._core.events import EventBroker
from pulsarity._core.events.server import SystemHeartBeat
from pulsarity._core.fields import StrFieldSpec
from pulsarity._core.user_interface.elements import UIElementTree
from pulsarity._core.user_interface.value_field import UITextField
from pulsarity._core.utils import config
from pulsarity._core.webserver import application
from pulsarity._core.webserver._status_codes import (
    HTTPStatusCodes,
    WebSocketStatusCodes,
)
from starsessions import CookieStore, JsonSerializer

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

pytestmark = pytest.mark.usefixtures("database_init")


@asynccontextmanager
async def _ws_client(
    creds: tuple[str, str] | None = None,
) -> AsyncGenerator[AsyncClient]:
    """Open an ASGIWebSocketTransport client within the caller's task."""
    transport = ASGIWebSocketTransport(app=application.generate_api_application())
    async with AsyncClient(transport=transport, base_url="https://localhost") as client:
        if creds is not None:
            user = await User.get(username=creds[0])
            store = CookieStore(secret_key=config.config_manager.secrets.secret_key)
            payload = JsonSerializer().serialize({"auth_id": user.auth_id.hex})
            client.cookies.set("session", await store.write("", payload, 60 * 30, 0))
        yield client


async def test_websocket_duplex_rejects_unauthenticated() -> None:
    """Unauthenticated clients are disconnected from /ws/duplex."""
    async with _ws_client() as client:
        with pytest.raises(
            WebSocketDisconnect,
            check=lambda x: x.code == 1000 and x.reason == "",
        ):
            async with client.websocket("https://localhost/ws/duplex"):
                pass


async def test_websocket_duplex_echoes_heartbeat(
    user_creds: tuple[str, str],
) -> None:
    """Authenticated duplex WebSocket echoes client heartbeat event_id and uuid."""
    evt = websocket_pb2.WebsocketEvent(
        uuid=uuid.uuid4().bytes,
        event_id=websocket_pb2.EVENT_HEARTBEAT,
    )

    async with (
        _ws_client(user_creds) as client,
        client.websocket("https://localhost/ws/duplex") as ws,
    ):
        await ws.send_bytes(evt.SerializeToString())

        async with asyncio.timeout(5.0):
            data = await ws.receive_bytes()
            received = websocket_pb2.WebsocketEvent.FromString(data)

    assert received.event_id == websocket_pb2.EVENT_HEARTBEAT
    assert received.uuid == evt.uuid


async def test_websocket_simplex_streams_published_server_events(
    user_creds: tuple[str, str],
) -> None:
    """Authenticated simplex WebSocket delivers server-published events to client."""
    server_evt = SystemHeartBeat()

    async with (
        _ws_client(user_creds) as client,
        client.websocket("https://localhost/ws/simplex") as ws,
    ):
        ctx.event_broker.publish(server_evt)

        async with asyncio.timeout(5.0):
            data = await ws.receive_bytes()
            received = websocket_pb2.WebsocketEvent.FromString(data)

    assert received.event_id == websocket_pb2.EVENT_HEARTBEAT
    assert uuid.UUID(bytes=received.uuid) == server_evt.uuid


async def test_websocket_simplex_streams_ui_writeback_mapping_and_removal(
    user_creds: tuple[str, str],
) -> None:
    """HTTP UI writeback, mapping, and unregister stream filtered WS events."""
    public_field = UITextField(
        spec=StrFieldSpec(display_name="Public"), default="init", auto_register=True
    )
    restricted_field = UITextField(
        spec=StrFieldSpec(display_name="Secret"),
        default="hidden",
        permission="custom.restricted",
        auto_register=True,
    )
    tree = UIElementTree(label="Panel", auto_register=True)

    async with (
        _ws_client(user_creds) as client,
        client.websocket("https://localhost/ws/simplex") as ws,
    ):
        restricted_field.set_value("secret-next")

        resp = await client.post(
            f"/value-fields/{public_field.uid}",
            content=ui_pb2.UIValueUpdateRequest(text="updated").SerializeToString(),
            headers={"Content-Type": "application/x-protobuf"},
        )
        assert resp.status_code == HTTPStatusCodes.NO_CONTENT

        tree.map_to_page("timers")
        tree.unregister(recursive=True)

        received_events: list[websocket_pb2.WebsocketEvent] = []
        async with asyncio.timeout(5.0):
            while len(received_events) < 4:
                data = await ws.receive_bytes()
                received_events.append(websocket_pb2.WebsocketEvent.FromString(data))

    assert all(
        evt.ui_element_update.element_id != restricted_field.uid
        for evt in received_events
        if evt.event_id == websocket_pb2.EVENT_UI_ELEMENT_UPDATE
    )
    assert received_events[0].event_id == websocket_pb2.EVENT_UI_ELEMENT_UPDATE
    assert received_events[0].ui_element_update.element_id == public_field.uid
    assert received_events[0].ui_element_update.value.text.value == "updated"

    assert received_events[1].event_id == websocket_pb2.EVENT_UI_MAPPING_UPDATE
    assert received_events[1].ui_mapping_update.page_name == "timers"
    assert list(received_events[1].ui_mapping_update.element_ids) == [tree.uid]

    assert received_events[2].event_id == websocket_pb2.EVENT_UI_MAPPING_UPDATE
    assert received_events[2].ui_mapping_update.page_name == "timers"
    assert list(received_events[2].ui_mapping_update.element_ids) == []

    assert received_events[3].event_id == websocket_pb2.EVENT_UI_ELEMENT_UPDATE
    assert received_events[3].ui_element_update.element_id == tree.uid
    assert received_events[3].ui_element_update.removed is True


async def test_websocket_simplex_disconnects_slow_subscriber(
    user_creds: tuple[str, str],
) -> None:
    """Slow WebSocket subscribers are closed cleanly with TRY_AGAIN_LATER (1013)."""
    ctx.event_broker = EventBroker(subscriber_queue_size=1, max_consecutive_drops=2)

    async with (
        _ws_client(user_creds) as client,
        client.websocket("https://localhost/ws/simplex") as ws,
    ):
        for _ in range(3):
            ctx.event_broker.publish(SystemHeartBeat())

        with pytest.raises(
            WebSocketDisconnect,
            check=lambda exc: exc.code == WebSocketStatusCodes.TRY_AGAIN_LATER,
        ):
            async with asyncio.timeout(5.0):
                await ws.receive_bytes()


async def test_websocket_simplex_ignores_unauthorized_burst_for_slow_subscriber(
    user_creds: tuple[str, str],
) -> None:
    """Unauthorized event bursts do not fill a subscriber queue or disconnect it."""
    ctx.event_broker = EventBroker(subscriber_queue_size=1, max_consecutive_drops=2)
    restricted_field = UITextField(
        spec=StrFieldSpec(display_name="Secret"),
        default="hidden",
        permission="custom.restricted",
        auto_register=True,
    )
    allowed_evt = SystemHeartBeat()

    async with (
        _ws_client(user_creds) as client,
        client.websocket("https://localhost/ws/simplex") as ws,
    ):
        for i in range(5):
            restricted_field.set_value(f"secret-{i}")

        ctx.event_broker.publish(allowed_evt)

        async with asyncio.timeout(5.0):
            data = await ws.receive_bytes()
            received = websocket_pb2.WebsocketEvent.FromString(data)

    assert received.event_id == websocket_pb2.EVENT_HEARTBEAT
    assert uuid.UUID(bytes=received.uuid) == allowed_evt.uuid
