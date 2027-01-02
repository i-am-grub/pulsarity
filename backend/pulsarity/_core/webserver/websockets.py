"""Webserver Websocket Connections."""

import asyncio
import logging
from collections.abc import Set as AbstractSet
from contextlib import suppress
from enum import Enum
from typing import TYPE_CHECKING, NamedTuple, final, override
from uuid import UUID

from google.protobuf.message import DecodeError
from starlette.routing import BaseRoute, WebSocketRoute
from starlette.websockets import WebSocketDisconnect, WebSocketState

from pulsarity._core import ctx, events
from pulsarity._core._protobuf import websocket_pb2
from pulsarity._core.events.client import ClientHeartbeat
from pulsarity._core.events.server import SystemPermissionUpdate
from pulsarity._core.webserver._auth import (
    PulsarityWebsocket,
    can_read_websocket,
    can_write_websocket,
)
from pulsarity._core.webserver._status_codes import WebSocketStatusCodes

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Iterator

logger = logging.getLogger(__name__)


class _WebsocketClosureInfo(NamedTuple):
    """Websocket closure status and message pairing."""

    code: WebSocketStatusCodes
    message: str


class _WebsocketClosure(_WebsocketClosureInfo, Enum):
    """Enum for different types of websocket closures."""

    NORMAL_CLOSURE = WebSocketStatusCodes.NORMAL_CLOSURE, "standard client disconnect"
    GOING_AWAY = WebSocketStatusCodes.GOING_AWAY, "server shutting down"
    INTERNAL_ERROR = WebSocketStatusCodes.INTERNAL_ERROR, "internal server error"
    SLOW_CONSUMER = WebSocketStatusCodes.TRY_AGAIN_LATER, "client too slow"
    PERMISSIONS_REVOKED = (
        WebSocketStatusCodes.PERMISSIONS_REVOKED,
        "permissions revoked",
    )


@final
class _LiveScopes(AbstractSet[str]):
    """Mutable set view allowing live permission updates on open WebSockets."""

    __slots__ = ("_scopes",)

    def __init__(self, scopes: frozenset[str]) -> None:
        self._scopes = scopes

    @property
    def scopes(self) -> frozenset[str]:
        """Current effective permission scopes."""
        return self._scopes

    def update(self, scopes: frozenset[str]) -> None:
        """Replace the active permission scopes."""
        self._scopes = scopes

    @override
    def __contains__(self, item: object) -> bool:
        return item in self._scopes

    @override
    def __iter__(self) -> Iterator[str]:
        return iter(self._scopes)

    @override
    def __len__(self) -> int:
        return len(self._scopes)


@final
class _ActiveWSConnection:
    """Tracked WebSocket connection supporting live scope updates and revocation."""

    __slots__ = ("_auth_id", "_is_duplex", "_live_scopes", "_revoke_evt", "_websocket")

    def __init__(
        self,
        websocket: PulsarityWebsocket,
        *,
        is_duplex: bool,
    ) -> None:
        self._websocket = websocket
        self._is_duplex = is_duplex
        self._auth_id: UUID | None = (
            UUID(hex=websocket.user.identity)
            if websocket.user.is_authenticated
            else None
        )
        self._live_scopes = _LiveScopes(websocket.auth.scopes)
        self._revoke_evt = asyncio.Event()

    @property
    def auth_id(self) -> UUID | None:
        """Authenticated user UUID, or ``None`` for guest connections."""
        return self._auth_id

    @property
    def is_duplex(self) -> bool:
        """Whether this connection uses the bidirectional duplex endpoint."""
        return self._is_duplex

    @property
    def current_scopes(self) -> frozenset[str]:
        """Current effective permission scopes held by this connection."""
        return self._live_scopes.scopes

    @property
    def live_scopes(self) -> _LiveScopes:
        """Live set view bound to ``ctx.user_permissions_ctx`` and broker."""
        return self._live_scopes

    @property
    def revoke_event(self) -> asyncio.Event:
        """Event set when this socket must close due to permission revocation."""
        return self._revoke_evt

    def update_scopes(self, scopes: frozenset[str]) -> None:
        """Update the live permission scopes enforced on this connection."""
        self._live_scopes.update(scopes)

    def revoke(self) -> None:
        """Signal the connection to terminate with ``PERMISSIONS_REVOKED``."""
        self._revoke_evt.set()

    async def notify_permissions_updated(self) -> None:
        """Push ``SystemPermissionUpdate`` to prompt client session refresh."""
        if self._websocket.application_state is WebSocketState.CONNECTED:
            payload = SystemPermissionUpdate().message_dump_protobuf()

            with suppress(RuntimeError, WebSocketDisconnect):
                await self._websocket.send_bytes(payload)


