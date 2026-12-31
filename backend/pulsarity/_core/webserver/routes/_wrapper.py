"""Endpoint wrappers."""

from __future__ import annotations

import functools
import inspect
import logging
import math
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, fields
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    NamedTuple,
    Self,
    dataclass_transform,
    final,
    get_type_hints,
    override,
)

from google.protobuf.message import DecodeError, Message
from starlette.exceptions import HTTPException
from starlette.responses import Response

from pulsarity._core import ctx
from pulsarity._core.database.permission import SystemDefaultPerms, UserPermission
from pulsarity._core.webserver._auth import PulsarityRequest, requires
from pulsarity._core.webserver._status_codes import HTTPStatusCodes

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Mapping

    from starlette.background import BackgroundTask
    from starlette.requests import Request


logger = logging.getLogger(__name__)

type _ParamCoercer = Callable[[str, str], Any]

_INT_PARAM_RE: Final = re.compile(r"[+-]?[0-9]+")
_BOOL_PARAM_VALUES: Final[dict[str, bool]] = {
    "true": True,
    "1": True,
    "false": False,
    "0": False,
}


class UserValidationError(Exception):
    """Validation error whose message is safe to return to the HTTP client (422)."""


@final
class ProtobufResponse(Response):
    """Response sending protocol buffer data."""

    __slots__ = ("background", "body", "status_code")

    media_type = "application/x-protobuf"

    def __init__(
        self,
        content: Message,
        status_code: int = HTTPStatusCodes.OK,
        headers: Mapping[str, str] | None = None,
        media_type: str | None = None,
        background: BackgroundTask | None = None,
    ):
        super().__init__(content, status_code, headers, media_type, background)

    @override
    def render(self, content: Message) -> bytes:
        return content.SerializeToString()


@dataclass(frozen=True, slots=True)
class _HttpModel:
    """Base class for http route data.

    When data is being validated with `__post_init__`, validation errors
    should raise `ValueError`
    """


@dataclass_transform(frozen_default=True)
def http_route_dataclass[T: _HttpModel](cls: type[T]) -> type[T]:
    """Decorator for generating dataclasses for http requests."""
    return dataclass(cls, frozen=True, slots=True)  # ty: ignore[unsound-return]


@http_route_dataclass
class QueryDataModelType(_HttpModel):
    """Dataclass for query parameter data."""


@http_route_dataclass
class PathDataModelType(_HttpModel):
    """Dataclass for request path data."""


@http_route_dataclass
class RequestModelType(_HttpModel, ABC):
    """Dataclass for post/put request data."""

    @classmethod
    @abstractmethod
    def from_protobuf(cls, data: bytes) -> Self:
        """Generate a request instance from recieved bytes."""


def _coerce_int_param(raw: str, name: str) -> int:
    """Coerce a strict ASCII base-10 integer string from query or path params."""
    if _INT_PARAM_RE.fullmatch(raw) is None:
        msg = f"{name} must be an integer"
        raise TypeError(msg)

    return int(raw)


def _coerce_float_param(raw: str, name: str) -> float:
    """Coerce a finite floating-point string from query or path params."""
    if not raw or raw != raw.strip() or "_" in raw:
        msg = f"{name} must be a number"
        raise TypeError(msg)

    try:
        value = float(raw)
    except ValueError as ex:
        msg = f"{name} must be a number"
        raise TypeError(msg) from ex

    if not math.isfinite(value):
        msg = f"{name} must be finite"
        raise ValueError(msg)

    return value


def _coerce_bool_param(raw: str, name: str) -> bool:
    """Coerce a boolean string literal (`true`/`false`/`1`/`0`) from params."""
    parsed = _BOOL_PARAM_VALUES.get(raw.lower())

    if parsed is None:
        msg = f"{name} must be a boolean"
        raise TypeError(msg)

    return parsed


_PARAM_COERCERS: dict[type[Any], _ParamCoercer] = {
    int: _coerce_int_param,
    float: _coerce_float_param,
    bool: _coerce_bool_param,
}


