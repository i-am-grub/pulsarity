"""ORM classes for Pilot data."""

from __future__ import annotations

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

    from pulsarity._core.database.event.timer_overlay import PilotTimerOverride


class PilotAttribute(EntityAttributeBase, PulsarityMessageBase):
    """Typed, namespaced attribute values stored for each pilot."""

    class Meta(EntityAttributeBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "event"
        table = "pilot_attr"
        unique_together = (
            ("pilot", "namespace", "name"),
            ("namespace", "name", "unique_key"),
        )
        indexes = (
            ("namespace", "name", "val_int"),
            ("namespace", "name", "val_str"),
        )

    pilot: fields.ForeignKeyRelation[Pilot] = fields.ForeignKeyField(
        "event.Pilot",
        related_name="attributes",
    )

    @override
    def to_message(self) -> database_pb2.Attribute:
        attr_name = f"{self.namespace}:{self.name}" if self.namespace else self.name
        return database_pb2.Attribute(name=attr_name)


class Pilot(PulsarityRaceBase):  # ty: ignore[missing-type-argument]
    """Database content for event participants."""

    class Meta(EntityAttributeBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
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
    attributes: fields.ReverseRelation[PilotAttribute]
    """PilotAttributes for this pilot. Access through awaitable attributes."""
    timer_overrides: fields.ReverseRelation[PilotTimerOverride]
    """Per-pilot timer `NodeSettings` overrides."""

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
