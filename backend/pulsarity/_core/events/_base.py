"""Event Abstractions."""

import itertools
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, fields
from enum import Enum, unique
from functools import partial
from typing import TYPE_CHECKING, Any, ClassVar, Self, dataclass_transform
from uuid import UUID

from pulsarity._core._protobuf.websocket_pb2 import (
    EventID,
    WebsocketEvent,
)

if TYPE_CHECKING:
    from collections.abc import Set as AbstractSet

    from pulsarity._core.database.permission import SystemPerms

server_evt_registry: dict[EventID, type[ServerEventData]] = {}
client_evt_registry: dict[EventID, type[ClientEventData]] = {}


@unique
class EvtPriority(Enum):
    """The priority of the event over other events that may be queued."""

    HIGHEST = 1
    HIGHER = 2
    HIGH = 3
    MEDIUM = 4
    LOW = 5
    LOWER = 6
    LOWEST = 7

    def __lt__(self, other: object) -> bool:
        """Return whether this priority outranks another priority."""
        if not isinstance(other, EvtPriority):
            return NotImplemented

        return self.value < other.value


@dataclass_transform(frozen_default=True)
def server_event[T: ServerEventData](cls: type[T]) -> type[T]:
    """Decorator for generating registering system event handlers as dataclasses."""
    if cls.event_id in server_evt_registry:
        msg = f"Class with event_id={cls.event_id} already registered"
        raise ValueError(msg)

    if issubclass(cls, ServerEventData):
        data_cls = dataclass(cls, frozen=True, slots=True)
        server_evt_registry[cls.event_id] = data_cls
        return data_cls  # ty: ignore[unsound-return]

    msg = f"{cls.__name__} is not a subclass of {ServerEventData.__name__}"
    raise TypeError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class ServerEventData(ABC):
    """ABC for event data originating on the server."""

    _counter: ClassVar = itertools.count()
    """Event data ID generator"""

    event_id: ClassVar[EventID]
    """Protocol buffer event id"""
    priority: ClassVar[EvtPriority]
    """Outgoing priority"""
    permission: ClassVar[SystemPerms | str | None]
    """Outgoing required client permission (`None` allows any connected subscriber)"""

    _id: int = field(default_factory=partial(next, _counter), init=False)
    """ID of the event data"""
    uuid: UUID = field(default_factory=uuid.uuid4)
    """Unique instance identifier"""
    _cached_message: bytes | None = field(default=None, init=False)
    """Serialized message cache"""

    def is_authorized(self, scopes: AbstractSet[str]) -> bool:
        """Return whether a subscriber holding `scopes` may receive this event."""
        return self.permission is None or self.permission in scopes

    def serialize_message(self) -> bytes:
        """Generate a serialized message from the server event."""
        return WebsocketEvent(
            uuid=self.uuid.bytes,
            event_id=self.event_id,
        ).SerializeToString()

    def message_dump_protobuf(self) -> bytes:
        """Serialize as a protocol buffer message.

        This method will cache a serialized method in the event it is
        distributed to more than one client.
        """
        if self._cached_message is None:
            serialized_message = self.serialize_message()
            object.__setattr__(self, "_cached_message", serialized_message)
        return self._cached_message  # ty: ignore[invalid-explicit-return]

    def to_callback_data(self) -> dict[str, Any]:
        """Return a shallow dict of public event fields for callback invocation."""
        return {
            f.name: getattr(self, f.name)
            for f in fields(self)
            if not f.name.startswith("_")
        }

    def __lt__(self, other: object) -> bool:
        """Order server events by priority then creation sequence."""
        if not isinstance(other, ServerEventData):
            return NotImplemented

        return (self.priority, self._id) < (other.priority, other._id)


@dataclass_transform(frozen_default=True)
def client_event[T: ClientEventData](cls: type[T]) -> type[T]:
    """Decorator for generating registering client event handlers as dataclasses."""
    if cls.event_id in client_evt_registry:
        msg = f"Class with event_id={cls.event_id} already used"
        raise ValueError(msg)

    if issubclass(cls, ClientEventData):
        data_cls = dataclass(cls, frozen=True, slots=True)
        client_evt_registry[cls.event_id] = data_cls
        return data_cls  # ty: ignore[unsound-return]

    msg = f"{cls.__name__} is not a subclass of {ClientEventData.__name__}"
    raise TypeError(msg)


@dataclass(frozen=True, slots=True)
class ClientEventData(ABC):
    """ABC for event data originating on the client."""

    event_id: ClassVar[EventID]
    """Protocol buffer event id"""
    permission: ClassVar[SystemPerms | str | None]
    """Incoming required client permission (`None` allows any duplex subscriber)"""

    uuid: UUID
    """Unique identifier"""

    @classmethod
    def from_ws_event(cls, msg: WebsocketEvent) -> Self:
        """Parse event from websocket data.

        Any additiional validation for the parsed data should run here.
        It is safe to raise TypeError or ValueError.
        """
        uuid = UUID(bytes=msg.uuid)
        return cls(uuid)

    @abstractmethod
    async def execute(self) -> None:
        """Execute the client event."""
