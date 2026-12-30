"""Protobuf and parameter models for HTTP REST API routes."""

import uuid
from dataclasses import field
from typing import Self, override

from pulsarity._core._protobuf import http_pb2, ui_pb2
from pulsarity._core.fields import (
    validate_bool_value,
    validate_int_value,
    validate_str_value,
)
from pulsarity._core.webserver.routes._wrapper import (
    PathDataModelType,
    QueryDataModelType,
    RequestModelType,
    http_route_dataclass,
)

_MAX_RACEFORMAT_NAME_LEN = 80
_MAX_RULESET_ID_LEN = 32


def _validate_non_empty_str(
    value: object,
    *,
    name: str,
    max_length: int | None = None,
) -> str:
    """Validate a string, strip outer whitespace, and reject empty values."""
    stripped = validate_str_value(value, name=name).strip()

    if not stripped:
        msg = f"{name} must not be empty"
        raise ValueError(msg)

    return validate_str_value(stripped, name=name, max_length=max_length)


@http_route_dataclass
class LoginRequest(RequestModelType):
    """Request to login to the server."""

    username: str
    password: str

    def __post_init__(self) -> None:
        validate_str_value(self.username, name="username")
        validate_str_value(self.password, name="password")

    @override
    @classmethod
    def from_protobuf(cls, data: bytes) -> Self:
        message = http_pb2.LoginRequest.FromString(data)
        return cls(message.username, message.password)


@http_route_dataclass
class ResetPasswordRequest(RequestModelType):
    """Request to reset a user's password."""

    old_password: str
    new_password: str

    def __post_init__(self) -> None:
        validate_str_value(self.old_password, name="old_password")
        validate_str_value(self.new_password, name="new_password")

    @override
    @classmethod
    def from_protobuf(cls, data: bytes) -> Self:
        message = http_pb2.ResetPasswordRequest.FromString(data)
        return cls(message.old_password, message.new_password)


@http_route_dataclass
class LookupParams(PathDataModelType):
    """Model for parsing object id path params."""

    id: int

    def __post_init__(self) -> None:
        validate_int_value(self.id, name="id", min=1)


@http_route_dataclass
class PaginationParams(QueryDataModelType):
    """Model for parsing pagination query parameters."""

    cursor: int = 0
    limit: int = 10

    def __post_init__(self) -> None:
        validate_int_value(self.cursor, name="cursor", min=0)
        validate_int_value(self.limit, name="limit", min=1)


@http_route_dataclass
class LocalizationPack(PathDataModelType):
    """Model for parsing localization pack key path params."""

    key: str

    def __post_init__(self) -> None:
        validate_str_value(self.key, name="key")


@http_route_dataclass
class UIElementParams(PathDataModelType):
    """Model for parsing 0-indexed UI element ID path params."""

    id: int

    def __post_init__(self) -> None:
        validate_int_value(self.id, name="id", min=0)


@http_route_dataclass
class UIValueUpdateRequest(RequestModelType):
    """Request payload for updating a registered `UIValueField`."""

    message: ui_pb2.UIValueUpdateRequest

    def __post_init__(self) -> None:
        if self.message.WhichOneof("update") is None:
            msg = "Value update payload is empty"
            raise ValueError(msg)

    @override
    @classmethod
    def from_protobuf(cls, data: bytes) -> Self:
        return cls(ui_pb2.UIValueUpdateRequest.FromString(data))


@http_route_dataclass
class UidParams(PathDataModelType):
    """Model for parsing registered plugin/timer/ruleset UID path params."""

    uid: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "uid", _validate_non_empty_str(self.uid, name="uid"))


@http_route_dataclass
class TimerIdParams(PathDataModelType):
    """Model for parsing active timer UUID path params."""

    id: str
    _timer_uuid: uuid.UUID = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        validated_id = validate_str_value(self.id, name="id")
        object.__setattr__(self, "_timer_uuid", uuid.UUID(validated_id))

    @property
    def timer_uuid(self) -> uuid.UUID:
        """Return the parsed `uuid.UUID` for this timer path parameter."""
        return self._timer_uuid


@http_route_dataclass
class CreateTimerRequest(RequestModelType):
    """Request payload for creating and starting a new timer instance."""

    uid: str
    config: ui_pb2.UIFormSubmission

    def __post_init__(self) -> None:
        object.__setattr__(self, "uid", _validate_non_empty_str(self.uid, name="uid"))

    @override
    @classmethod
    def from_protobuf(cls, data: bytes) -> Self:
        message = http_pb2.CreateTimerRequest.FromString(data)
        return cls(uid=message.uid, config=message.config)


@http_route_dataclass
class ReorderTimersRequest(RequestModelType):
    """Request payload for reordering active timer instances."""

    timer_ids: tuple[uuid.UUID, ...]

    @override
    @classmethod
    def from_protobuf(cls, data: bytes) -> Self:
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
        object.__setattr__(
            self,
            "name",
            _validate_non_empty_str(
                self.name, name="name", max_length=_MAX_RACEFORMAT_NAME_LEN
            ),
        )

        object.__setattr__(
            self,
            "ruleset_id",
            _validate_non_empty_str(
                self.ruleset_id, name="ruleset_id", max_length=_MAX_RULESET_ID_LEN
            ),
        )

        validate_int_value(self.stage_time_sec, name="stage_time_sec", min=0)
        validate_int_value(self.random_stage_delay, name="random_stage_delay", min=0)
        validate_bool_value(self.unlimited_time, name="unlimited_time")
        validate_int_value(self.race_time_sec, name="race_time_sec", min=0)
        validate_int_value(self.overtime_sec, name="overtime_sec", min=-1)

    @override
    @classmethod
    def from_protobuf(cls, data: bytes) -> Self:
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
