"""ORM classes for heat data."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Self, override

from tortoise import fields

from pulsarity._core._protobuf import database_pb2
from pulsarity._core.database._base import (
    EntityAttributeBase,
    PulsarityMessageBase,
    PulsarityRaceBase,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pulsarity._core.database.event.round import Round
    from pulsarity._core.database.event.slot import Slot


class HeatAttribute(EntityAttributeBase, PulsarityMessageBase):
    """Typed, namespaced attribute values stored for each heat."""

    class Meta(EntityAttributeBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "event"
        table = "heat_attr"
        unique_together = (
            ("heat", "namespace", "name"),
            ("namespace", "name", "unique_key"),
        )

    heat: fields.ForeignKeyRelation[Heat] = fields.ForeignKeyField(
        "event.Heat",
        related_name="attributes",
    )

    @override
    def to_message(self) -> database_pb2.Attribute:
        attr_name = f"{self.namespace}:{self.name}" if self.namespace else self.name
        return database_pb2.Attribute(name=attr_name)


class Heat(PulsarityRaceBase):  # ty: ignore[missing-type-argument]
    """Database content for race heats."""

    class Meta(EntityAttributeBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "event"
        table = "heat"
        unique_together = (("round", "heat_num"),)

    lock = asyncio.Lock()
    """Use when claiming a new `heat_num` during initial creation"""

    round: fields.ForeignKeyRelation[Round] = fields.ForeignKeyField(
        "event.Round",
        related_name="heats",
    )
    """The round the heat is assigned to"""
    heat_num = fields.IntField(null=False)
    """The numerical identifer of the heat within the round"""
    slots: fields.ReverseRelation[Slot]
    """The slots assigned to the heat"""
    completed = fields.BooleanField(default=False)
    """Whether the heat has been completed or not"""
    attributes: fields.ReverseRelation[HeatAttribute]
    """The attributes assigned to the heat"""

    @override
    def to_message(self) -> database_pb2.Heat:
        attrs = (attr.to_message() for attr in self.attributes)
        return database_pb2.Heat(id=self.id, heat_num=self.heat_num, attributes=attrs)

    @override
    @classmethod
    def iterable_to_message(cls, iterable: Iterable[Self]):
        heats = (heat.to_message() for heat in iterable)
        return database_pb2.Heats(heats=heats)
