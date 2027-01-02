"""RBAC permission registration and built-in ``SystemPerms``.

Declare plugin-scoped permissions with ``PermissionNamespace`` or
``register_permission``, and reference core permissions via ``SystemPerms``.

Invariants:
    - ``namespace`` and permission ``name`` each use 1-64 characters matching
      ``[a-z0-9_-]`` (producing ``"<namespace>:<name>"``, max 64 chars).
    - Core domain namespaces (``events``, ``pilots``, ``timers``, ``race``,
      ``users``, ``system``) are reserved.
    - ``allow_unauthenticated`` defaults to ``False``; only enable it for
      read-only permissions safe for guest access.
    - Use ``implies`` to grant lower-level permissions transitively.

Example:
    ```python
    from pulsarity.api.localization import LocalizationNamespace
    from pulsarity.api.permissions import PermissionNamespace, SystemPerms

    l10n = LocalizationNamespace("my_plugin")
    perms = PermissionNamespace("my_plugin")

    VIEW_PLUGIN = perms.register("view", label_key=l10n.key("perm_view"))
    MANAGE_PLUGIN = perms.register(
        "manage",
        label_key=l10n.key("perm_manage"),
        implies=(VIEW_PLUGIN, SystemPerms.EVENTS_READ),
    )
    ```

Documentation:
    Run ``pulsarity docs permissions`` for the full guide.
"""

from pulsarity._core.permission import (
    PermissionNamespace,
    SystemPerms,
    register_permission,
)

__all__ = (
    "PermissionNamespace",
    "SystemPerms",
    "register_permission",
)
