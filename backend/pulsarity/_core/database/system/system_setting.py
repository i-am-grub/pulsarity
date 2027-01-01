"""ORM class for persistent global system settings."""

from __future__ import annotations

from tortoise import fields

from pulsarity._core.database._base import TypedValueModel as _TypedValueModel


class SystemSetting(_TypedValueModel):
    """Typed, namespaced global setting stored in the system database."""

    class Meta(_TypedValueModel.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "system"
        table = "system_setting"
        unique_together = (("namespace", "name"),)

    namespace = fields.CharField(max_length=64)
    """Owning plugin or subsystem namespace"""
    name = fields.CharField(max_length=80)
    """Setting field name within the namespace"""
