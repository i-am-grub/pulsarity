"""ORM classes for per-pilot and per-slot timer `NodeSettings` overlays."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from tortoise import fields

from pulsarity._core.database._base import TypedValueModel

if TYPE_CHECKING:
    from pulsarity._core.database.event.pilot import Pilot
    from pulsarity._core.database.event.slot import Slot

ANY_TIMER_UUID: Final[str] = ""
"""Sentinel `timer_uuid` value matching any physical timer of `timer_uid`."""

ANY_NODE_INDEX: Final[int] = -1
"""Sentinel `node_index` value matching any hardware node index."""


class PilotTimerOverride(TypedValueModel):
    """Per-pilot `NodeSettings` override stored in the event database."""

    class Meta(TypedValueModel.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "event"
        table = "pilot_timer_override"
        unique_together = (("pilot", "timer_uid", "timer_uuid", "node_index", "name"),)
        indexes = (("pilot", "timer_uid"),)

    pilot: fields.ForeignKeyRelation[Pilot] = fields.ForeignKeyField(
        "event.Pilot",
        related_name="timer_overrides",
        on_delete=fields.CASCADE,
    )
    """Owning `Pilot`."""
    if TYPE_CHECKING:
        pilot_id: int
    timer_uid = fields.CharField(max_length=128)
    """Registered `TimerMeta.uid` this override targets."""
    timer_uuid = fields.CharField(max_length=32, default=ANY_TIMER_UUID)
    """32-char lowercase hex `TimerInstance.uuid`, or `""` for any instance."""
    node_index = fields.IntField(default=ANY_NODE_INDEX)
    """Zero-based hardware node index, or `-1` for any node."""
    name = fields.CharField(max_length=80)
    """Field name within the timer's `NodeSettings` schema."""


class SlotTimerOverride(TypedValueModel):
    """Per-slot `NodeSettings` override stored in the event database."""

    class Meta(TypedValueModel.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "event"
        table = "slot_timer_override"
        unique_together = (("slot", "timer_uid", "timer_uuid", "name"),)
        indexes = (("slot", "timer_uid"),)

    slot: fields.ForeignKeyRelation[Slot] = fields.ForeignKeyField(
        "event.Slot",
        related_name="timer_overrides",
        on_delete=fields.CASCADE,
    )
    """Owning `Slot`."""
    if TYPE_CHECKING:
        slot_id: int
    timer_uid = fields.CharField(max_length=128)
    """Registered `TimerMeta.uid` this override targets."""
    timer_uuid = fields.CharField(max_length=32, default=ANY_TIMER_UUID)
    """32-char lowercase hex `TimerInstance.uuid`, or `""` for any instance."""
    name = fields.CharField(max_length=80)
    """Field name within the timer's `NodeSettings` schema."""
