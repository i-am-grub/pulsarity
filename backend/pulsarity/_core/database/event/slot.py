"""ORM classes for slot data."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tortoise import fields

from pulsarity._core.database._base import EntityAttributeBase, PulsarityBase

if TYPE_CHECKING:
    from pulsarity._core.database.event.heat import Heat
    from pulsarity._core.database.event.lap import Lap
    from pulsarity._core.database.event.pilot import Pilot
    from pulsarity._core.database.event.signal import SignalHistory
    from pulsarity._core.database.event.timer_overlay import SlotTimerOverride


class SlotAttribute(EntityAttributeBase):
    """Typed, namespaced attribute values stored for each slot."""

    class Meta(EntityAttributeBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "event"
        table = "slot_attr"
        unique_together = (
            ("slot", "namespace", "name"),
            ("namespace", "name", "unique_key"),
        )

    slot: fields.ForeignKeyRelation[Slot] = fields.ForeignKeyField(
        "event.Slot",
        related_name="attributes",
    )


class Slot(PulsarityBase):
    """Database content for slots."""

    class Meta(EntityAttributeBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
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
    attributes: fields.ReverseRelation[SlotAttribute]
    """The custom attributes of the slot"""
    timer_overrides: fields.ReverseRelation[SlotTimerOverride]
    """Per-slot timer `NodeSettings` overrides."""
