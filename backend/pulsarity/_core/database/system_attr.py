"""ORM class for persistent global system attributes."""

from __future__ import annotations

from tortoise import fields

from pulsarity._core.database._base import TypedValueModel as _TypedValueModel


class SystemAttribute(_TypedValueModel):
    """Typed, namespaced global attribute stored in the system database."""

    class Meta(_TypedValueModel.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "system"
        table = "system_attr"
        unique_together = (("namespace", "name"),)

    namespace = fields.CharField(max_length=64)
    """Owning plugin or subsystem namespace"""
    name = fields.CharField(max_length=80)
    """Field name within the namespace"""