async def send_event_data() -> None:
    """Handle writing event data over the websocket."""
    websocket = ctx.websocket_ctx.get()
    permissions = ctx.user_permissions_ctx.get()

    async with ctx.event_broker.subscribe(scopes=permissions) as stream:
        async for event in stream:
            serialized_message = event.message_dump_protobuf()
            await websocket.send_bytes(serialized_message)


async def simplex_recieve_event_data() -> None:
    """Handle inbound frames on simplex WebSockets (heartbeat pings only).

    Text frames, malformed payloads, and any non-heartbeat ``EventID`` are
    discarded without invoking command handlers.
    """
    websocket = ctx.websocket_ctx.get()
    user = websocket.user

    while True:
        try:
            data = await websocket.receive_bytes()
        except KeyError:
            logger.debug("Client sent a text frame instead of bytes.")
            continue

        try:
            event = websocket_pb2.WebsocketEvent.FromString(data)
        except DecodeError:
            logger.debug("Error parsing websocket data: %s", data)
            continue

        if event.event_id != websocket_pb2.EVENT_HEARTBEAT:
            logger.warning(
                "%s attempted to send non-heartbeat event on simplex websocket: %s",
                user.identity,
                event.event_id,
            )
            continue

        try:
            validated_evt = ClientHeartbeat.from_ws_event(event)
        except TypeError, ValueError:
            logger.debug("Error validating simplex heartbeat data: %s", event)
            continue

        ctx.background_tasks.add_background_task(validated_evt.execute)


async def duplex_recieve_event_data() -> None:
    """Handle received data from the websocket connection.

    Workflow:
    - Parse protocol buffer data
    - Get event handler from registry
    - Check if the user has the required event permissions
    - Use the event handler to validate the data
    - Schedule the event to run as a background task
    """
    websocket = ctx.websocket_ctx.get()
    permissions = ctx.user_permissions_ctx.get()
    user = websocket.user

    while True:
        try:
            data = await websocket.receive_bytes()
        except KeyError:
            logger.debug("Client sent a text frame instead of bytes.")
            continue

        try:
            event = websocket_pb2.WebsocketEvent.FromString(data)
        except DecodeError:
            logger.debug("Error parsing websocket data: %s", data)
            continue

        try:
            evt_cls = events.client_evt_registry[event.event_id]
        except KeyError:
            logger.exception(
                "%s attempted to route data to non-registered event handler: %s",
                user.identity,
                event,
            )
            continue

        if evt_cls.permission is not None and evt_cls.permission not in permissions:
            logger.warning(
                "%s attempted to activate websocket event with invalid permissions: %s",
                user.identity,
                event,
            )
            continue

        try:
            validated_evt = evt_cls.from_ws_event(event)
        except TypeError, ValueError:
            logger.debug("Error validating websocket data: %s", event)
            continue

        ctx.background_tasks.add_background_task(validated_evt.execute)


