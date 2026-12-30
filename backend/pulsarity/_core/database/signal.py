"""ORM classes for signal data."""

from __future__ import annotations

from typing import TYPE_CHECKING, Self

from tortoise import Model, fields

from pulsarity._core._protobuf import database_pb2
from pulsarity._core.database._base import ProtobufField
from pulsarity._core.database._base import PulsarityBase as _PulsarityBase

if TYPE_CHECKING:
    from pulsarity._core.database.slot import Slot


class SignalHistory(_PulsarityBase):
    """Time series context for slot."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        app = "event"
        table = "slot_history"
        unique_together = (("slot", "timer_index"),)

    slot: fields.ForeignKeyRelation[Slot] = fields.ForeignKeyField(
        "event.Slot",
        "history",
    )
    """The slot the history belongs to"""
    timer_identifier = fields.CharField(32)
    """Identifier of the signal's origin interface"""
    timer_index = fields.IntField()
    """The index of the timer the signal originated from"""
    history = ProtobufField(database_pb2.SignalHistory)
    """The series of history for the slot"""

    def __lt__(self, obj: Self) -> bool:
        """Less than operation definition.

        Allows for sorting instances by timer index.
        """
        return self.timer_index < obj.timer_index
