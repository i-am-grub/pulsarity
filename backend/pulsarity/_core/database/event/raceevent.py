"""ORM classes for event data."""

from __future__ import annotations

from typing import TYPE_CHECKING, Self, override

from google.protobuf import timestamp_pb2
from tortoise import fields
from tortoise.functions import Max

from pulsarity._core._protobuf import database_pb2
from pulsarity._core.database._base import (
    EntityAttributeBase,
    PulsarityMessageBase,
    PulsarityRaceBase,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pulsarity._core.database.event.raceclass import RaceClass


class RaceEventAttribute(EntityAttributeBase, PulsarityMessageBase):
    """Typed, namespaced attribute values stored for each race event."""

    class Meta(EntityAttributeBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "event"
        table = "raceevent_attr"
        unique_together = (
            ("event", "namespace", "name"),
            ("namespace", "name", "unique_key"),
        )
        indexes = (
            ("namespace", "name", "val_int"),
            ("namespace", "name", "val_str"),
        )

    event: fields.ForeignKeyRelation[RaceEvent] = fields.ForeignKeyField(
        "event.RaceEvent",
        related_name="attributes",
    )

    @override
    def to_message(self) -> database_pb2.Attribute:
        attr_name = f"{self.namespace}:{self.name}" if self.namespace else self.name
        return database_pb2.Attribute(name=attr_name)


class RaceEvent(PulsarityRaceBase):  # ty: ignore[missing-type-argument]
    """Database content for race events."""

    class Meta(EntityAttributeBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "event"
        table = "raceevent"

    name_ = fields.CharField(max_length=120, null=True)
    """The name of the event"""
    date = fields.DatetimeField(auto_now_add=True)
    """The date of the event"""
    raceclasses: fields.ReverseRelation[RaceClass]
    """The race classes assigned to the event"""
    attributes: fields.ReverseRelation[RaceEventAttribute]
    """The attributes assigned to the event"""

    @property
    def name(self) -> str:
        """Generates the displayed name for the user.

        :return: The user's display name
        """
        if self.name_ is not None:
            return self.name_

        return f"RaceEvent {self.id}"

    @property
    async def max_raceclass_num(self) -> int | None:
        """Gets the maximum value number used as a `raceclass_num` in a raceclass."""
        value = await self.raceclasses.all().annotate(max=Max("raceclass_num")).first()

        if value is not None:
            return value.max  # ty: ignore[missing-attribute, unsound-return]

        return None

    async def get_next_raceclass_num(self) -> int:
        """The next recommend `raceclass_num` to use.

        Returns:
            The recommended integer
        """
        value = await self.max_raceclass_num

        if value is None:
            return 1

        return value + 1

    def __lt__(self, obj: Self) -> bool:
        """Less than comparsion operator. Enables sorting by dates."""
        return self.date < obj.date

    @override
    def to_message(self) -> database_pb2.RaceEvent:
        attrs = (attribute.to_message() for attribute in self.attributes)
        date = timestamp_pb2.Timestamp()
        date.FromDatetime(self.date)
        return database_pb2.RaceEvent(
            id=self.id,
            name=self.name,
            date=date,
            attributes=attrs,
        )

    @override
    @classmethod
    def iterable_to_message(cls, iterable: Iterable[Self]):
        """Convert iterable to protocol buffer structure."""
        evts = (evt.to_message() for evt in iterable)
        return database_pb2.RaceEvents(events=evts)
