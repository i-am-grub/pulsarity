"""ORM classes for Format data."""

from __future__ import annotations

from typing import override

from tortoise import fields
from tortoise.models import Model

from pulsarity._core._protobuf import database_pb2
from pulsarity._core.database._base import ProtobufValue, ProtobufValueField
from pulsarity._core.database._base import PulsarityBase as _PulsarityBase
from pulsarity._core.database._base import PulsarityMessageBase as _PulsarityMessageBase


class RulesetField[T: ProtobufValue](_PulsarityMessageBase):
    """Unique fields for a race ruleset."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        app = "event"
        table = "ruleset_field"
        unique_together = (("raceformat", "name"),)

    raceformat: fields.ForeignKeyRelation[RaceFormat] = fields.ForeignKeyField(
        "event.RaceFormat",
        related_name="ruleset_fields",
    )
    name = fields.CharField(max_length=80)
    value = ProtobufValueField[T]()

    @override
    def to_message(self) -> database_pb2.Attribute:
        return database_pb2.Attribute(name=self.name)


class RaceFormat(_PulsarityBase):
    """The properties that govern how a race is conducted."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        app = "event"
        table = "raceformat"

    name: fields.Field[str] = fields.CharField(max_length=80)
    """User-facing name"""
    stage_time_sec = fields.IntField(default=3)
    """The amount of time for staging in seconds"""
    random_stage_delay = fields.IntField(default=2)
    """Maximum amount of random stage delay in milliseconds"""
    unlimited_time = fields.BooleanField(default=False)
    """True if race clock counts up, False if race clock counts down"""
    race_time_sec = fields.IntField(default=60)
    """Race clock duration in seconds, unused if unlimited_time==True"""
    overtime_sec = fields.IntField(default=0)
    """Overtime duration in seconds, -1 for unlimited, unused if unlimited_time==True"""
    ruleset_id = fields.CharField(max_length=32)
    """The identifer for the format's ruleset"""
    ruleset_fields: fields.ReverseRelation[RulesetField[ProtobufValue]]
    """The fields assigned to the format's ruleset"""
