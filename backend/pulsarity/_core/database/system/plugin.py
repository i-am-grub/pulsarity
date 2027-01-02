"""ORM class for persisted external plugin enablement state."""

from __future__ import annotations

from tortoise import fields

from pulsarity._core.database._base import PulsarityBase


class PluginState(PulsarityBase):
    """Persistent enable/disable state for an external plugin namespace."""

    class Meta(PulsarityBase.Meta):
        """Tortoise ORM metadata."""

        abstract = False
        app = "system"
        table = "plugin_state"

    namespace = fields.CharField(max_length=64, unique=True)
    """Unique external plugin namespace."""
    enabled = fields.BooleanField(default=True)
    """Whether this plugin is enabled on server startup."""
