"""ORM classes for event data."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tortoise import Model, fields

from pulsarity._core.database._base import ProtobufValue, ProtobufValueField
from pulsarity._core.database._base import PulsarityBase as _PulsarityBase
from pulsarity._core.database._base import PulsarityMessageBase as _PulsarityMessageBase

if TYPE_CHECKING:
    from pulsarity._core.database.slot import Slot


class LapAttribute[T: ProtobufValue](_PulsarityMessageBase):
    """Unique and stored individually stored values for each event."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        app = "event"
        table = "lap_attr"
        unique_together = (("lap", "name"),)

    name = fields.CharField(max_length=80)
    lap: fields.ForeignKeyRelation[Lap] = fields.ForeignKeyField(
        "event.Lap",
        related_name="attributes",
    )
    value = ProtobufValueField[T]()


class Lap(_PulsarityBase):
    """Database content for race laps."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        app = "event"
        table = "lap"
        unique_together = (("slot", "millis", "timer_index"),)

    slot: fields.ForeignKeyRelation[Slot] = fields.ForeignKeyField("event.Slot", "laps")
    """The slot the lap belongs to"""
    millis = fields.IntegerField()
    """The time delta from race start"""
    timer_index = fields.IntField()
    """The index of the timer the lap was recorded from"""
