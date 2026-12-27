"""Tests for simplex and duplex WebSocket endpoints."""

import asyncio
import uuid
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import pytest
from httpx2 import AsyncClient
from httpx2.websockets import ASGIWebSocketTransport, WebSocketDisconnect
from pulsarity._core import ctx
from pulsarity._core._protobuf import http_pb2, websocket_pb2
from pulsarity._core.events.server import SystemHeartBeat
from pulsarity._core.webserver import application
from pulsarity._core.webserver._status_codes import HTTPStatusCodes

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator


@asynccontextmanager
async def _ws_client(
    creds: tuple[str, str] | None = None,
) -> AsyncGenerator[AsyncClient]:
    """Open an ASGIWebSocketTransport client within the caller's task."""
    transport = ASGIWebSocketTransport(app=application.generate_api_application())
    async with AsyncClient(transport=transport, base_url="https://localhost") as client:
        if creds is not None:
            message = http_pb2.LoginRequest(username=creds[0], password=creds[1])
            response = await client.post(
                "/login",
                content=message.SerializeToString(),
                headers={"Content-Type": "application/x-protobuf"},
            )
            assert response.status_code == HTTPStatusCodes.OK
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
