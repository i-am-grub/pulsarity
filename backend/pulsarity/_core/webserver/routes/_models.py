"""Protobuf and parameter models for HTTP REST API routes."""

import uuid
from typing import override

from pulsarity._core._protobuf import http_pb2, ui_pb2
from pulsarity._core.webserver.routes._wrapper import (
    PathDataModelType,
    QueryDataModelType,
    RequestModelType,
    http_route_dataclass,
)

_MAX_RACEFORMAT_NAME_LEN = 80
_MAX_RULESET_ID_LEN = 32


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


@http_route_dataclass
class UidParams(PathDataModelType):
    """Model for parsing registered plugin/timer/ruleset UID path params."""

    uid: str

    def __post_init__(self) -> None:
        if not self.uid.strip():
            msg = "Identifier must not be empty"
            raise ValueError(msg)


@http_route_dataclass
class TimerIdParams(PathDataModelType):
    """Model for parsing active timer UUID path params."""

    id: str

    def __post_init__(self) -> None:
        uuid.UUID(self.id)

    @property
    def timer_uuid(self) -> uuid.UUID:
        """Return the parsed `uuid.UUID` for this timer path parameter."""
        return uuid.UUID(self.id)


@http_route_dataclass
class CreateTimerRequest(RequestModelType):
    """Request payload for creating and starting a new timer instance."""

    uid: str
    config: ui_pb2.UIFormSubmission

    def __post_init__(self) -> None:
        if not self.uid.strip():
            msg = "Timer uid must not be empty"
            raise ValueError(msg)

    @override
    @classmethod
    def from_protobuf(cls, data: bytes):
        message = http_pb2.CreateTimerRequest.FromString(data)
        return cls(uid=message.uid, config=message.config)


@http_route_dataclass
class ReorderTimersRequest(RequestModelType):
    """Request payload for reordering active timer instances."""

    timer_ids: tuple[uuid.UUID, ...]

    @override
    @classmethod
    def from_protobuf(cls, data: bytes):
        message = http_pb2.ReorderTimersRequest.FromString(data)
        parsed = tuple(uuid.UUID(raw_id) for raw_id in message.timer_ids)
        return cls(timer_ids=parsed)


@http_route_dataclass
class RaceFormatRequest(RequestModelType):
    """Request payload for creating or updating a `RaceFormat`."""

    name: str
    stage_time_sec: int
    random_stage_delay: int
    unlimited_time: bool
    race_time_sec: int
    overtime_sec: int
    ruleset_id: str
    custom_fields: ui_pb2.UIFormSubmission

    def __post_init__(self) -> None:
        stripped_name = self.name.strip()

        if not stripped_name or len(stripped_name) > _MAX_RACEFORMAT_NAME_LEN:
            msg = f"Name must be 1 to {_MAX_RACEFORMAT_NAME_LEN} characters"
            raise ValueError(msg)

        stripped_ruleset = self.ruleset_id.strip()

        if not stripped_ruleset or len(stripped_ruleset) > _MAX_RULESET_ID_LEN:
            msg = f"Ruleset ID must be 1 to {_MAX_RULESET_ID_LEN} characters"
            raise ValueError(msg)

        if self.stage_time_sec < 0:
            msg = "stage_time_sec must be >= 0"
            raise ValueError(msg)

        if self.random_stage_delay < 0:
            msg = "random_stage_delay must be >= 0"
            raise ValueError(msg)

        if self.race_time_sec < 0:
            msg = "race_time_sec must be >= 0"
            raise ValueError(msg)

        if self.overtime_sec < -1:
            msg = "overtime_sec must be >= -1"
            raise ValueError(msg)

    @override
    @classmethod
    def from_protobuf(cls, data: bytes):
        message = http_pb2.RaceFormatRequest.FromString(data)
        return cls(
            name=message.name,
            stage_time_sec=message.stage_time_sec,
            random_stage_delay=message.random_stage_delay,
            unlimited_time=message.unlimited_time,
            race_time_sec=message.race_time_sec,
            overtime_sec=message.overtime_sec,
            ruleset_id=message.ruleset_id,
            custom_fields=message.custom_fields,
        )
