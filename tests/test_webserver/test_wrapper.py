"""Tests for HTTP endpoint wrapper signature validation and request handling."""

from dataclasses import field
from typing import TYPE_CHECKING, Any, override

import pytest
import pytest_asyncio
from httpx2 import ASGITransport, AsyncClient
from pulsarity._core._protobuf import http_pb2
from pulsarity._core.fields import (
    validate_bool_value,
    validate_float_value,
    validate_int_value,
    validate_str_value,
)
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._core.webserver.routes._wrapper import (
    PathDataModelType,
    ProtobufResponse,
    QueryDataModelType,
    RequestModelType,
    UserValidationError,
    endpoint,
    http_route_dataclass,
)
from starlette.applications import Starlette
from starlette.responses import Response
from starlette.routing import Route

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable


@http_route_dataclass
class _DemoRequest(RequestModelType):
    """Demo protobuf request model."""

    username: str

    def __post_init__(self) -> None:
        """Reject empty usernames."""
        if not self.username:
            msg = "username required"
            raise ValueError(msg)

    @classmethod
    @override
    def from_protobuf(cls, data: bytes) -> _DemoRequest:
        """Parse LoginRequest protobuf."""
        msg = http_pb2.LoginRequest.FromString(data)
        return cls(username=msg.username)


@http_route_dataclass
class _DemoQuery(QueryDataModelType):
    """Demo query parameter model."""

    limit: str

    def __post_init__(self) -> None:
        """Validate numeric limit."""
        if int(self.limit) <= 0:
            msg = "limit must be positive"
            raise ValueError(msg)


@http_route_dataclass
class _DemoPath(PathDataModelType):
    """Demo path parameter model."""

    item_id: str

    def __post_init__(self) -> None:
        """Validate numeric path parameter."""
        if int(self.item_id) <= 0:
            msg = "item_id must be positive"
            raise ValueError(msg)


_PB_HEADERS = {"Content-Type": "application/x-protobuf"}


@pytest_asyncio.fixture(name="wrapper_client")
async def _wrapper_client() -> AsyncGenerator[AsyncClient]:
    """Provide an ASGI client mounted to a test endpoint with all model types."""

    @endpoint(
        requires_auth=False,
        request_model=_DemoRequest,
        query_model=_DemoQuery,
        path_model=_DemoPath,
    )
    async def _handler(
        request: _DemoRequest, query: _DemoQuery, path: _DemoPath
    ) -> Response:
        if request.username == "crash":
            msg = "handler error"
            raise ValueError(msg)
        if request.username == "invalid":
            msg = "field value is out of range"
            raise UserValidationError(msg)
        if request.username == "empty":
            return None  # ty: ignore[invalid-explicit-return]
        return Response(f"{request.username}:{query.limit}:{path.item_id}")

    inner_app = Starlette(
        routes=[Route("/items/{item_id}", _handler, methods=["POST"])]
    )

    async def _attach_empty_auth(scope: Any, receive: Any, send: Any) -> None:
        scope["auth"] = type("_Auth", (), {"scopes": set()})()
        await inner_app(scope, receive, send)

    transport = ASGITransport(app=_attach_empty_auth)
    async with AsyncClient(transport=transport, base_url="https://localhost") as client:
        yield client


def test_protobuf_response_renders_serialized_bytes() -> None:
    """ProtobufResponse renders protobuf bytes with application/x-protobuf type."""
    msg = http_pb2.LoginResponse(password_reset_required=True)
    resp = ProtobufResponse(msg)

    assert resp.media_type == "application/x-protobuf"
    assert resp.body == msg.SerializeToString()


def _make_bad_arg_endpoint() -> None:
    @endpoint(requires_auth=False)
    async def _bad_arg(unexpected: str) -> Response:
        return Response(unexpected)


def _make_missing_req_arg_endpoint() -> None:
    @endpoint(requires_auth=False, request_model=_DemoRequest)
    async def _missing_req_arg() -> Response:
        return Response()


def _make_unexpected_query_arg_endpoint() -> None:
    @endpoint(requires_auth=False)
    async def _unexpected_query_arg(query: _DemoQuery) -> Response:
        return Response(query.limit)


def _make_non_http_model_endpoint() -> None:
    bad_model: Any = dict

    @endpoint(requires_auth=False, query_model=bad_model)
    async def _non_http_model(query: Any) -> Response:
        return Response(str(query))