async def ws_connection(
    websocket: PulsarityWebsocket,
    rev_coro_func: Callable[[], Coroutine[None, None, None]],
    *,
    is_duplex: bool,
) -> None:
    """Manage the full lifecycle of an accepted WebSocket connection.

    Args:
        websocket: The client websocket connection.
        rev_coro_func: The coroutine function handling incoming frames.
        is_duplex: Whether this connection is on ``/ws/duplex``.
    """
    conn = _ActiveWSConnection(websocket, is_duplex=is_duplex)
    await websocket.accept(headers=[(b"Content-Type", b"application/x-protobuf")])

    websocket_token = ctx.websocket_ctx.set(websocket)
    permission_token = ctx.user_permissions_ctx.set(conn.live_scopes)

    try:
        with ctx.ws_conn_tracker.track(conn):
            async with asyncio.TaskGroup() as tg:
                recv_task = tg.create_task(rev_coro_func())
                send_task = tg.create_task(send_event_data())

                shutdown_wait = asyncio.create_task(ctx.shutdown_app.wait())
                revoke_wait = asyncio.create_task(conn.revoke_event.wait())

                try:
                    done, _ = await asyncio.wait(
                        (shutdown_wait, revoke_wait),
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    closure = (
                        _WebsocketClosure.PERMISSIONS_REVOKED
                        if revoke_wait in done
                        else _WebsocketClosure.GOING_AWAY
                    )
                finally:
                    for waiter in (shutdown_wait, revoke_wait):
                        if not waiter.done():
                            waiter.cancel()

                recv_task.cancel()
                send_task.cancel()

        if websocket.application_state is not WebSocketState.DISCONNECTED:
            with suppress(RuntimeError, WebSocketDisconnect):
                await websocket.close(*closure)  # ty: ignore[invalid-argument-type]

    except* WebSocketDisconnect:
        logger.debug(
            "Client disconnected from websocket (id=%s)",
            websocket.user.identity,
        )
        if websocket.application_state != WebSocketState.DISCONNECTED:
            with suppress(RuntimeError, WebSocketDisconnect):
                await websocket.close(*_WebsocketClosure.NORMAL_CLOSURE)  # ty: ignore[invalid-argument-type]

    except* events.SlowSubscriberError:
        logger.warning(
            "Closing websocket for slow subscriber (id=%s)",
            websocket.user.identity,
        )
        if websocket.application_state is not WebSocketState.DISCONNECTED:
            with suppress(RuntimeError, WebSocketDisconnect):
                await websocket.close(*_WebsocketClosure.SLOW_CONSUMER)  # ty: ignore[invalid-argument-type]

    except* Exception:
        if websocket.application_state is not WebSocketState.DISCONNECTED:
            with suppress(RuntimeError, WebSocketDisconnect):
                await websocket.close(*_WebsocketClosure.INTERNAL_ERROR)  # ty: ignore[invalid-argument-type]
        raise

    finally:
        ctx.websocket_ctx.reset(websocket_token)
        ctx.user_permissions_ctx.reset(permission_token)


async def simplex_ws(websocket: PulsarityWebsocket) -> None:
    """Simplex event websocket connection for server-to-client broadcasts."""
    if not can_read_websocket(websocket.auth.scopes):
        await websocket.close(*_WebsocketClosure.PERMISSIONS_REVOKED)  # ty: ignore[invalid-argument-type]
        return

    if ctx.shutdown_app.is_set():
        await websocket.close(*_WebsocketClosure.GOING_AWAY)  # ty: ignore[invalid-argument-type]
        return

    logger.debug(
        "Establishing simplex websocket connection (id=%s)", websocket.user.identity
    )

    await ws_connection(websocket, simplex_recieve_event_data, is_duplex=False)


async def duplex_ws(websocket: PulsarityWebsocket) -> None:
    """Full duplex event websocket connection for bidirectional events."""
    scopes = websocket.auth.scopes

    if not (can_read_websocket(scopes) and can_write_websocket(scopes)):
        await websocket.close(*_WebsocketClosure.PERMISSIONS_REVOKED)  # ty: ignore[invalid-argument-type]
        return

    if ctx.shutdown_app.is_set():
        await websocket.close(*_WebsocketClosure.GOING_AWAY)  # ty: ignore[invalid-argument-type]
        return

    logger.debug(
        "Establishing duplex websocket connection (id=%s)", websocket.user.identity
    )

    await ws_connection(websocket, duplex_recieve_event_data, is_duplex=True)


ROUTES: list[BaseRoute] = [
    WebSocketRoute("/ws/simplex", endpoint=simplex_ws),
    WebSocketRoute("/ws/duplex", endpoint=duplex_ws),
]
