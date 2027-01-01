"""Authorization, scope caching, and WebSocket access helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, final, override
from uuid import UUID

from starlette.authentication import (
    AuthCredentials,
    AuthenticationBackend,
    BaseUser,
)
from starlette.requests import HTTPConnection, Request, StateT
from starlette.websockets import WebSocket

from pulsarity._core import ctx, events
from pulsarity._core._protobuf import http_pb2
from pulsarity._core.database.system.role import (
    SYSTEM_ADMIN_ROLE,
    UNAUTHENTICATED_ROLE,
    Role,
)
from pulsarity._core.database.system.user import User

if TYPE_CHECKING:
    from collections.abc import Iterable
    from collections.abc import Set as AbstractSet

    from starlette.datastructures import State

    from pulsarity._core.utils.connections import ManagedWebSocket


@final
class PulsarityCredentials(AuthCredentials):
    """Immutable permission scope container attached to Starlette connections."""

    __slots__ = ("scopes",)

    def __init__(self, scopes: Iterable[str] | None = None) -> None:
        self.scopes: frozenset[str] = (
            frozenset() if scopes is None else frozenset(scopes)
        )


def has_required_scope(conn: HTTPConnection[StateT], scopes: Iterable[str]) -> bool:
    """Return whether ``conn`` holds every permission scope in ``scopes``."""
    auth: PulsarityCredentials = conn.auth  # ty: ignore[unsound-assignment]
    return auth.scopes.issuperset(scopes)


def can_read_websocket(scopes: AbstractSet[str]) -> bool:
    """Return whether ``scopes`` authorizes opening a simplex WebSocket."""
    return bool(scopes)


def can_write_websocket(scopes: AbstractSet[str]) -> bool:
    """Return whether ``scopes`` authorizes opening a duplex WebSocket."""
    return any(
        evt.permission is not None and evt.permission in scopes
        for evt in events.client_evt_registry.values()
    )


def resolve_websocket_access(scopes: AbstractSet[str]) -> http_pb2.WebSocketAccess:
    """Derive the wire ``WebSocketAccess`` level from effective ``scopes``."""
    if not can_read_websocket(scopes):
        return http_pb2.WEBSOCKET_ACCESS_NONE

    if can_write_websocket(scopes):
        return http_pb2.WEBSOCKET_ACCESS_DUPLEX

    return http_pb2.WEBSOCKET_ACCESS_SIMPLEX


class PulsarityUser(BaseUser, ABC):
    """Abstract base class for user authentication."""

    @property
    @abstractmethod
    def username(self) -> str:
        """Username of the authenticated user."""


@final
class PulsarityAuthenticatedUser(PulsarityUser):
    """Container for an authenticated user."""

    __slots__ = ("_auth_id", "_display_name", "_username")

    def __init__(self, db_user: User) -> None:
        self._auth_id = db_user.auth_id.hex
        self._username = db_user.username
        self._display_name = db_user.display_name

    @override
    @property
    def is_authenticated(self) -> bool:
        return True

    @override
    @property
    def display_name(self) -> str:
        return self._display_name

    @override
    @property
    def identity(self) -> str:
        return self._auth_id

    @override
    @property
    def username(self) -> str:
        return self._username


@final
class PulsarityUnauthenticatedUser(PulsarityUser):
    """An unauthenticated guest user."""

    __slots__ = ()

    @override
    @property
    def is_authenticated(self) -> bool:
        return False

    @override
    @property
    def display_name(self) -> str:
        return ""

    @override
    @property
    def identity(self) -> str:
        return ""

    @override
    @property
    def username(self) -> str:
        return ""


async def _apply_ws_scope_update(
    conn: ManagedWebSocket,
    new_scopes: frozenset[str],
) -> None:
    """Revoke or push updated scopes to an active WebSocket connection."""
    still_allowed = can_read_websocket(new_scopes) and (
        not conn.is_duplex or can_write_websocket(new_scopes)
    )

    if not still_allowed:
        conn.revoke()
        return

    if new_scopes != conn.current_scopes:
        conn.update_scopes(new_scopes)
        await conn.notify_permissions_updated()


@final
class AuthScopeCache:
    """In-memory cache of resolved user and guest permission scopes."""

    __slots__ = ("_unauth_scopes", "_user_cache")

    def __init__(self) -> None:
        self._user_cache: dict[
            UUID, tuple[PulsarityAuthenticatedUser, frozenset[str]]
        ] = {}
        self._unauth_scopes: frozenset[str] | None = None

    def resolve_user_scopes(self, user: User) -> frozenset[str]:
        """Compute effective scopes for a ``User`` with roles/permissions loaded."""
        role_names = {role.name for role in user.roles}

        if SYSTEM_ADMIN_ROLE in role_names:
            return frozenset(ctx.permission_registry.specs.keys())

        raw = {perm.value for role in user.roles for perm in role.permissions}
        return ctx.permission_registry.resolve_scopes(raw)

    async def get_user(
        self,
        auth_id: UUID,
    ) -> tuple[PulsarityAuthenticatedUser, frozenset[str]] | None:
        """Return cached ``(PulsarityAuthenticatedUser, scopes)`` or load from DB."""
        if (cached := self._user_cache.get(auth_id)) is not None:
            return cached

        user = (
            await User.get_or_none(auth_id=auth_id)
            .prefetch_related("roles__permissions")
            .only("id", "auth_id", "username", "first_name", "last_name")
        )

        if user is None:
            return None

        entry = (PulsarityAuthenticatedUser(user), self.resolve_user_scopes(user))
        self._user_cache[auth_id] = entry
        return entry

    async def get_unauthenticated_scopes(self) -> frozenset[str]:
        """Return cached effective scopes for the ``UNAUTHENTICATED`` role."""
        if self._unauth_scopes is None:
            role = await Role.get_or_none(name=UNAUTHENTICATED_ROLE).prefetch_related(
                "permissions"
            )
            raw = (
                {perm.value for perm in role.permissions} if role is not None else set()
            )
            self._unauth_scopes = ctx.permission_registry.resolve_scopes(raw)

        return self._unauth_scopes

    def invalidate_user(self, auth_id: UUID) -> None:
        """Evict cached scopes for a single user."""
        self._user_cache.pop(auth_id, None)

    def invalidate_all(self) -> None:
        """Evict all cached user and guest scopes."""
        self._user_cache.clear()
        self._unauth_scopes = None

    async def sync_user_permissions(self, auth_id: UUID) -> None:
        """Invalidate a user's cache entry and update or revoke active sockets."""
        self.invalidate_user(auth_id)
        active = [
            conn
            for conn in ctx.ws_conn_tracker.active_connections
            if conn.auth_id == auth_id
        ]

        if not active:
            return

        entry = await self.get_user(auth_id)
        new_scopes = entry[1] if entry is not None else frozenset()

        for conn in active:
            await _apply_ws_scope_update(conn, new_scopes)

    async def sync_all_permissions(self) -> None:
        """Invalidate all cached scopes and update or revoke active sockets."""
        self.invalidate_all()
        active = ctx.ws_conn_tracker.active_connections

        if not active:
            return

        for conn in active:
            if conn.auth_id is None:
                new_scopes = await self.get_unauthenticated_scopes()
            else:
                entry = await self.get_user(conn.auth_id)
                new_scopes = entry[1] if entry is not None else frozenset()

            await _apply_ws_scope_update(conn, new_scopes)


