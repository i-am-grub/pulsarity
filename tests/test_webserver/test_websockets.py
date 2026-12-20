"""
Test websocket access
"""

import asyncio
import uuid


import pytest
from httpx2 import AsyncClient
from httpx2.websockets import ASGIWebSocketTransport, WebSocketDisconnect

from pulsarity._core._protobuf import http_pb2, websocket_pb2
from pulsarity._core.webserver import application


@pytest.mark.asyncio
async def test_server_websocket_unauth():
    """
    Test accessing a websocket route without being logged in
    """
    transport = ASGIWebSocketTransport(app=application.generate_api_application())
    async with AsyncClient(transport=transport) as client:
        with pytest.raises(
            WebSocketDisconnect,
            check=lambda x: x.code == 1000 and x.reason == "",
        ):
            async with client.websocket("https://localhost/ws/duplex"):
                ...


@pytest.mark.asyncio
async def test_server_websocket_auth(user_creds: tuple[str, str]):
    """
    Test accessing a websocket route while being logged in
    """
    evt = websocket_pb2.WebsocketEvent()
    evt.uuid = uuid.uuid4().bytes
    evt.event_id = websocket_pb2.EVENT_HEARTBEAT

    transport = ASGIWebSocketTransport(app=application.generate_api_application())
    async with AsyncClient(transport=transport) as client:
        message = http_pb2.LoginRequest()
        message.username = user_creds[0]
        message.password = user_creds[1]

        header = {"Content-Type": "application/x-protobuf"}
        response = await client.post(
            "https://localhost/login",
            content=message.SerializeToString(),
            headers=header,
        )

        assert response.status_code == 200

        async with client.websocket("https://localhost/ws/simplex") as ws:
            # Send data to the server - the data shouldn't be processed
            await ws.send_bytes(evt.SerializeToString())

        async with client.websocket("https://localhost/ws/duplex") as ws:
            await ws.send_bytes(evt.SerializeToString())

            async with asyncio.timeout(5.0):
                # Simulate reading data as the client
                data = await ws.receive_bytes()
                recieved = websocket_pb2.WebsocketEvent.FromString(data)

            assert recieved.uuid == evt.uuid
