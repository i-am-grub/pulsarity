"""ORM classes for event data."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tortoise import fields

from pulsarity._core.database._base import EntityAttributeBase, PulsarityBase

if TYPE_CHECKING:
    from pulsarity._core.database.event.slot import Slot


class LapAttribute(EntityAttributeBase):
    """Typed, namespaced attribute values stored for each lap."""

    class Meta(EntityAttributeBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "event"
        table = "lap_attr"
        unique_together = (
            ("lap", "namespace", "name"),
            ("namespace", "name", "unique_key"),
        )

    lap: fields.ForeignKeyRelation[Lap] = fields.ForeignKeyField(
        "event.Lap",
        related_name="attributes",
    )


class Lap(PulsarityBase):
    """Database content for race laps."""

    class Meta(EntityAttributeBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "event"
        table = "lap"
        unique_together = (("slot", "millis", "timer_index"),)

    slot: fields.ForeignKeyRelation[Slot] = fields.ForeignKeyField("event.Slot", "laps")
    """The slot the lap belongs to"""
    millis = fields.IntegerField()
    """The time delta from race start"""
    timer_index = fields.IntField()
    """The index of the timer the lap was recorded from"""
    attributes: fields.ReverseRelation[LapAttribute]
    """The custom attributes of the lap"""