class _MappingModelSpec[T: _HttpModel](NamedTuple):
    """Pre-resolved query or path model class and scalar string coercers."""

    model: type[T]
    coercers: Mapping[str, _ParamCoercer]


def _build_mapping_spec[T: _HttpModel](model_cls: type[T]) -> _MappingModelSpec[T]:
    """Resolve scalar parameter coercers once for a query or path model."""
    hints = get_type_hints(model_cls)
    coercers: dict[str, _ParamCoercer] = {}

    for f in fields(model_cls):
        if not f.init:
            continue

        ann = hints.get(f.name)

        if ann is not None and (coercer := _PARAM_COERCERS.get(ann)) is not None:
            coercers[f.name] = coercer

    return _MappingModelSpec(model=model_cls, coercers=MappingProxyType(coercers))


class _ValModels(NamedTuple):
    request: type[RequestModelType] | None
    query: _MappingModelSpec[QueryDataModelType] | None
    path: _MappingModelSpec[PathDataModelType] | None


def endpoint(
    *permissions: UserPermission,
    requires_auth: bool = True,
    request_model: type[RequestModelType] | None = None,
    query_model: type[QueryDataModelType] | None = None,
    path_model: type[PathDataModelType] | None = None,
) -> Callable[
    [Callable[..., Coroutine[None, None, Response]]],
    Callable[..., Coroutine[None, None, Response]],
]:
    """Decorator for validating request data, user permissions, and response data.

    Args:
        permissions: The permissions required to access the route
        requires_auth: Whether authentication is required or not. Defaults to True.
        request_model: The model to use to validate the request.
        query_model: The adapter model to use to validate the query parameters.
        path_model: The adapter model to use to validate the query parameters.
    """

    def inner(
        func: Callable[..., Coroutine[None, None, Response]],
    ) -> Callable[[PulsarityRequest], Coroutine[None, None, Response]]:
        if not inspect.iscoroutinefunction(func):
            msg = f"{func} must be an async def coroutine function"
            raise TypeError(msg)

        base_kwargs = {"request", "query", "path"}
        function_kwargs = set(inspect.signature(func).parameters.keys())

        if not function_kwargs.issubset(base_kwargs):
            msg = (
                f"{func} uses incompatible argument names. "
                f"Arguments must be limited to {base_kwargs}"
            )
            raise KeyError(msg)

        _validate_compatibility(func, request_model, function_kwargs, "request")
        _validate_compatibility(func, query_model, function_kwargs, "query")
        _validate_compatibility(func, path_model, function_kwargs, "path")

        models = _ValModels(
            request_model,
            _build_mapping_spec(query_model) if query_model is not None else None,
            _build_mapping_spec(path_model) if path_model is not None else None,
        )

        if requires_auth:

            @functools.wraps(func)
            @requires(
                SystemDefaultPerms.AUTHENTICATED,
                status_code=HTTPStatusCodes.UNAUTHORIZED,
            )
            @requires(permissions, status_code=HTTPStatusCodes.FORBIDDEN)
            async def auth_wrapper(request: PulsarityRequest) -> Response:
                request_token = ctx.request_ctx.set(request)
                perm_token = ctx.user_permissions_ctx.set(request.auth.scopes)

                try:
                    return await _process_request(func, request, models)

                finally:
                    ctx.request_ctx.reset(request_token)
                    ctx.user_permissions_ctx.reset(perm_token)

            return auth_wrapper

        @functools.wraps(func)
        async def no_auth_wrapper(request: PulsarityRequest) -> Response:
            request_token = ctx.request_ctx.set(request)
            perm_token = ctx.user_permissions_ctx.set(request.auth.scopes)

            try:
                return await _process_request(func, request, models)

            finally:
                ctx.request_ctx.reset(request_token)
                ctx.user_permissions_ctx.reset(perm_token)

        return no_auth_wrapper

    return inner