@pytest.mark.parametrize(
    ("builder", "exc_type", "match"),
    [
        pytest.param(
            _make_bad_arg_endpoint,
            KeyError,
            "incompatible argument names",
            id="unexpected-kwarg",
        ),
        pytest.param(
            _make_missing_req_arg_endpoint,
            KeyError,
            "must be an argument",
            id="model-without-matching-arg",
        ),
        pytest.param(
            _make_unexpected_query_arg_endpoint,
            KeyError,
            "must NOT be an argument",
            id="arg-without-matching-model",
        ),
        pytest.param(
            _make_non_http_model_endpoint,
            ValueError,
            "not a subclass of _HttpModel",
            id="non-http-model-class",
        ),
    ],
)
def test_endpoint_signature_validation_errors(
    builder: Callable[[], None],
    exc_type: type[Exception],
    match: str,
) -> None:
    """endpoint decorator validates handler arguments against declared models."""
    with pytest.raises(exc_type, match=match):
        builder()


async def test_endpoint_happy_path_parses_request_query_and_path(
    wrapper_client: AsyncClient,
) -> None:
    """Valid protobuf request, query, and path parameters reach the handler."""
    body = http_pb2.LoginRequest(username="alice").SerializeToString()

    resp = await wrapper_client.post(
        "/items/7?limit=5", content=body, headers=_PB_HEADERS
    )

    assert resp.status_code == HTTPStatusCodes.OK
    assert resp.text == "alice:5:7"


async def test_endpoint_non_response_return_wraps_empty_200(
    wrapper_client: AsyncClient,
) -> None:
    """Returning a non-Response value wraps into an empty 200 OK response."""
    body = http_pb2.LoginRequest(username="empty").SerializeToString()

    resp = await wrapper_client.post(
        "/items/7?limit=5", content=body, headers=_PB_HEADERS
    )

    assert resp.status_code == HTTPStatusCodes.OK
    assert resp.content == b""


@pytest.mark.parametrize(
    ("url", "content", "headers", "expected_status"),
    [
        pytest.param(
            "/items/7?limit=5",
            http_pb2.LoginRequest(username="alice").SerializeToString(),
            {},
            HTTPStatusCodes.UNSUPPORTED_MEDIA_TYPE,
            id="missing-content-type",
        ),
        pytest.param(
            "/items/7?limit=5",
            http_pb2.LoginRequest(username="alice").SerializeToString(),
            {"Content-Type": "application/json"},
            HTTPStatusCodes.UNSUPPORTED_MEDIA_TYPE,
            id="wrong-content-type",
        ),
        pytest.param(
            "/items/7?limit=5",
            b"\xff\xff\xff",
            _PB_HEADERS,
            HTTPStatusCodes.BAD_REQUEST,
            id="corrupted-protobuf",
        ),
        pytest.param(
            "/items/7?limit=5",
            http_pb2.LoginRequest(username="").SerializeToString(),
            _PB_HEADERS,
            HTTPStatusCodes.UNPROCESSABLE_CONTENT,
            id="request-validation-error",
        ),
        pytest.param(
            "/items/7",
            http_pb2.LoginRequest(username="alice").SerializeToString(),
            _PB_HEADERS,
            HTTPStatusCodes.BAD_REQUEST,
            id="missing-query-param",
        ),
        pytest.param(
            "/items/7?limit=5&extra=1",
            http_pb2.LoginRequest(username="alice").SerializeToString(),
            _PB_HEADERS,
            HTTPStatusCodes.BAD_REQUEST,
            id="extra-query-param",
        ),
        pytest.param(
            "/items/7?limit=-1",
            http_pb2.LoginRequest(username="alice").SerializeToString(),
            _PB_HEADERS,
            HTTPStatusCodes.UNPROCESSABLE_CONTENT,
            id="query-validation-error",
        ),
        pytest.param(
            "/items/-5?limit=5",
            http_pb2.LoginRequest(username="alice").SerializeToString(),
            _PB_HEADERS,
            HTTPStatusCodes.UNPROCESSABLE_CONTENT,
            id="path-validation-error",
        ),
        pytest.param(
            "/items/7?limit=5",
            http_pb2.LoginRequest(username="crash").SerializeToString(),
            _PB_HEADERS,
            HTTPStatusCodes.INTERNAL_SERVER_ERROR,
            id="handler-exception",
        ),
        pytest.param(
            "/items/7?limit=5",
            http_pb2.LoginRequest(username="invalid").SerializeToString(),
            _PB_HEADERS,
            HTTPStatusCodes.UNPROCESSABLE_CONTENT,
            id="handler-user-validation-error",
        ),
    ],
)
async def test_endpoint_error_status_codes(
    wrapper_client: AsyncClient,
    url: str,
    content: bytes,
    headers: dict[str, str],
    expected_status: HTTPStatusCodes,
) -> None:
    """endpoint maps media-type, parse, validation, and handler errors to HTTP codes."""
    resp = await wrapper_client.post(url, content=content, headers=headers)

    assert resp.status_code == expected_status
    if expected_status == HTTPStatusCodes.UNPROCESSABLE_CONTENT and (
        b"invalid" in content
    ):
        assert resp.text == "field value is out of range"


