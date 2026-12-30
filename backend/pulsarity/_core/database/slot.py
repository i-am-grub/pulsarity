"""ORM classes for slot data."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tortoise import fields
from tortoise.models import Model

from pulsarity._core.database._base import ProtobufValue, ProtobufValueField
from pulsarity._core.database._base import PulsarityBase as _PulsarityBase

if TYPE_CHECKING:
    from pulsarity._core.database.heat import Heat
    from pulsarity._core.database.lap import Lap
    from pulsarity._core.database.pilot import Pilot
    from pulsarity._core.database.signal import SignalHistory


class SlotAttribute[T: ProtobufValue](_PulsarityBase):
    """Unique and stored individually stored values for each round."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        app = "event"
        table = "slot_attr"
        unique_together = (("slot", "name"),)

    name = fields.CharField(max_length=80)
    slot: fields.ForeignKeyRelation[Slot] = fields.ForeignKeyField(
        "event.Slot",
        related_name="attributes",
    )
    value = ProtobufValueField[T]()


class Slot(_PulsarityBase):
    """Database content for slots."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        app = "event"
        table = "slot"
        unique_together = (("heat", "index"), ("heat", "pilot"))

    heat: fields.ForeignKeyRelation[Heat] = fields.ForeignKeyField(
        "event.Heat",
        related_name="slots",
    )
    """The heat the slot belongs to"""
    index = fields.IntField(null=False)
    """The numerical indentifier of the slot in the heat"""
    pilot: fields.ForeignKeyRelation[Pilot] = fields.ForeignKeyField("event.Pilot")
    """The pilot assigned to the slot"""
    laps: fields.ReverseRelation[Lap]
    """The laps assigned to the slot"""
    history: fields.ReverseRelation[SignalHistory]
    """The slot's time series values for the race"""
    attributes: fields.ReverseRelation[SlotAttribute[ProtobufValue]]
    """The custom attributes of the slot"""
