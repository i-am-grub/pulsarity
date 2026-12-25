"""Tests for simplex and duplex WebSocket endpoints."""

import asyncio
import uuid

import pytest
from httpx2 import AsyncClient
from httpx2.websockets import ASGIWebSocketTransport, WebSocketDisconnect
from pulsarity._core._protobuf import http_pb2, websocket_pb2
from pulsarity._core.webserver import application
from pulsarity._core.webserver._status_codes import HTTPStatusCodes


async def test_server_websocket_unauth() -> None:
    """Verify unauthenticated clients are disconnected from duplex WebSocket."""
    transport = ASGIWebSocketTransport(app=application.generate_api_application())
    async with AsyncClient(transport=transport) as client:
        with pytest.raises(
            WebSocketDisconnect,
            check=lambda x: x.code == 1000 and x.reason == "",
        ):
            async with client.websocket("https://localhost/ws/duplex"):
                pass


async def test_server_websocket_auth(user_creds: tuple[str, str]) -> None:
    """Verify authenticated clients can connect to simplex and duplex WebSockets."""
    evt = websocket_pb2.WebsocketEvent(
        uuid=uuid.uuid4().bytes,
        event_id=websocket_pb2.EVENT_HEARTBEAT,
    )

    transport = ASGIWebSocketTransport(app=application.generate_api_application())
    async with AsyncClient(transport=transport) as client:
        message = http_pb2.LoginRequest(
            username=user_creds[0],
            password=user_creds[1],
        )

        response = await client.post(
            "https://localhost/login",
            content=message.SerializeToString(),
            headers={"Content-Type": "application/x-protobuf"},
        )
        assert response.status_code == HTTPStatusCodes.OK

        async with client.websocket("https://localhost/ws/simplex") as ws:
            # Simplex ignores inbound frames from the client
            await ws.send_bytes(evt.SerializeToString())

        async with client.websocket("https://localhost/ws/duplex") as ws:
            await ws.send_bytes(evt.SerializeToString())

            async with asyncio.timeout(5.0):
                data = await ws.receive_bytes()
                received = websocket_pb2.WebsocketEvent.FromString(data)

            assert received.uuid == evt.uuid
