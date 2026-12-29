"""Protobuf and parameter models for HTTP REST API routes."""

from typing import override

from pulsarity._core._protobuf import http_pb2, ui_pb2
from pulsarity._core.webserver._wrapper import (
    PathDataModelType,
    QueryDataModelType,
    RequestModelType,
    http_route_dataclass,
)


@http_route_dataclass
class LoginRequest(RequestModelType):
    """Request to login to the server."""

    username: str
    password: str

    @override
    @classmethod
    def from_protobuf(cls, data: bytes):
        message = http_pb2.LoginRequest.FromString(data)
        return cls(message.username, message.password)


@http_route_dataclass
class ResetPasswordRequest(RequestModelType):
    """Request to reset a user's password."""

    old_password: str
    new_password: str

    @override
    @classmethod
    def from_protobuf(cls, data: bytes):
        message = http_pb2.ResetPasswordRequest.FromString(data)
        return cls(message.old_password, message.new_password)


@http_route_dataclass
class LookupParams(PathDataModelType):
    """Model for parsing object id path params."""

    id: int

    def __post_init__(self) -> None:
        if not isinstance(self.id, int) or self.id <= 0:
            msg = "Invalid path value"
            raise ValueError(msg)


@http_route_dataclass
class PaginationParams(QueryDataModelType):
    """Model for parsing pagination query parameters."""

    cursor: int = 0
    limit: int = 10

    def __post_init__(self) -> None:
        if not isinstance(self.cursor, int) or self.cursor < 0:
            msg = "Invalid cursor value"
            raise ValueError(msg)
        if not isinstance(self.limit, int) or self.limit <= 0:
            msg = "Invalid limit value"
            raise ValueError(msg)


@http_route_dataclass
class LocalizationPack(PathDataModelType):
    """Model for parsing localization pack key path params."""

    key: str


@http_route_dataclass
class UIElementParams(PathDataModelType):
    """Model for parsing 0-indexed UI element ID path params."""

    id: int

    def __post_init__(self) -> None:
        if not isinstance(self.id, int) or self.id < 0:
            msg = "Invalid element id"
            raise ValueError(msg)


@http_route_dataclass
class UIValueUpdateRequest(RequestModelType):
    """Request payload for updating a registered `UIValueField`."""

    message: ui_pb2.UIValueUpdateRequest

    @override
    @classmethod
    def from_protobuf(cls, data: bytes):
        message = ui_pb2.UIValueUpdateRequest.FromString(data)
        if message.WhichOneof("update") is None:
            msg = "Value update payload is empty"
            raise ValueError(msg)
        return cls(message)