@http_route_dataclass
class _TypedPath(PathDataModelType):
    """Typed path parameter model with an init=False slot."""

    item_id: int
    _cached: str = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        validate_int_value(self.item_id, name="item_id", min=1)
        object.__setattr__(self, "_cached", f"id:{self.item_id}")


@http_route_dataclass
class _TypedQuery(QueryDataModelType):
    """Typed query parameter model covering int, float, bool, and str fields."""

    count: int = 1
    ratio: float = 0.5
    enabled: bool = False
    label: str = "default"

    def __post_init__(self) -> None:
        validate_int_value(self.count, name="count", min=0)
        validate_float_value(self.ratio, name="ratio", min=0.0, max=1.0)
        validate_bool_value(self.enabled, name="enabled")
        validate_str_value(self.label, name="label", max_length=10)


@pytest_asyncio.fixture(name="typed_wrapper_client")
async def _typed_wrapper_client() -> AsyncGenerator[AsyncClient]:
    """Provide an ASGI client mounted to an endpoint with typed scalar coercion."""

    @endpoint(
        requires_auth=False,
        query_model=_TypedQuery,
        path_model=_TypedPath,
    )
    async def _typed_handler(query: _TypedQuery, path: _TypedPath) -> Response:
        return Response(
            f"{path.item_id}:{query.count}:{query.ratio}:{query.enabled}:{query.label}"
        )

    inner_app = Starlette(
        routes=[
            Route("/typed/{item_id}", _typed_handler),
            Route("/typed-int/{item_id:int}", _typed_handler),
        ]
    )

    async def _attach_empty_auth(scope: Any, receive: Any, send: Any) -> None:
        scope["auth"] = type("_Auth", (), {"scopes": set()})()
        await inner_app(scope, receive, send)

    transport = ASGITransport(app=_attach_empty_auth)
    async with AsyncClient(transport=transport, base_url="https://localhost") as client:
        yield client


@pytest.mark.parametrize(
    ("url", "expected_text"),
    [
        pytest.param("/typed/7", "7:1:0.5:False:default", id="defaults"),
        pytest.param(
            "/typed-int/8?count=%2B5&ratio=0.25&enabled=true&label=ok",
            "8:5:0.25:True:ok",
            id="int-path-and-true-bool",
        ),
        pytest.param(
            "/typed/3?count=0&ratio=1e-2&enabled=1",
            "3:0:0.01:True:default",
            id="scientific-float-and-1-bool",
        ),
        pytest.param(
            "/typed/3?enabled=FALSE",
            "3:1:0.5:False:default",
            id="false-uppercase-bool",
        ),
        pytest.param(
            "/typed/3?enabled=0",
            "3:1:0.5:False:default",
            id="zero-bool",
        ),
    ],
)
async def test_endpoint_coerces_typed_query_and_path_scalars(
    typed_wrapper_client: AsyncClient,
    url: str,
    expected_text: str,
) -> None:
    """Coerce scalar query/path strings while preserving existing typed params."""
    resp = await typed_wrapper_client.get(url)
    assert resp.status_code == HTTPStatusCodes.OK
    assert resp.text == expected_text


