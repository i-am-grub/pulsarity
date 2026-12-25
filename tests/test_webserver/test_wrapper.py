"""Tests for HTTP endpoint wrapper signature validation and request handling."""

from typing import Any, override

import pytest
from httpx2 import ASGITransport, AsyncClient
from pulsarity._core._protobuf import http_pb2
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._core.webserver._wrapper import (
    PathDataModelType,
    ProtobufResponse,
    QueryDataModelType,
    RequestModelType,
    endpoint,
    http_route_dataclass,
)
from starlette.applications import Starlette
from starlette.responses import Response
from starlette.routing import Route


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


def test_protobuf_response_renders_serialized_bytes() -> None:
    """Verify ProtobufResponse renders protobuf bytes with protobuf media type."""
    msg = http_pb2.LoginResponse(password_reset_required=True)
    resp = ProtobufResponse(msg)

    assert resp.media_type == "application/x-protobuf"
    assert resp.body == msg.SerializeToString()


def test_endpoint_signature_validation_errors() -> None:
    """Verify endpoint rejects invalid kwargs, missing/extra models, and non-models."""
    with pytest.raises(KeyError, match="incompatible argument names"):

        @endpoint(requires_auth=False)
        async def _bad_arg(unexpected: str) -> Response:
            return Response(unexpected)

    with pytest.raises(KeyError, match="must be an argument"):

        @endpoint(requires_auth=False, request_model=_DemoRequest)
        async def _missing_req_arg() -> Response:
            return Response()

    with pytest.raises(KeyError, match="must NOT be an argument"):

        @endpoint(requires_auth=False)
        async def _unexpected_query_arg(query: _DemoQuery) -> Response:
            return Response(query.limit)

    bad_model: Any = dict
    with pytest.raises(ValueError, match="not a subclass of _HttpModel"):

        @endpoint(requires_auth=False, query_model=bad_model)
        async def _non_http_model(query: Any) -> Response:
            return Response(str(query))


async def test_endpoint_request_query_path_and_error_status_codes() -> None:
    """Verify endpoint wrapper handles valid calls and 400/415/422/500 responses."""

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
        if request.username == "empty":
            return None  # ty: ignore[invalid-explicit-return]
        return Response(f"{request.username}:{query.limit}:{path.item_id}")

    async def _attach_empty_auth(scope: Any, receive: Any, send: Any) -> None:
        scope["auth"] = type("_Auth", (), {"scopes": set()})()
        await inner_app(scope, receive, send)

    inner_app = Starlette(
        routes=[Route("/items/{item_id}", _handler, methods=["POST"])]
    )
    transport = ASGITransport(app=_attach_empty_auth)

    pb_headers = {"Content-Type": "application/x-protobuf"}
    valid_body = http_pb2.LoginRequest(username="alice").SerializeToString()

    async with AsyncClient(transport=transport, base_url="https://localhost") as client:
        # Happy path
        ok = await client.post(
            "/items/7?limit=5", content=valid_body, headers=pb_headers
        )
        assert ok.status_code == HTTPStatusCodes.OK
        assert ok.text == "alice:5:7"

        # Non-Response return wraps into empty 200 Response
        empty_body = http_pb2.LoginRequest(username="empty").SerializeToString()
        empty_resp = await client.post(
            "/items/7?limit=5", content=empty_body, headers=pb_headers
        )
        assert empty_resp.status_code == HTTPStatusCodes.OK

        # Missing protobuf header -> 415
        bad_ct = await client.post("/items/7?limit=5", content=valid_body)
        assert bad_ct.status_code == HTTPStatusCodes.UNSUPPORTED_MEDIA_TYPE

        # Corrupted protobuf -> 400
        bad_pb = await client.post(
            "/items/7?limit=5", content=b"\xff\xff\xff", headers=pb_headers
        )
        assert bad_pb.status_code == HTTPStatusCodes.BAD_REQUEST

        # Request validation ValueError -> 422
        invalid_req = http_pb2.LoginRequest(username="").SerializeToString()
        resp_422_req = await client.post(
            "/items/7?limit=5", content=invalid_req, headers=pb_headers
        )
        assert resp_422_req.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT

        # Query missing/extra -> 400; Query ValueError -> 422
        resp_400_q = await client.post(
            "/items/7", content=valid_body, headers=pb_headers
        )
        assert resp_400_q.status_code == HTTPStatusCodes.BAD_REQUEST
        resp_422_q = await client.post(
            "/items/7?limit=-1", content=valid_body, headers=pb_headers
        )
        assert resp_422_q.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT

        # Path ValueError -> 422
        resp_422_p = await client.post(
            "/items/-5?limit=5", content=valid_body, headers=pb_headers
        )
        assert resp_422_p.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT

        # Handler ValueError -> 500
        crash_body = http_pb2.LoginRequest(username="crash").SerializeToString()
        resp_500 = await client.post(
            "/items/7?limit=5", content=crash_body, headers=pb_headers
        )
        assert resp_500.status_code == HTTPStatusCodes.INTERNAL_SERVER_ERROR
