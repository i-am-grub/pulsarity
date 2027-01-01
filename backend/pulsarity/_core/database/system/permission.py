"""ORM model for persisted application permissions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tortoise import fields
from tortoise.models import Model

from pulsarity._core import ctx
from pulsarity._core.database._base import PulsarityBase

if TYPE_CHECKING:
    from pulsarity._core.database.system.role import Role


class Permission(PulsarityBase):
    """Permission record stored in the system database."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        app = "system"
        table = "permission"

    value = fields.CharField(max_length=64, unique=True)
    """Unique permission identifier string."""
    persistent = fields.BooleanField(default=False)
    """Whether this entry represents a persistent built-in permission."""
    roles: fields.ManyToManyRelation[Role]
    """Roles to which this permission is granted."""

    @classmethod
    async def verify_persistent(cls) -> None:
        """Ensure all permissions in ``ctx.permission_registry`` exist in the DB."""
        existing: set[str] = set(await cls.all().values_list("value", flat=True))
        missing = [
            cls(value=spec.key, persistent=spec.builtin)
            for spec in ctx.permission_registry.specs.values()
            if spec.key not in existing
        ]

        if missing:
            await cls.bulk_create(missing)