@final
class PulsarityAuthBackend(AuthenticationBackend):
    """Authentication middleware resolving cached user or guest scopes."""

    __slots__ = ()

    @override
    async def authenticate(
        self, conn: HTTPConnection[State]
    ) -> tuple[AuthCredentials, BaseUser]:
        """Resolve session user and expanded permission scopes for ``conn``."""
        if (uuid_hex := conn.session.get("auth_id")) is not None:
            user_uuid = UUID(hex=uuid_hex)
            entry = await ctx.auth_cache.get_user(user_uuid)

            if entry is not None:
                auth_user, scopes = entry
                return PulsarityCredentials(scopes), auth_user

            ctx.auth_cache.invalidate_user(user_uuid)

        unauth_scopes = await ctx.auth_cache.get_unauthenticated_scopes()
        return PulsarityCredentials(unauth_scopes), PulsarityUnauthenticatedUser()


class PulsarityRequest(Request):
    """Subclass of Starlette's Request class for type hinting."""

    @property
    @override
    @abstractmethod
    def auth(self) -> PulsarityCredentials: ...

    @property
    @override
    @abstractmethod
    def user(self) -> PulsarityUser: ...


class PulsarityWebsocket(WebSocket):
    """Subclass of Starlette's WebSocket class for type hinting."""

    @property
    @override
    @abstractmethod
    def auth(self) -> PulsarityCredentials: ...

    @property
    @override
    @abstractmethod
    def user(self) -> PulsarityUser: ...
