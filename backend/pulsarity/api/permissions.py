"""Public RBAC permission registration API for Pulsarity plugins."""

from pulsarity._core.database.permission import (
    PermissionNamespace,
    SystemPerms,
    register_permission,
)

__all__ = (
    "PermissionNamespace",
    "SystemPerms",
    "register_permission",
)
