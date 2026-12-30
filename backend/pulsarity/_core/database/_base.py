"""Abstract definition of database classes."""

from __future__ import annotations

import datetime as dt
from abc import abstractmethod
from typing import TYPE_CHECKING, Any, Self, final, override

from google.protobuf import timestamp_pb2
from google.protobuf.message import Message
from tortoise import fields
from tortoise.models import Model

from pulsarity._core._protobuf import database_pb2

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

type ProtobufValue = (
    bool | int | float | str | bytes | dt.date | dt.time | dt.datetime | None
)


def _encode_datetime(value: dt.datetime) -> database_pb2.AttributeValue:
    """Encode a `datetime` into a protobuf `AttributeValue` timestamp."""
    ts = timestamp_pb2.Timestamp()
    ts.FromDatetime(value)
    return database_pb2.AttributeValue(datetime_value=ts)


_ATTRIBUTE_ENCODERS: dict[type, Callable[[Any], database_pb2.AttributeValue]] = {
    type(None): lambda _: database_pb2.AttributeValue(),
    bool: lambda v: database_pb2.AttributeValue(bool_value=v),
    int: lambda v: database_pb2.AttributeValue(int_value=int(v)),
    float: lambda v: database_pb2.AttributeValue(float_value=v),
    str: lambda v: database_pb2.AttributeValue(string_value=str(v)),
    bytes: lambda v: database_pb2.AttributeValue(bytes_value=v),
    dt.datetime: _encode_datetime,
    dt.date: lambda v: database_pb2.AttributeValue(date_value=v.isoformat()),
    dt.time: lambda v: database_pb2.AttributeValue(time_value=v.isoformat()),
}

_ATTRIBUTE_DECODERS: dict[
    str, Callable[[database_pb2.AttributeValue], ProtobufValue]
] = {
    "bool_value": lambda m: m.bool_value,
    "int_value": lambda m: m.int_value,
    "float_value": lambda m: m.float_value,
    "string_value": lambda m: m.string_value,
    "bytes_value": lambda m: m.bytes_value,
    "datetime_value": lambda m: m.datetime_value.ToDatetime(tzinfo=dt.UTC),
    "date_value": lambda m: dt.date.fromisoformat(m.date_value),
    "time_value": lambda m: dt.time.fromisoformat(m.time_value),
}


def encode_attribute_value(value: object) -> database_pb2.AttributeValue:
    """Encode a supported Python scalar or temporal value into `AttributeValue`.

    Supports `None`, `bool`, `int` (including `IntEnum` and `IntFlag`), `float`,
    `str` (including `StrEnum`), `bytes`, `datetime`, `date`, and `time`.

    Args:
        value: Python value to encode.

    Returns:
        Populated `database_pb2.AttributeValue` message.

    Raises:
        TypeError: If `value` is not a supported `ProtobufValue` type.
    """
    for cls in type(value).__mro__:
        encoder = _ATTRIBUTE_ENCODERS.get(cls)

        if encoder is not None:
            return encoder(value)

    msg = f"Unsupported protobuf attribute value type: {type(value).__name__}"
    raise TypeError(msg)


def decode_attribute_value(msg: database_pb2.AttributeValue) -> ProtobufValue:
    """Decode a `database_pb2.AttributeValue` message into a Python value.

    Args:
        msg: Protobuf `AttributeValue` message.

    Returns:
        The decoded native Python value, or `None` when the `oneof` is unset.
    """
    kind = msg.WhichOneof("value")

    if kind is None:
        return None

    return _ATTRIBUTE_DECODERS[kind](msg)


class _ProtobufBinaryField[T](fields.Field[T]):
    """Shared binary column metadata for Protobuf-backed Tortoise fields."""

    indexable = False
    SQL_TYPE = "BLOB"

    class _db_postgres:  # noqa: N801
        SQL_TYPE = "BYTEA"

    class _db_mysql:  # noqa: N801
        SQL_TYPE = "LONGBLOB"

    class _db_mssql:  # noqa: N801
        SQL_TYPE = "VARBINARY(MAX)"


