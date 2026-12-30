"""Authentication, session, and server metadata HTTP routes."""

import asyncio
import logging
import secrets
from uuid import UUID

import async_lru
import pulsarity_localization
from starlette.background import BackgroundTask, BackgroundTasks
from starlette.responses import Response
from starlette.routing import BaseRoute, Route
from starsessions import session

import pulsarity
from pulsarity._core import ctx
from pulsarity._core._protobuf import http_pb2
from pulsarity._core.database.user import User
from pulsarity._core.utils import config
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._core.webserver.routes._models import (
    LocalizationPack,
    LoginRequest,
    ResetPasswordRequest,
)
from pulsarity._core.webserver.routes._wrapper import ProtobufResponse, endpoint

logger = logging.getLogger(__name__)
rng = secrets.SystemRandom()


@endpoint(requires_auth=False)
async def check_auth() -> Response:
    """Return the caller's current authentication status and permission scopes."""
    request = ctx.request_ctx.get()
    user_perms = ctx.user_permissions_ctx.get()
    auth_user = request.user

    user_info = http_pb2.UserInfo(
        authenticated=auth_user.is_authenticated,
        auth_id=auth_user.identity,
        username=auth_user.username,
        dispay_name=auth_user.display_name,
        permissions=user_perms,
    )
    response = http_pb2.AuthenticatedResponse(status=True, userinfo=user_info)

    return ProtobufResponse(response)


@endpoint(requires_auth=False, request_model=LoginRequest)
async def login(request: LoginRequest) -> Response:
    """Attempt to authenticate the user with the provided credentials."""
    loop = asyncio.get_running_loop()
    start = loop.time()
    evt = asyncio.Event()

    user = await User.get_by_username_prefetch(request.username)

    if user is not None and await user.verify_password(request.password):
        request_ = ctx.request_ctx.get()
        request_.session.update({"auth_id": user.auth_id.hex})
        session.regenerate_session_id(request_)

        logger.info("%s has been authenticated to the server", user.auth_id.hex)

        user_info = http_pb2.UserInfo(
            authenticated=True,
            auth_id=user.auth_id.hex,
            username=user.username,
            dispay_name=user.display_name,
            permissions=user.permissions,
        )

        response = http_pb2.LoginResponse(
            password_reset_required=user.reset_required,
            userinfo=user_info,
        )
        background = BackgroundTasks(
            (
                BackgroundTask(user.update_user_login_time),
                BackgroundTask(user.check_for_rehash, request.password),
            ),
        )

        loop.call_at(start + rng.uniform(0.2, 0.5), evt.set)
        await evt.wait()

        return ProtobufResponse(response, background=background)

    loop.call_at(start + rng.uniform(1.0, 2.0), evt.set)
    await evt.wait()

    return Response(status_code=HTTPStatusCodes.UNAUTHORIZED)


@endpoint()
async def logout() -> Response:
    """Logout the currently connected client."""
    auth_user = ctx.request_ctx.get().user
    logger.info("Logging out user %s", auth_user.identity)
    ctx.request_ctx.get().session.clear()

    return Response(status_code=HTTPStatusCodes.OK)


@endpoint(request_model=ResetPasswordRequest)
async def reset_password(request: ResetPasswordRequest) -> Response:
    """Reset the password for the authenticated client user."""
    if request.new_password == request.old_password:
        return Response(status_code=HTTPStatusCodes.BAD_REQUEST)

    start = ctx.evt_loop.time()
    evt = asyncio.Event()

    auth_user = ctx.request_ctx.get().user
    uuid = UUID(hex=auth_user.identity)

    if await User.verify_password_uuid(uuid, request.old_password):
        await User.update_user_password_and_status(uuid, request.new_password)

        logger.info("Password reset for %s completed", auth_user.identity)

        ctx.evt_loop.call_at(start + rng.uniform(0.2, 0.5), evt.set)
        await evt.wait()

        return Response(status_code=HTTPStatusCodes.OK)

    ctx.evt_loop.call_at(start + rng.uniform(1.0, 2.0), evt.set)
    await evt.wait()

    return Response(status_code=HTTPStatusCodes.UNAUTHORIZED)


@endpoint(requires_auth=False)
async def get_server_info() -> Response:
    """Return general server and localization version metadata."""
    configs = config.config_manager
    packs = pulsarity_localization.get_language_packs()

    message = http_pb2.ServerData(
        version=pulsarity.__version__,
        server_name=configs.general.server_name,
        language_version=pulsarity_localization.__version__,
        language_packs=packs,
    )

    return ProtobufResponse(message)


@endpoint(requires_auth=False, path_model=LocalizationPack)
@async_lru.alru_cache()
async def get_localization_pack(path: LocalizationPack) -> Response:
    """Return a cached localization pack for the requested locale key."""
    pack = await pulsarity_localization.load_language_pack_async(path.key)

    if pack is not None:
        pack_data = http_pb2.LocalizationData(
            messages=pack["messages"],
            pluralization=pack["pluralization"],
        )

        return ProtobufResponse(pack_data)

    return Response(status_code=HTTPStatusCodes.NO_CONTENT)


ROUTES: list[BaseRoute] = [
    Route("/login", endpoint=login, methods=["POST"]),
    Route("/logout", endpoint=logout),
    Route("/auth-check", endpoint=check_auth),
    Route("/reset-password", endpoint=reset_password, methods=["POST"]),
    Route("/server-info", endpoint=get_server_info),
    Route("/localization-pack/{key:str}", endpoint=get_localization_pack),
]
