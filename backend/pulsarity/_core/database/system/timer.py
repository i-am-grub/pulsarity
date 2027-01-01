"""ORM classes for persistent timer instances and settings in the system database."""

from __future__ import annotations

from enum import StrEnum, unique

from tortoise import fields

from pulsarity._core.database._base import PulsarityBase, TypedValueModel


@unique
class TimerFieldScope(StrEnum):
    """Configuration/settings scope for a persisted `TimerField` row."""

    CONFIG = "config"
    """Startup `TimerConfig` field."""
    TIMER = "timer"
    """Timer-level `TimerSettings` field."""
    NODE = "node"
    """Per-node `NodeSettings` field."""


class TimerInstance(PulsarityBase):
    """Persistent timer instance record stored in the system database."""

    class Meta(PulsarityBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "system"
        table = "timer_instance"

    uuid = fields.UUIDField(unique=True)
    """Stable UUID identifying this timer instance."""
    uid = fields.CharField(max_length=128)
    """Registered `TimerMeta.uid` for this timer interface."""
    index = fields.IntField()
    """Zero-based track order index (`0` is `PRIMARY`, `>= 1` is `SPLIT`)."""
    fields: fields.ReverseRelation[TimerField]
    """Persisted configuration, timer-level, and per-node field rows."""


class TimerField(TypedValueModel):
    """Typed persistent field value belonging to a `TimerInstance`."""

    class Meta(TypedValueModel.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "system"
        table = "timer_field"
        unique_together = (("timer", "scope", "node_index", "name"),)

    timer: fields.ForeignKeyRelation[TimerInstance] = fields.ForeignKeyField(
        "system.TimerInstance",
        related_name="fields",
        on_delete=fields.CASCADE,
    )
    """Owning `TimerInstance`."""
    scope = fields.CharEnumField(TimerFieldScope, max_length=16)
    """Field scope (`config`, `timer`, or `node`)."""
    node_index = fields.IntField(default=-1)
    """Zero-based node index for `node` scope, or `-1` for `config`/`timer`."""
    name = fields.CharField(max_length=80)
    """Field name within the schema for `scope`."""
