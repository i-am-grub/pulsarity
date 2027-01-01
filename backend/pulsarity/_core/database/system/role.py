"""ORM classes and invariants for Role data."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, override

from tortoise import fields
from tortoise.models import Model

from pulsarity._core import ctx
from pulsarity._core.database._base import PulsarityBase
from pulsarity._core.database.system.permission import Permission
from pulsarity._core.permission import SystemPerms

if TYPE_CHECKING:
    from collections.abc import Iterable

    from tortoise.backends.base.client import BaseDBAsyncClient

    from pulsarity._core.database.system.user import User

SYSTEM_ADMIN_ROLE: Final[str] = "SYSTEM_ADMIN"
UNAUTHENTICATED_ROLE: Final[str] = "UNAUTHENTICATED"


class Role(PulsarityBase):
    """Role grouping permissions assignable to users."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        app = "system"
        table = "role"

    name = fields.CharField(max_length=64, unique=True)
    """Unique name of the role."""
    users: fields.ManyToManyRelation[User]
    """Users assigned to this role."""
    permissions: fields.ManyToManyRelation[Permission] = fields.ManyToManyField(
        "system.Permission",
        related_name="roles",
        through="role_permission",
    )
    """Permissions granted to this role."""
    persistent = fields.BooleanField(default=False)
    """Whether this role is a protected built-in system role."""

    async def get_permissions(self) -> set[str]:
        """Return the set of permission keys directly assigned to this role.

        Should be run while the database session is active.
        """
        return set(await self.permissions.all().values_list("value", flat=True))

    async def set_permissions(self, perm_keys: Iterable[str]) -> None:
        """Replace the permissions granted to this role with validation.

        Args:
            perm_keys: Permission identifier strings to assign to this role.

        Raises:
            ValueError: If attempting to modify ``SYSTEM_ADMIN``, if any key is
                not registered in ``ctx.permission_registry``, or if assigning a
                disallowed permission to ``UNAUTHENTICATED``.
        """
        if self.name == SYSTEM_ADMIN_ROLE:
            msg = f"{SYSTEM_ADMIN_ROLE} permissions cannot be modified"
            raise ValueError(msg)

        keys = set(perm_keys)
        specs = ctx.permission_registry.specs
        unknown = keys - specs.keys()

        if unknown:
            msg = f"Unknown permission(s): {sorted(unknown)}"
            raise ValueError(msg)

        if self.name == UNAUTHENTICATED_ROLE:
            disallowed = sorted(
                key for key in keys if not specs[key].allow_unauthenticated
            )

            if disallowed:
                msg = (
                    f"Permissions not allowed for {UNAUTHENTICATED_ROLE}: {disallowed}"
                )
                raise ValueError(msg)

        if keys:
            await Permission.verify_persistent()
            perms = await Permission.filter(value__in=keys)
        else:
            perms = []

        await self.permissions.clear()

        if perms:
            await self.permissions.add(*perms)

        await ctx.auth_cache.sync_all_permissions()

    async def rename(self, new_name: str) -> None:
        """Rename a non-persistent role.

        Args:
            new_name: Replacement unique role name.

        Raises:
            ValueError: If this role is persistent or ``new_name`` is blank.
        """
        if self.persistent:
            msg = f"Persistent role '{self.name}' cannot be renamed"
            raise ValueError(msg)

        cleaned = new_name.strip()

        if not cleaned:
            msg = "Role name must not be empty"
            raise ValueError(msg)

        self.name = cleaned
        await self.save()

    @override
    async def delete(self, using_db: BaseDBAsyncClient | None = None) -> None:
        """Delete a non-persistent role and synchronize active user scopes.

        Raises:
            ValueError: If this role is persistent.
        """
        if self.persistent:
            msg = f"Persistent role '{self.name}' cannot be deleted"
            raise ValueError(msg)

        await super().delete(using_db=using_db)
        await ctx.auth_cache.sync_all_permissions()

    @classmethod
    async def verify_persistent(cls) -> None:
        """Ensure built-in ``SYSTEM_ADMIN`` and ``UNAUTHENTICATED`` roles exist."""
        admin_role, _ = await cls.get_or_create(
            name=SYSTEM_ADMIN_ROLE,
            persistent=True,
        )
        all_permissions = await Permission.all()

        if all_permissions:
            await admin_role.permissions.add(*all_permissions)

        unauth_role, created = await cls.get_or_create(
            name=UNAUTHENTICATED_ROLE,
            persistent=True,
        )

        if created:
            perm_values = (
                SystemPerms.EVENTS_READ,
                SystemPerms.PILOTS_READ,
            )
            default_perms = await Permission.filter(value__in=perm_values)

            if default_perms:
                await unauth_role.permissions.add(*default_perms)
