"""ORM classes for Pilot data."""

from __future__ import annotations

from typing import TYPE_CHECKING, Self, override

from tortoise import fields
from tortoise.models import Model

from pulsarity._core._protobuf import database_pb2
from pulsarity._core.database._base import ProtobufValue, ProtobufValueField
from pulsarity._core.database._base import PulsarityMessageBase as _PulsarityMessageBase
from pulsarity._core.database._base import PulsarityRaceBase as _PulsarityRaceBase

if TYPE_CHECKING:
    from collections.abc import Iterable


class PilotAttribute[T: ProtobufValue](_PulsarityMessageBase):
    """Unique and stored individually stored values for each pilot."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        app = "event"
        table = "pilot_attr"
        unique_together = (("pilot", "name"),)

    name = fields.CharField(max_length=80)
    pilot: fields.ForeignKeyRelation[Pilot] = fields.ForeignKeyField(
        "event.Pilot",
        related_name="attributes",
    )
    value = ProtobufValueField[T]()

    @override
    def to_message(self) -> database_pb2.Attribute:
        return database_pb2.Attribute(name=self.name)


class Pilot(_PulsarityRaceBase):  # ty: ignore[missing-type-argument]
    """Database content for event participants."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        app = "event"
        table = "pilot"

    callsign = fields.CharField(max_length=80)
    """Pilot callsign"""
    phonetic = fields.CharField(max_length=80, null=True)
    """Phonetically-spelled callsign, used for text-to-speech"""
    name = fields.CharField(max_length=120, null=True)
    """Pilot name"""
    used_frequencies = fields.CharField(max_length=80, null=True)
    """Serialized list of frequencies this pilot has been assigned when
    starting a race ordered by recency"""
    attributes: fields.ReverseRelation[PilotAttribute[ProtobufValue]]
    """PilotAttributes for this pilot. Access through awaitable attributes."""

    @override
    def __repr__(self):
        return f"<Pilot {self.id}>"

    @property
    def display_callsign(self) -> str:
        """Generates the displayed callsign for the user.

        Returns:
            The user's displayed callsign
        """
        if self.callsign:
            return self.callsign

        if self.name is not None:
            return self.name

        return f"Pilot {self.id}"

    @property
    def display_name(self) -> str:
        """Generates the displayed name for the user.

        Returns:
            The user's display name
        """
        if self.name is not None:
            return self.name

        if self.callsign:
            return self.callsign

        return f"Pilot {self.id}"

    @property
    def spoken_callsign(self) -> str:
        """Generates the spoken callsign for the user.

        Returns:
            The user's spoken callsign
        """
        if self.phonetic is not None:
            return self.phonetic

        if self.callsign:
            return self.callsign

        if self.name is not None:
            return self.name

        return f"Pilot {self.id}"

    @override
    def to_message(self) -> database_pb2.Pilot:
        attrs = (attribute.to_message() for attribute in self.attributes)
        return database_pb2.Pilot(
            id=self.id,
            display_callsign=self.display_callsign,
            display_name=self.display_callsign,
            attributes=attrs,
        )

    @override
    @classmethod
    def iterable_to_message(cls, iterable: Iterable[Self]):
        pilots = (pilot.to_message() for pilot in iterable)
        return database_pb2.Pilots(pilots=pilots)
