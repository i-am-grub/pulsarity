"""Abstract definition of database classes."""

from __future__ import annotations

import datetime as dt
import math
from abc import abstractmethod
from enum import Enum
from typing import TYPE_CHECKING, Any, Self, final, override

from google.protobuf.message import Message
from tortoise import fields
from tortoise.models import Model

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

type AttributeScalar = bool | int | float | str | dt.date | dt.time | dt.datetime | None

_VALUE_COLUMNS: tuple[str, ...] = (
    "val_bool",
    "val_int",
    "val_float",
    "val_str",
    "val_date",
    "val_time",
    "val_datetime",
)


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


def _unwrap_scalar(value: object) -> AttributeScalar:
    """Unwrap `Enum` values and validate supported scalar/temporal types."""
    current = value

    while isinstance(current, Enum):
        current = current.value

    if current is None or isinstance(
        current, (bool, int, float, str, dt.datetime, dt.date, dt.time)
    ):
        if isinstance(current, float) and not math.isfinite(current):
            msg = "Attribute float value must be finite"
            raise ValueError(msg)

        return current

    msg = f"Unsupported attribute value type: {type(current).__name__}"
    raise TypeError(msg)


def _normalize_datetime_utc(value: dt.datetime) -> dt.datetime:
    """Normalize a `datetime` to timezone-aware UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.UTC)

    return value.astimezone(dt.UTC)


_TYPE_CLASSIFIERS: tuple[tuple[type, str, str], ...] = (
    (bool, "bool", "val_bool"),
    (int, "int", "val_int"),
    (float, "float", "val_float"),
    (str, "str", "val_str"),
    (dt.datetime, "datetime", "val_datetime"),
    (dt.date, "date", "val_date"),
    (dt.time, "time", "val_time"),
)


def _classify_scalar(value: AttributeScalar) -> tuple[str, str | None, Any]:
    """Map a scalar value to `(value_type, column_name, normalized_db_value)`."""
    if value is None:
        return ("null", None, None)

    for py_type, type_name, col_name in _TYPE_CLASSIFIERS:
        if isinstance(value, py_type):
            if isinstance(value, dt.datetime):
                normalized: Any = _normalize_datetime_utc(value)
            elif isinstance(value, dt.time):
                normalized = value.isoformat()
            else:
                normalized = value

            return (type_name, col_name, normalized)

    msg = f"Unsupported attribute value type: {type(value).__name__}"
    raise TypeError(msg)


def _decode_time(raw: object) -> dt.time | None:
    """Decode an ISO-8601 time string from `val_time`."""
    return dt.time.fromisoformat(raw) if isinstance(raw, str) else None


def _decode_datetime(raw: object) -> dt.datetime | None:
    """Decode and UTC-normalize a `datetime` from `val_datetime`."""
    return _normalize_datetime_utc(raw) if isinstance(raw, dt.datetime) else None


_VALUE_DECODERS: dict[str, tuple[str, Callable[[Any], AttributeScalar]]] = {
    "bool": ("val_bool", lambda v: v),
    "int": ("val_int", lambda v: int(v) if v is not None else None),
    "float": ("val_float", lambda v: v),
    "str": ("val_str", lambda v: v),
    "date": ("val_date", lambda v: v),
    "time": ("val_time", _decode_time),
    "datetime": ("val_datetime", _decode_datetime),
}


class TypedValueModel(PulsarityBase):
    """Abstract ORM base storing typed scalar/temporal values in queryable columns."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        abstract = True

    value_type = fields.CharField(max_length=16)
    """Active value discriminator (`null`, `bool`, `int`, `float`, etc.)"""
    val_bool = fields.BooleanField(null=True)
    """Stored boolean value"""
    val_int = fields.BigIntField(null=True)
    """Stored 64-bit integer value"""
    val_float = fields.FloatField(null=True)
    """Stored floating-point value"""
    val_str = fields.TextField(null=True)
    """Stored text value"""
    val_date = fields.DateField(null=True)
    """Stored calendar date value"""
    val_time = fields.CharField(max_length=32, null=True)
    """Stored ISO-8601 time-of-day value"""
    val_datetime = fields.DatetimeField(null=True)
    """Stored UTC datetime value"""

    @classmethod
    def encode_value_columns(cls, value: object) -> dict[str, Any]:
        """Build column kwargs for persisting `value` on a `TypedValueModel` row."""
        scalar = _unwrap_scalar(value)
        value_type, active_col, db_val = _classify_scalar(scalar)
        columns: dict[str, Any] = dict.fromkeys(_VALUE_COLUMNS)
        columns["value_type"] = value_type

        if active_col is not None:
            columns[active_col] = db_val

        return columns

    @classmethod
    def filter_kwargs_for_value(cls, value: object) -> dict[str, Any]:
        """Build Tortoise `.filter()` kwargs matching `value`."""
        scalar = _unwrap_scalar(value)
        value_type, active_col, db_val = _classify_scalar(scalar)

        if active_col is None:
            return {"value_type": value_type}

        return {"value_type": value_type, active_col: db_val}

    def get_value(self) -> AttributeScalar:
        """Decode and return the native Python value stored in this row."""
        if self.value_type == "null":
            return None

        entry = _VALUE_DECODERS.get(self.value_type)

        if entry is None:
            msg = f"Unknown stored attribute value_type: {self.value_type!r}"
            raise ValueError(msg)

        col_name, decoder = entry
        return decoder(getattr(self, col_name))

    def set_value(self, value: object) -> None:
        """Assign all typed value columns from `value` without saving."""
        for col, col_val in self.encode_value_columns(value).items():
            setattr(self, col, col_val)


_UNIQUE_KEY_FORMATTERS: dict[str, Callable[[Any], str]] = {
    "bool": lambda v: "b:1" if v else "b:0",
    "int": lambda v: f"i:{v}",
    "float": lambda v: f"f:{0.0 if v == 0 else v!r}",
    "str": lambda v: f"s:{v}",
    "datetime": lambda v: f"dt:{v.isoformat()}",
    "date": lambda v: f"d:{v.isoformat()}",
    "time": lambda v: f"t:{v}",
}


class EntityAttributeBase(TypedValueModel):
    """Abstract ORM base for namespaced, indexable, unique-capable attributes."""

    class Meta(TypedValueModel.Meta):
        """Tortoise ORM metadata."""

        abstract = True

    namespace = fields.CharField(max_length=64)
    """Owning plugin or subsystem namespace"""
    name = fields.CharField(max_length=80)
    """Field name within the namespace"""
    unique_key = fields.CharField(max_length=512, null=True)
    """Canonical uniqueness token populated only when `unique=True` and non-null"""

    @classmethod
    def compute_unique_key(cls, value: object) -> str | None:
        """Compute canonical uniqueness key for non-null values, or `None`."""
        scalar = _unwrap_scalar(value)
        value_type, _, db_val = _classify_scalar(scalar)

        if value_type == "null":
            return None

        return _UNIQUE_KEY_FORMATTERS[value_type](db_val)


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
