"""Authentication, session, and server metadata HTTP routes."""

import logging
from typing import TYPE_CHECKING
from uuid import UUID

import pulsarity_localization
from starlette.background import BackgroundTask, BackgroundTasks
from starlette.responses import Response
from starlette.routing import BaseRoute, Route
from starsessions import session

import pulsarity
from pulsarity._core import ctx
from pulsarity._core._protobuf import http_pb2
from pulsarity._core.database.system.user import User
from pulsarity._core.utils import config
from pulsarity._core.webserver._auth import resolve_websocket_access
from pulsarity._core.webserver._rate_limit import AuthRateLimiter, resolve_client_ip
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._core.webserver.routes._models import (
    LocalizationPack,
    LoginRequest,
    ResetPasswordRequest,
)
from pulsarity._core.webserver.routes._wrapper import ProtobufResponse, endpoint

if TYPE_CHECKING:
    from pulsarity._core.webserver._auth import PulsarityRequest

logger = logging.getLogger(__name__)
auth_rate_limiter = AuthRateLimiter()


def _get_client_ip(request: PulsarityRequest) -> str:
    """Resolve the effective client IP using configured trusted reverse proxies."""
    peer_host = request.client.host if request.client is not None else None
    return resolve_client_ip(
        peer_host,
        request.headers.getlist("x-forwarded-for"),
        config.config_manager.webserver.trusted_proxy_networks,
    )


def _rate_limited_response(retry_after_sec: int) -> Response:
    """Build a 429 Too Many Requests response with a Retry-After header."""
    return Response(
        status_code=HTTPStatusCodes.TOO_MANY_REQUESTS,
        headers={"Retry-After": str(retry_after_sec)},
    )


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
        websocket_access=resolve_websocket_access(user_perms),
    )
    response = http_pb2.AuthenticatedResponse(status=True, userinfo=user_info)

    return ProtobufResponse(response)


@endpoint(requires_auth=False, request_model=LoginRequest)
async def login(request: LoginRequest) -> Response:
    """Attempt to authenticate the user with the provided credentials."""
    http_request = ctx.request_ctx.get()
    client_ip = _get_client_ip(http_request)
    account_key = f"login:{request.username.casefold()}"
    limiter = auth_rate_limiter

    decision = limiter.check_and_reserve(client_ip, account_key)

    if not decision.allowed:
        logger.warning(
            "Rate-limited login attempt from %s (retry after %ds)",
            client_ip,
            decision.retry_after_sec,
        )
        return _rate_limited_response(decision.retry_after_sec)

    completed = False

    try:
        user = await User.get_by_username_prefetch(request.username)

        if user is None:
            authenticated = await User.verify_dummy_password(request.password)
        else:
            authenticated = await user.verify_password(request.password)

        if user is not None and authenticated:
            limiter.record_success(account_key)
            completed = True

            http_request.session.update({"auth_id": user.auth_id.hex})
            session.regenerate_session_id(http_request)

            logger.info("%s has been authenticated to the server", user.auth_id.hex)

            user_perms = ctx.auth_cache.resolve_user_scopes(user)
            user_info = http_pb2.UserInfo(
                authenticated=True,
                auth_id=user.auth_id.hex,
                username=user.username,
                dispay_name=user.display_name,
                permissions=user_perms,
                websocket_access=resolve_websocket_access(user_perms),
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

            return ProtobufResponse(response, background=background)

        limiter.record_failure(account_key)
        completed = True

        return Response(status_code=HTTPStatusCodes.UNAUTHORIZED)
    finally:
        if not completed:
            limiter.release(account_key)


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

    http_request = ctx.request_ctx.get()
    auth_user = http_request.user
    client_ip = _get_client_ip(http_request)
    account_key = f"reset:{auth_user.identity}"
    limiter = auth_rate_limiter

    decision = limiter.check_and_reserve(client_ip, account_key)

    if not decision.allowed:
        logger.warning(
            "Rate-limited password reset attempt for %s from %s (retry after %ds)",
            auth_user.identity,
            client_ip,
            decision.retry_after_sec,
        )
        return _rate_limited_response(decision.retry_after_sec)

    completed = False

    try:
        uuid = UUID(hex=auth_user.identity)

        if await User.verify_password_uuid(uuid, request.old_password):
            await User.update_user_password_and_status(uuid, request.new_password)
            limiter.record_success(account_key)
            completed = True

            logger.info("Password reset for %s completed", auth_user.identity)

            return Response(status_code=HTTPStatusCodes.OK)

        limiter.record_failure(account_key)
        completed = True

        return Response(status_code=HTTPStatusCodes.UNAUTHORIZED)
    finally:
        if not completed:
            limiter.release(account_key)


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
async def get_localization_pack(path: LocalizationPack) -> Response:
    """Return a cached localization pack for the requested locale key."""
    pack = await ctx.localization_registry.get_pack_async(path.key)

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
