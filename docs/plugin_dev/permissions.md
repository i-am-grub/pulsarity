# Custom Permissions

Plugins can declare custom role-based permissions using
{py:mod}`pulsarity.api.permissions` so administrators can assign them to roles
in the UI alongside built-in {py:class}`~pulsarity.api.permissions.SystemPerms`.

## Registering Plugin Permissions

Use {py:class}`~pulsarity.api.permissions.PermissionNamespace` (or
{py:func}`~pulsarity.api.permissions.register_permission`) at module import
time to register permissions scoped to your plugin's namespace:

-   **Namespaced keys:** `namespace` and `name` each use 1–64 lowercase
    letters, digits, `_`, or `-`, producing a qualified key
    `"<namespace>:<name>"` (maximum 64 characters). Core domain names
    (`events`, `pilots`, `timers`, `race`, `users`, `system`) are reserved.
-   **Localized metadata:** Provide {py:class}`~pulsarity.api.localization.LocalizationKey`
    entries for `label_key` (and optional `description_key`) matching your
    plugin's registered localization pack so the Role Editor renders
    human-readable labels.
-   **Implied permissions:** Pass `implies` to automatically grant lower-level
    permissions (for example, `manage` implying `view` or
    `SystemPerms.EVENTS_READ`).
-   **Guest safety:** `allow_unauthenticated` defaults to `False`. Only set
    `allow_unauthenticated=True` for read-only permissions that are safe to
    grant to the `UNAUTHENTICATED` guest role.
-   **Admin inheritance:** `SYSTEM_ADMIN` automatically receives all
    registered plugin permissions.

```python
from pulsarity.api.localization import LocalizationKey, LocalizationNamespace
from pulsarity.api.permissions import PermissionNamespace, SystemPerms

l10n = LocalizationNamespace("obs_overlay")
perms = PermissionNamespace("obs_overlay")

VIEW_OVERLAY = perms.register(
    "view",
    label_key=l10n.key("perm_view"),
    description_key=l10n.key("perm_view_description"),
    allow_unauthenticated=True,
)

MANAGE_OVERLAY = perms.register(
    "manage",
    label_key=l10n.key("perm_manage"),
    description_key=l10n.key("perm_manage_description"),
    implies=(VIEW_OVERLAY, SystemPerms.EVENTS_READ),
)
```

## Pairing With Database Attributes

Pass registered permission strings (or built-in `SystemPerms` values) directly
to {py:class}`~pulsarity.api.database.AttributeOptions`:

```python
from typing import Annotated

from pulsarity.api.database import (
    AttributeOptions,
    SystemFieldSchema,
    register_system_fields,
)
from pulsarity.api.fields import field_schema, str_field


@register_system_fields(namespace="obs_overlay")
@field_schema
class OverlaySettings(SystemFieldSchema):
    scene_name: Annotated[
        str,
        AttributeOptions(
            read_permission=VIEW_OVERLAY,
            write_permission=MANAGE_OVERLAY,
        ),
    ] = str_field(default="Main", display_name="Active Scene")
```

## See also

-   [Localization](localization.md) for registering plugin translation packs and
    `LocalizationKey`s.
-   [Database Attributes](database.md) for `AttributeOptions` RBAC overrides.
