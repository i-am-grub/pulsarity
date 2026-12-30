"""Tests for HTTP endpoint wrapper signature validation and request handling."""

from typing import TYPE_CHECKING, Any, override

import pytest
import pytest_asyncio
from httpx2 import ASGITransport, AsyncClient
from pulsarity._core._protobuf import http_pb2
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
