"""ORM classes for race class data."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Self, override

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

    from pulsarity._core.database.event.raceevent import RaceEvent
    from pulsarity._core.database.event.raceformat import RaceFormat
    from pulsarity._core.database.event.round import Round


class RaceClassAttribute(EntityAttributeBase, PulsarityMessageBase):
    """Typed, namespaced attribute values stored for each race class."""

    class Meta(EntityAttributeBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "event"
        table = "raceclass_attr"
        unique_together = (
            ("raceclass", "namespace", "name"),
            ("namespace", "name", "unique_key"),
        )
        indexes = (
            ("namespace", "name", "val_int"),
            ("namespace", "name", "val_str"),
        )

    raceclass: fields.ForeignKeyRelation[RaceClass] = fields.ForeignKeyField(
        "event.RaceClass",
        related_name="attributes",
    )

    @override
    def to_message(self) -> database_pb2.Attribute:
        attr_name = f"{self.namespace}:{self.name}" if self.namespace else self.name
        return database_pb2.Attribute(name=attr_name)


class RaceClass(PulsarityRaceBase):  # ty: ignore[missing-type-argument]
    """Database content for raceclasses."""

    class Meta(EntityAttributeBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "event"
        table = "raceclass"
        unique_together = (("event", "raceclass_num"),)

    lock = asyncio.Lock()
    """Use when claiming a new `raceclass_num` during initial creation"""

    name_ = fields.CharField(max_length=120)
    """The name of the raceclass"""
    event: fields.ForeignKeyRelation[RaceEvent] = fields.ForeignKeyField(
        "event.RaceEvent",
        related_name="raceclasses",
    )
    """The event the raceclass is assigned to"""
    raceclass_num = fields.IntField()
    """The numerical identifier of the race class in the event"""
    rounds: fields.ReverseRelation[Round]
    """The rounds assigned to the race class"""
    raceformat: fields.ForeignKeyRelation[RaceFormat] = fields.ForeignKeyField(
        "event.RaceFormat",
    )
    attributes: fields.ReverseRelation[RaceClassAttribute]
    """The attributes assigned to the race class"""

    @property
    def name(self) -> str:
        """Generates the displayed name for the user.

        Returns:
            The user's display name
        """
        if self.name_:
            return self.name_

        return f"Race Class {self.id}"

    @property
    async def max_round_num(self) -> int | None:
        """Gets the maximum value number used as a `raceclass_num` in a raceclass."""
        value = await self.rounds.all().annotate(max=Max("round_num")).first()

        if value is not None:
            return value.max  # ty: ignore[missing-attribute, unsound-return]

        return None

    async def get_next_round_num(self) -> int:
        """The next recommend `raceclass_num` to use.

        Returns:
            The recommended integer
        """
        value = await self.max_round_num

        if value is None:
            return 1

        return value + 1

    @override
    def to_message(self) -> database_pb2.RaceClass:
        attrs = (attribute.to_message() for attribute in self.attributes)
        return database_pb2.RaceClass(id=self.id, name=self.name, attributes=attrs)

    @override
    @classmethod
    def iterable_to_message(cls, iterable: Iterable[Self]):
        raceclasses = (raceclasses.to_message() for raceclasses in iterable)
        return database_pb2.RaceClasses(raceclasses=raceclasses)
