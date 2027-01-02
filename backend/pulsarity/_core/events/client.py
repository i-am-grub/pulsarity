"""Client event handler definitions."""

import math
from contextlib import suppress
from typing import Self, override
from uuid import UUID

from starlette.websockets import WebSocketDisconnect

from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID, WebsocketEvent
from pulsarity._core.events._base import ClientEventData, client_event
from pulsarity._core.events.server import SystemHeartBeat
from pulsarity._core.permission import SystemPerms


@client_event
class ClientHeartbeat(ClientEventData):
    """Client heartbeat."""

    event_id = EventID.EVENT_HEARTBEAT
    permission = None

    client_send_ms: float | None = None
    """Client monotonic timestamp (ms) from the inbound heartbeat ping."""
    server_recv_ms: float | None = None
    """Server monotonic timestamp (ms) captured upon receiving the ping."""

    @override
    @classmethod
    def from_ws_event(cls, msg: WebsocketEvent) -> Self:
        uuid = UUID(bytes=msg.uuid)

        if msg.WhichOneof("event_data") == "heartbeat":
            client_send_ms = msg.heartbeat.client_send_ms

            if not math.isfinite(client_send_ms) or client_send_ms < 0.0:
                msg_err = "Heartbeat client_send_ms must be a finite non-negative float"
                raise ValueError(msg_err)

            server_recv_ms = ctx.evt_loop.time() * 1000.0
            return cls(
                uuid=uuid,
                client_send_ms=client_send_ms,
                server_recv_ms=server_recv_ms,
            )

        return cls(uuid=uuid)

    @override
    async def execute(self) -> None:
        websocket = ctx.websocket_ctx.get()

        if self.client_send_ms is not None and self.server_recv_ms is not None:
            server_send_ms = ctx.evt_loop.time() * 1000.0
            response = SystemHeartBeat(
                uuid=self.uuid,
                client_send_ms=self.client_send_ms,
                server_recv_ms=self.server_recv_ms,
                server_send_ms=server_send_ms,
            ).message_dump_protobuf()
        else:
            response = SystemHeartBeat(uuid=self.uuid).message_dump_protobuf()

        with suppress(RuntimeError, WebSocketDisconnect):
            await websocket.send_bytes(response)


@client_event
class ClientServerShutdown(ClientEventData):
    """Client commanded system shutdown."""

    event_id = EventID.EVENT_SHUTDOWN
    permission = SystemPerms.SYSTEM_CONTROL

    @override
    async def execute(self):
        ctx.shutdown_app.set()


@client_event
class ClientServerRestart(ClientEventData):
    """Client commanded system restart."""

    event_id = EventID.EVENT_RESTART
    permission = SystemPerms.SYSTEM_CONTROL

    @override
    async def execute(self):
        ctx.restart_app = True
        ctx.shutdown_app.set()


@client_event
class ClientScheduleRace(ClientEventData):
    """Client commanded race schedule."""

    event_id = EventID.EVENT_RACE_SCHEDULE
    permission = SystemPerms.RACE_CONTROL

    @override
    async def execute(self) -> None:
        raise NotImplementedError


@client_event
class ClientStopRace(ClientEventData):
    """Client commanded race stop."""

    event_id = EventID.EVENT_RACE_STOP
    permission = SystemPerms.RACE_CONTROL

    @override
    async def execute(self) -> None:
        ctx.race_manager.stop_race()


@client_event
class ClientPilotAdd(ClientEventData):
    """Client commanded pilot add."""

    event_id = EventID.EVENT_PILOT_ADD
    permission = SystemPerms.PILOTS_WRITE

    pilot_id: int

    @override
    @classmethod
    def from_ws_event(cls, msg: WebsocketEvent):
        uuid = UUID(bytes=msg.uuid)
        return cls(uuid, msg.pilot_add.pilot_id)

    @override
    async def execute(self) -> None:
        raise NotImplementedError


@client_event
class ClientPilotAlter(ClientEventData):
    """Client commanded pilot alter."""

    event_id = EventID.EVENT_PILOT_ALTER
    permission = SystemPerms.PILOTS_WRITE

    pilot_id: int

    @override
    @classmethod
    def from_ws_event(cls, msg: WebsocketEvent):
        uuid = UUID(bytes=msg.uuid)
        return cls(uuid, msg.pilot_alter.pilot_id)

    @override
    async def execute(self) -> None:
        raise NotImplementedError


@client_event
class ClientPilotDelete(ClientEventData):
    """Client commanded pilot delete event."""

    event_id = EventID.EVENT_PILOT_DELETE
    permission = SystemPerms.PILOTS_WRITE

    pilot_id: int

    @override
    @classmethod
    def from_ws_event(cls, msg: WebsocketEvent):
        uuid = UUID(bytes=msg.uuid)
        return cls(uuid, msg.pilot_delete.pilot_id)

    @override
    async def execute(self) -> None:
        raise NotImplementedError