@final
class ProtobufField[T: Message](_ProtobufBinaryField[T]):
    """Protocol buffer field with automatic message encoding and decoding.

    Note that filter or queryset-update operations are not supported.
    """

    __slots__ = ("message_type",)

    def __init__(
        self,
        message_type: type[T],
        **kwargs: Any,
    ) -> None:
        """Initialize a `ProtobufField` for a concrete protobuf message class."""
        super().__init__(**kwargs)
        self.message_type = message_type

    @override
    def to_db_value(
        self,
        value: T | bytes | bytearray | memoryview | None,
        instance: type[Model] | Model,
    ) -> bytes | None:
        """Serialize a protobuf message (or raw bytes) for database storage."""
        self.validate(value)

        if value is None:
            return None

        if isinstance(value, self.message_type):
            return value.SerializeToString()

        if isinstance(value, (bytes, bytearray, memoryview)):
            return bytes(value)

        msg = (
            f"Expected {self.message_type.__name__} or bytes, "
            f"got {type(value).__name__}"
        )
        raise TypeError(msg)

    @override
    def to_python_value(
        self,
        value: T | bytes | bytearray | memoryview | None,
    ) -> T | None:
        """Deserialize stored database bytes into the configured message type."""
        if value is None:
            return None

        if isinstance(value, self.message_type):
            return value

        if isinstance(value, (bytes, bytearray, memoryview)):
            return self.message_type.FromString(bytes(value))

        msg = (
            f"Expected {self.message_type.__name__} or bytes, "
            f"got {type(value).__name__}"
        )
        raise TypeError(msg)


@final
class ProtobufValueField[T: ProtobufValue = ProtobufValue](_ProtobufBinaryField[T]):
    """Protocol buffer field storing a typed scalar or temporal `ProtobufValue`.

    Values are serialized as `database_pb2.AttributeValue` bytes and decoded
    back into their native Python types when loaded from the database. Note
    that filter or queryset-update operations are not supported.
    """

    def to_python_value_for_input(self, value: T) -> T:
        """Validate user-supplied Python values on model construction.

        Tortoise invokes this hook instead of `to_python_value` for constructor
        kwargs, keeping user-supplied `bytes` values distinct from serialized
        protobuf bytes loaded from the database.
        """
        encode_attribute_value(value)
        return value

    @override
    def to_db_value(
        self,
        value: T | None,
        instance: type[Model] | Model,
    ) -> bytes | None:
        """Serialize a Python `ProtobufValue` to `AttributeValue` bytes."""
        self.validate(value)

        if value is None:
            return None

        return encode_attribute_value(value).SerializeToString()

    @override
    def to_python_value(
        self,
        value: T | bytes | bytearray | memoryview | None,
    ) -> Any:
        """Deserialize stored `AttributeValue` bytes back to a Python value."""
        if value is None:
            return None

        if isinstance(value, (bytes, bytearray, memoryview)):
            return decode_attribute_value(
                database_pb2.AttributeValue.FromString(bytes(value))
            )

        return value


class PulsarityBase(Model):
    """Base ORM Class for all database objects."""

    id = fields.IntField(primary_key=True)
    """Internal identifier"""

    @classmethod
    async def get_by_id(cls, id_: int) -> Self | None:
        """Attempt to retrieve an object by its id.

        Args:
            id_: The id of the object to search for

        Returns:
            The object from the database
        """
        return await cls.get_or_none(id=id_)


class PulsarityMessageBase(PulsarityBase):
    """An ABC Extention of `PulsarityBase` with a protobuf serialization method."""

    @abstractmethod
    def to_message(self) -> Message:
        """Convert to protocol buffer structure."""


class PulsarityRaceBase[T: PulsarityMessageBase, U: Message](PulsarityMessageBase):
    """An ABC Extention of `PulsarityMessageBase`.

    It includes the ability to preload object attributes and convert
    iterables to protocol buffer messages.

    WARNING: Tortoise's metaclass shadows __class_getitem__ which prevents the ability
    to use define specific types for the generic parameters of `PulsarityRaceBase`
    when subclassing.
    """

    attributes: fields.ReverseRelation[T]

    @classmethod
    async def get_by_id_with_attributes(cls, id_: int) -> Self | None:
        """Attempt to retrieve an object by its id.

        Args:
            id_: The id of the object to search for

        Returns:
            The object from the database
        """
        return await cls.get_or_none(id=id_).prefetch_related("attributes")

    @classmethod
    @abstractmethod
    def iterable_to_message(cls, iterable: Iterable[Self]) -> U:
        """Convert iterable to protocol buffer structure."""
