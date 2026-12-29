"""Abstract definition of database classes."""

from __future__ import annotations

from abc import abstractmethod
from typing import TYPE_CHECKING, Any, Self, override

from tortoise import fields
from tortoise.models import Model

if TYPE_CHECKING:
    from collections.abc import Iterable

    from google.protobuf.message import Message

JsonParsable = bool | str | int | float | None


class ScalarJSONField[T: JsonParsable](fields.JSONField[T]):
    """`JSONField` subclass that safely stores plain Python strings as JSON values."""

    @override
    def to_db_value(
        self,
        value: T | dict[Any, Any] | list[Any] | str | bytes | None,
        instance: type[Model] | Model,
    ) -> str | None:
        self.validate(value)

        if value is None:
            return None

        return self.encoder(value)

    @override
    def to_python_value(
        self,
        value: T | str | bytes | dict[Any, Any] | list[Any] | None,
    ) -> Any:
        if isinstance(value, (str, bytes)):
            try:
                return self.decoder(value)
            except ValueError:
                return value if isinstance(value, str) else value.decode()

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
