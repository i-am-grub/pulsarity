"""Webserver Websocket Connections."""

import asyncio
import logging
from contextlib import suppress
from enum import Enum
from typing import TYPE_CHECKING, NamedTuple

from google.protobuf.message import DecodeError
from starlette.routing import BaseRoute, WebSocketRoute
from starlette.websockets import WebSocketDisconnect, WebSocketState

from pulsarity._core import ctx, events
from pulsarity._core._protobuf import websocket_pb2
from pulsarity._core.database.permission import SystemDefaultPerms
from pulsarity._core.utils import background
from pulsarity._core.webserver._auth import PulsarityWebsocket, requires
from pulsarity._core.webserver._status_codes import WebSocketStatusCodes

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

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


async def send_event_data() -> None:
    """Handles writing event data over the websocket."""
    websocket = ctx.websocket_ctx.get()
    permissions = ctx.user_permissions_ctx.get()

    async with ctx.event_broker.subscribe() as stream:
        async for event in stream:
            if event.is_authorized(permissions):
                serialized_message = event.message_dump_protobuf()
                await websocket.send_bytes(serialized_message)


async def simplex_recieve_event_data() -> None:
    """Monitors recieved data for an incoming client disconnect message."""
    websocket = ctx.websocket_ctx.get()

    while True:
        message = await websocket.receive()

        if message["type"] == "websocket.disconnect":
            raise WebSocketDisconnect(message["code"], message.get("reason"))


async def duplex_recieve_event_data() -> None:
    """Handles recieved data from the websocket connection.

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

        if evt_cls.permission not in permissions:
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

        background.add_background_task(validated_evt.execute)


async def ws_connection(
    websocket: PulsarityWebsocket,
    rev_coro_func: Callable[[], Coroutine[None, None, None]],
) -> None:
    """Websocket client connection.

    Args:
        websocket: The client websocket connection
        rev_coro_func: The coroutine function to use for handling incoming data
    """
    await websocket.accept(headers=[(b"Content-Type", b"application/x-protobuf")])

    websocket_token = ctx.websocket_ctx.set(websocket)
    permission_token = ctx.user_permissions_ctx.set(websocket.auth.scopes)

    try:
        async with asyncio.TaskGroup() as tg:
            recv_task = tg.create_task(rev_coro_func())
            send_task = tg.create_task(send_event_data())

            await ctx.shutdown_app.wait()

            recv_task.cancel()
            send_task.cancel()

        if websocket.application_state is not WebSocketState.DISCONNECTED:
            with suppress(RuntimeError, WebSocketDisconnect):
                await websocket.close(*_WebsocketClosure.GOING_AWAY)  # ty: ignore[invalid-argument-type]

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


@requires(SystemDefaultPerms.READ_WEBSOCKET)
async def simplex_ws(websocket: PulsarityWebsocket):
    """The simplex event websocket connection for clients.

    Prevents the ability to generate new websocket connections
    if the server is signalled to shut down.
    """
    if ctx.shutdown_app.is_set():
        await websocket.close(*_WebsocketClosure.GOING_AWAY)  # ty: ignore[invalid-argument-type]
        return

    logger.debug(
        "Establishing simplex websocket connection (id=%s)", websocket.user.identity
    )

    with ctx.ws_conn_tracker:
        await ws_connection(websocket, simplex_recieve_event_data)


@requires((SystemDefaultPerms.READ_WEBSOCKET, SystemDefaultPerms.WRITE_WEBSOCKET))
async def duplex_ws(websocket: PulsarityWebsocket):
    """The full duplex event websocket connection for clients.

    Prevents the ability to generate new websocket connections
    if the server is signalled to shut down.
    """
    if ctx.shutdown_app.is_set():
        await websocket.close(*_WebsocketClosure.GOING_AWAY)  # ty: ignore[invalid-argument-type]
        return

    logger.debug(
        "Establishing duplex websocket connection (id=%s)", websocket.user.identity
    )

    with ctx.ws_conn_tracker:
        await ws_connection(websocket, duplex_recieve_event_data)


ROUTES: list[BaseRoute] = [
    WebSocketRoute("/ws/simplex", endpoint=simplex_ws),
    WebSocketRoute("/ws/duplex", endpoint=duplex_ws),
]