def _validate_compatibility(
    func: Callable[..., Coroutine[None, None, Response]],
    model: type[_HttpModel] | None,
    used_kwargs: set[str],
    arg_id: str,
):
    """Validate the compatibility between the function and provided model."""
    if model is not None:
        if arg_id not in used_kwargs:
            msg = (
                f"'{arg_id}` must be an argument of the endpoint function "
                "when a request model has been provided"
            )
            raise KeyError(msg)

        if not issubclass(model, _HttpModel):
            msg = f"{func} query is not a subclass of {_HttpModel.__name__}"
            raise ValueError(msg)

    elif arg_id in used_kwargs:
        msg = (
            f"'{arg_id}` must NOT be an argument of the endpoint "
            f"function when a {arg_id} model has NOT been provided"
        )
        raise KeyError(msg)


def _coerce_mapping_params(
    coercers: Mapping[str, _ParamCoercer],
    raw_params: Mapping[str, Any],
) -> dict[str, Any]:
    """Coerce raw string query/path values using pre-resolved field coercers."""
    coerced: dict[str, Any] = {}

    for key, val in raw_params.items():
        coercer = coercers.get(key)

        if coercer is not None and isinstance(val, str):
            coerced[key] = coercer(val, key)
        else:
            coerced[key] = val

    return coerced


def _parse_mapping_model[T: _HttpModel](
    spec: _MappingModelSpec[T],
    raw_params: Mapping[str, Any],
    label: str,
) -> T:
    """Instantiate a query or path model, mapping type/value errors to HTTP 400/422."""
    try:
        coerced = _coerce_mapping_params(spec.coercers, raw_params)
        return spec.model(**coerced)
    except TypeError as ex:
        detail = f"{label} data used improper types"
        raise HTTPException(HTTPStatusCodes.BAD_REQUEST, detail) from ex
    except ValueError as ex:
        detail = f"{label} data failed validation"
        raise HTTPException(HTTPStatusCodes.UNPROCESSABLE_CONTENT, detail) from ex


async def _parse_request_kwargs(
    request: Request,
    val_models: _ValModels,
) -> dict[str, _HttpModel]:
    """Parse and validate protobuf body, query, and path models for a request."""
    kwargs: dict[str, _HttpModel] = {}

    if val_models.request is not None:
        content_type = request.headers.get("content-type")
        if content_type != "application/x-protobuf":
            detail = "Headers for protocol buffers were not included"
            raise HTTPException(HTTPStatusCodes.UNSUPPORTED_MEDIA_TYPE, detail)

        try:
            data = await request.body()
            kwargs["request"] = val_models.request.from_protobuf(data)
        except DecodeError as ex:
            detail = "Unable to decode protocol buffer data"
            raise HTTPException(HTTPStatusCodes.BAD_REQUEST, detail) from ex
        except ValueError as ex:
            detail = "Request data failed validation"
            raise HTTPException(HTTPStatusCodes.UNPROCESSABLE_CONTENT, detail) from ex

    if val_models.query is not None:
        kwargs["query"] = _parse_mapping_model(
            val_models.query, request.query_params, "Query parameter"
        )

    if val_models.path is not None:
        kwargs["path"] = _parse_mapping_model(
            val_models.path, request.path_params, "Request path"
        )

    return kwargs


async def _process_request(
    func: Callable[..., Coroutine[None, None, Response]],
    request: Request,
    val_models: _ValModels,
) -> Response:
    """Processes the incoming request."""
    kwargs = await _parse_request_kwargs(request, val_models)

    try:
        endpoint_result = await func(**kwargs)
    except UserValidationError as ex:
        raise HTTPException(HTTPStatusCodes.UNPROCESSABLE_CONTENT, str(ex)) from ex
    except ValueError as ex:
        detail = "A server errored occured while processing the request"
        raise HTTPException(HTTPStatusCodes.INTERNAL_SERVER_ERROR, detail) from ex

    if isinstance(endpoint_result, Response):
        return endpoint_result

    return Response()