@pytest.mark.parametrize(
    ("url", "expected_status"),
    [
        pytest.param("/typed/abc", HTTPStatusCodes.BAD_REQUEST, id="non-int-path"),
        pytest.param("/typed/0", HTTPStatusCodes.UNPROCESSABLE_CONTENT, id="zero-path"),
        pytest.param("/typed/1?count=abc", HTTPStatusCodes.BAD_REQUEST, id="int-alpha"),
        pytest.param("/typed/1?count=1.5", HTTPStatusCodes.BAD_REQUEST, id="int-float"),
        pytest.param(
            "/typed/1?count=1_000", HTTPStatusCodes.BAD_REQUEST, id="int-underscore"
        ),
        pytest.param(
            "/typed/1?count=%205%20", HTTPStatusCodes.BAD_REQUEST, id="int-whitespace"
        ),
        pytest.param(
            "/typed/1?count=-1",
            HTTPStatusCodes.UNPROCESSABLE_CONTENT,
            id="int-below-min",
        ),
        pytest.param(
            "/typed/1?ratio=abc", HTTPStatusCodes.BAD_REQUEST, id="float-alpha"
        ),
        pytest.param(
            "/typed/1?ratio=1_0.5", HTTPStatusCodes.BAD_REQUEST, id="float-underscore"
        ),
        pytest.param(
            "/typed/1?ratio=%200.5%20",
            HTTPStatusCodes.BAD_REQUEST,
            id="float-whitespace",
        ),
        pytest.param("/typed/1?ratio=", HTTPStatusCodes.BAD_REQUEST, id="float-empty"),
        pytest.param(
            "/typed/1?ratio=nan", HTTPStatusCodes.UNPROCESSABLE_CONTENT, id="float-nan"
        ),
        pytest.param(
            "/typed/1?ratio=inf", HTTPStatusCodes.UNPROCESSABLE_CONTENT, id="float-inf"
        ),
        pytest.param(
            "/typed/1?ratio=1.5",
            HTTPStatusCodes.UNPROCESSABLE_CONTENT,
            id="float-above-max",
        ),
        pytest.param(
            "/typed/1?enabled=yes", HTTPStatusCodes.BAD_REQUEST, id="bool-yes"
        ),
        pytest.param("/typed/1?enabled=2", HTTPStatusCodes.BAD_REQUEST, id="bool-two"),
        pytest.param(
            "/typed/1?label=too-long-label",
            HTTPStatusCodes.UNPROCESSABLE_CONTENT,
            id="str-too-long",
        ),
        pytest.param(
            "/typed/1?unknown=1", HTTPStatusCodes.BAD_REQUEST, id="extra-query-param"
        ),
    ],
)
async def test_endpoint_typed_coercion_error_status_codes(
    typed_wrapper_client: AsyncClient,
    url: str,
    expected_status: HTTPStatusCodes,
) -> None:
    """Return 400 on bad scalar literals and 422 on non-finite or invalid values."""
    resp = await typed_wrapper_client.get(url)
    assert resp.status_code == expected_status


async def test_endpoint_enforces_permissions_even_when_requires_auth_is_false() -> None:
    """requires_auth=False still checks declared permissions with 403 FORBIDDEN."""

    @endpoint("events:read", requires_auth=False)
    async def _public_scoped() -> Response:
        return Response("ok")

    @endpoint("events:read", requires_auth=True)
    async def _authed_scoped() -> Response:
        return Response("ok")

    inner_app = Starlette(
        routes=[
            Route("/guest-scoped", _public_scoped),
            Route("/authed-scoped", _authed_scoped),
        ]
    )
    active_auth: dict[str, Any] = {
        "authenticated": False,
        "scopes": frozenset(),
    }

    async def _attach_auth(scope: Any, receive: Any, send: Any) -> None:
        scope["auth"] = type("_Auth", (), {"scopes": active_auth["scopes"]})()
        scope["user"] = type(
            "_User", (), {"is_authenticated": active_auth["authenticated"]}
        )()
        await inner_app(scope, receive, send)

    transport = ASGITransport(app=_attach_auth)
    async with AsyncClient(transport=transport, base_url="https://localhost") as client:
        # Guest lacking events:read gets 403 on requires_auth=False, 401 on True
        assert (
            await client.get("/guest-scoped")
        ).status_code == HTTPStatusCodes.FORBIDDEN
        assert (
            await client.get("/authed-scoped")
        ).status_code == HTTPStatusCodes.UNAUTHORIZED

        # Guest with events:read passes requires_auth=False, still 401 on True
        active_auth["scopes"] = frozenset({"events:read"})
        assert (await client.get("/guest-scoped")).status_code == HTTPStatusCodes.OK
        assert (
            await client.get("/authed-scoped")
        ).status_code == HTTPStatusCodes.UNAUTHORIZED

        # Authenticated user with events:read passes both
        active_auth["authenticated"] = True
        assert (await client.get("/authed-scoped")).status_code == HTTPStatusCodes.OK
