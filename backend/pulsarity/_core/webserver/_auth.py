"""Authorization and permission enforcement."""

import functools
import inspect
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, ParamSpec, final, override
from urllib.parse import urlencode
from uuid import UUID

from starlette.authentication import (
    AuthCredentials,
    AuthenticationBackend,
    BaseUser,
)
from starlette.exceptions import HTTPException
from starlette.requests import HTTPConnection, Request, StateT
from starlette.responses import RedirectResponse
from starlette.websockets import WebSocket

from pulsarity._core.database import Role
from pulsarity._core.database.user import User
from pulsarity._core.webserver._status_codes import HTTPStatusCodes

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from starlette.datastructures import State


_P = ParamSpec("_P")


@final
class PulsarityCredentials(AuthCredentials):
    """Reimplementation of starlette's `AuthCredentials`."""

    __slots__ = ("scopes",)

    def __init__(self, scopes: set[str] | None = None):
        self.scopes: set[str] = set() if scopes is None else scopes


def has_required_scope(conn: HTTPConnection[StateT], scopes: Iterable[str]) -> bool:
    """Reimplementation of starlette's `has_required_scope`.

    Assumes that the connection scope container is set based.
    """
    auth: PulsarityCredentials = conn.auth  # ty: ignore[unsound-assignment]
    return auth.scopes.issuperset(scopes)


def requires(  # noqa: C901
    scopes: str | Iterable[str],
    status_code: int = HTTPStatusCodes.FORBIDDEN,
    redirect: str | None = None,
) -> Callable[[Callable[_P, Any]], Callable[_P, Any]]:
    """Reimplementation of starlette's `requires` decorator."""
    scopes_list = (scopes,) if isinstance(scopes, str) else tuple(scopes)

    def decorator(  # noqa: C901
        func: Callable[_P, Any],
    ) -> Callable[_P, Any]:
        sig = inspect.signature(func)
        idx = -1
        for parameter in sig.parameters.values():
            idx += 1
            if parameter.name in ("request", "websocket"):
                type_ = parameter.name
                break
        else:
            msg = f'No "request" or "websocket" argument on function "{func}"'
            raise RuntimeError(msg)

        if type_ == "websocket":

            @functools.wraps(func)
            async def websocket_wrapper(*args: _P.args, **kwargs: _P.kwargs) -> None:
                websocket = kwargs.get(
                    "websocket",
                    args[idx] if idx < len(args) else None,
                )
                if isinstance(websocket, WebSocket):
                    if not has_required_scope(websocket, scopes_list):
                        await websocket.close()
                    else:
                        await func(*args, **kwargs)
                else:
                    msg = "Websocket object not provided as valid arg"
                    raise TypeError(msg)

            return websocket_wrapper

        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            async def async_wrapper(*args: _P.args, **kwargs: _P.kwargs) -> Any:
                request = kwargs.get("request", args[idx] if idx < len(args) else None)
                if isinstance(request, Request):
                    if not has_required_scope(request, scopes_list):
                        if redirect is not None:
                            orig_request_qparam = urlencode({"next": str(request.url)})
                            next_url = (
                                f"{request.url_for(redirect)}?{orig_request_qparam}"
                            )
                            return RedirectResponse(
                                url=next_url, status_code=HTTPStatusCodes.SEE_OTHER
                            )
                        raise HTTPException(status_code=status_code)
                    return await func(*args, **kwargs)
                msg = "Request object not provided as valid arg"
                raise TypeError(msg)

            return async_wrapper

        @functools.wraps(func)
        def sync_wrapper(*args: _P.args, **kwargs: _P.kwargs) -> Any:
            request = kwargs.get("request", args[idx] if idx < len(args) else None)
            if isinstance(request, Request):
                if not has_required_scope(request, scopes_list):
                    if redirect is not None:
                        orig_request_qparam = urlencode({"next": str(request.url)})
                        next_url = f"{request.url_for(redirect)}?{orig_request_qparam}"
                        return RedirectResponse(
                            url=next_url, status_code=HTTPStatusCodes.SEE_OTHER
                        )
                    raise HTTPException(status_code=status_code)
                return func(*args, **kwargs)

            msg = "Request object not provided as valid arg"
            raise TypeError(msg)

        return sync_wrapper

    return decorator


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
    """An unauthenticated user."""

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


@final
class PulsarityAuthBackend(AuthenticationBackend):
    """Authentication middleware."""

    __slots__ = ()

    @override
    async def authenticate(
        self, conn: HTTPConnection[State]
    ) -> tuple[AuthCredentials, BaseUser]:
        """Checks session info to verify if the user is authenticated or not."""
        if (uuid_hex := conn.session.get("auth_id")) is not None:
            user_uuid = UUID(hex=uuid_hex)
            user: User | None = await User.get_authentication_by_uuid(user_uuid)

            if user is not None:  # ty: ignore[redundant-condition-strict]
                return PulsarityCredentials(
                    user.permissions,
                ), PulsarityAuthenticatedUser(user)

            User.get_authentication_by_uuid.cache_invalidate(user_uuid)

        role = await Role.get(name="UNAUTHENTICATED").prefetch_related("permissions")
        unauth_perms = {perm.value for perm in role.permissions}
        return PulsarityCredentials(unauth_perms), PulsarityUnauthenticatedUser()


class PulsarityRequest(Request):
    """Subclass of Starlette's Request class.

    Used for typing hinting
    """

    @property
    @override
    @abstractmethod
    def auth(self) -> PulsarityCredentials: ...

    @property
    @override
    @abstractmethod
    def user(self) -> PulsarityUser: ...


class PulsarityWebsocket(WebSocket):
    """Subclass of Starlette's WebSocket class.

    Used for typing hinting
    """

    @property
    @override
    @abstractmethod
    def auth(self) -> PulsarityCredentials: ...

    @property
    @override
    @abstractmethod
    def user(self) -> PulsarityUser: ...
