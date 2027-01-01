"""Tests for PermissionRegistry, system database models, and RBAC guardrails."""

import pytest
from pulsarity._core import ctx
from pulsarity._core.database import (
    Permission,
    Role,
    User,
    sync_permissions,
)
from pulsarity._core.database.system.role import SYSTEM_ADMIN_ROLE, UNAUTHENTICATED_ROLE
from pulsarity._core.localization import LocalizationKey
from pulsarity._core.permission import (
    PermissionRegistry,
    PermissionSpec,
    SystemPerms,
)
from pulsarity.api import permissions as api_permissions
from tortoise.exceptions import IntegrityError

pytestmark = pytest.mark.usefixtures("database_init")


def test_permission_spec_validation() -> None:
    """PermissionSpec validates key, domain, label_key, and description_key."""
    with pytest.raises(ValueError, match="non-empty string"):
        PermissionSpec(key="  ", domain="demo", label_key=LocalizationKey("k"))

    with pytest.raises(ValueError, match="at most 64 characters"):
        PermissionSpec(key="x" * 65, domain="demo", label_key=LocalizationKey("k"))

    with pytest.raises(ValueError, match="non-empty string"):
        PermissionSpec(key="demo:read", domain="", label_key=LocalizationKey("k"))

    with pytest.raises(TypeError, match="label_key"):
        PermissionSpec(key="demo:read", domain="demo", label_key="bad")  # ty: ignore[invalid-argument-type]

    with pytest.raises(TypeError, match="description_key"):
        PermissionSpec(
            key="demo:read",
            domain="demo",
            label_key=LocalizationKey("k"),
            description_key="bad",  # ty: ignore[invalid-argument-type]
        )


def test_permission_registry_registration_cycles_and_scope_resolution() -> None:
    """PermissionRegistry validates entries, blocks cycles, and resolves scopes."""
    registry = PermissionRegistry()

    with pytest.raises(TypeError, match="PermissionSpec"):
        registry.register("not-a-spec")  # ty: ignore[invalid-argument-type]

    with pytest.raises(ValueError, match="already registered"):
        registry.register(
            PermissionSpec(
                key=SystemPerms.EVENTS_READ,
                domain="events",
                label_key=LocalizationKey("perm_events_read"),
            )
        )

    with pytest.raises(ValueError, match="implication cycle"):
        registry.register(
            PermissionSpec(
                key="plugin:self",
                domain="plugin",
                label_key=LocalizationKey("perm_events_read"),
                implies=("plugin:self",),
            )
        )

    registry.register(
        PermissionSpec(
            key="plugin:a",
            domain="plugin",
            label_key=LocalizationKey("perm_events_read"),
            implies=("plugin:b", SystemPerms.EVENTS_WRITE),
        )
    )
    registry.register(
        PermissionSpec(
            key="plugin:b",
            domain="plugin",
            label_key=LocalizationKey("perm_events_read"),
            implies=("plugin:c", "plugin:c"),
        )
    )

    with pytest.raises(ValueError, match="implication cycle"):
        registry.register(
            PermissionSpec(
                key="plugin:c",
                domain="plugin",
                label_key=LocalizationKey("perm_events_read"),
                implies=("plugin:a",),
            )
        )

    assert registry.get("plugin:a") is not None
    assert registry.get("missing") is None
    assert "plugin" in registry.list_by_domain()

    resolved = registry.resolve_scopes(("plugin:a", "legacy:unknown"))
    assert resolved == frozenset(
        {
            "plugin:a",
            "plugin:b",
            "plugin:c",
            SystemPerms.EVENTS_WRITE,
            SystemPerms.EVENTS_READ,
            "legacy:unknown",
        }
    )

    registry.clear()
    assert registry.get("plugin:a") is None
    assert registry.get(SystemPerms.TIMERS_WRITE) is not None


async def test_user_create_persists_in_database() -> None:
    """Creating a user persists it in the system database."""
    username = "foo"
    assert await User.get_or_none(username=username) is None

    created = await User.create(username=username)
    persisted = await User.get_or_none(username=username)

    assert persisted is not None
    assert persisted.id == created.id
    assert persisted.username == username


async def test_user_rejects_duplicate_username() -> None:
    """Creating two users with the same username raises IntegrityError."""
    await User.create(username="duplicate_user")

    with pytest.raises(
        IntegrityError, match=r"UNIQUE constraint failed: user\.username"
    ):
        await User.create(username="duplicate_user")


@pytest.mark.parametrize(
    ("first_name", "last_name", "expected"),
    [
        pytest.param("Jane", "Doe", "Jane Doe", id="first-and-last"),
        pytest.param("Jane", None, "Jane", id="first-only"),
        pytest.param(None, "Doe", "jdoe", id="last-only-falls-back-to-username"),
        pytest.param(None, None, "jdoe", id="no-names-falls-back-to-username"),
    ],
)
async def test_user_display_name(
    first_name: str | None, last_name: str | None, expected: str
) -> None:
    """display_name formats available name fields or falls back to username."""
    user = await User.create(
        username="jdoe", first_name=first_name, last_name=last_name
    )

    assert user.display_name == expected


async def test_builtin_permissions_and_roles_persisted() -> None:
    """All SystemPerms are persisted and default roles hold expected permissions."""
    await Permission.verify_persistent()
    await Role.verify_persistent()

    persisted = set(await Permission.all().values_list("value", flat=True))
    assert set(SystemPerms).issubset(persisted)

    admin_role = await Role.get(name=SYSTEM_ADMIN_ROLE)
    admin_perms = await admin_role.get_permissions()
    assert set(SystemPerms).issubset(admin_perms)

    unauth_role = await Role.get(name=UNAUTHENTICATED_ROLE)
    unauth_perms = await unauth_role.get_permissions()
    assert unauth_perms == {SystemPerms.EVENTS_READ, SystemPerms.PILOTS_READ}


async def test_role_guardrails_protect_builtin_roles_and_validate_keys() -> None:
    """Role enforces SYSTEM_ADMIN immutability, guest allowlist, and persistence."""
    admin_role = await Role.get(name=SYSTEM_ADMIN_ROLE)
    unauth_role = await Role.get(name=UNAUTHENTICATED_ROLE)
    custom_role = await Role.create(name="Race Director")

    with pytest.raises(ValueError, match="cannot be modified"):
        await admin_role.set_permissions((SystemPerms.EVENTS_READ,))

    with pytest.raises(ValueError, match="Persistent role"):
        await admin_role.rename("New Admin")

    with pytest.raises(ValueError, match="Persistent role"):
        await admin_role.delete()

    with pytest.raises(ValueError, match="not allowed for UNAUTHENTICATED"):
        await unauth_role.set_permissions((SystemPerms.SYSTEM_CONTROL,))

    await unauth_role.set_permissions((SystemPerms.EVENTS_READ,))
    assert await unauth_role.get_permissions() == {SystemPerms.EVENTS_READ}

    with pytest.raises(ValueError, match="Unknown permission"):
        await custom_role.set_permissions(("does:not_exist",))

    await custom_role.set_permissions((SystemPerms.RACE_CONTROL,))
    assert await custom_role.get_permissions() == {SystemPerms.RACE_CONTROL}

    with pytest.raises(ValueError, match="must not be empty"):
        await custom_role.rename("   ")

    await custom_role.rename("Track Marshal")
    assert custom_role.name == "Track Marshal"

    await custom_role.delete()
    assert await Role.get_or_none(id=custom_role.id) is None


async def test_user_set_roles_guardrails() -> None:
    """User.set_roles rejects UNAUTHENTICATED assignment and last-admin removal."""
    admin_role = await Role.get(name=SYSTEM_ADMIN_ROLE)
    unauth_role = await Role.get(name=UNAUTHENTICATED_ROLE)
    operator_role = await Role.create(name="Operator")
    await operator_role.set_permissions((SystemPerms.TIMERS_WRITE,))

    default_admin = await User.get(persistent=True)

    with pytest.raises(ValueError, match="UNAUTHENTICATED"):
        await default_admin.set_roles((unauth_role,))

    with pytest.raises(ValueError, match="last admin"):
        await default_admin.set_roles((operator_role,))

    second_admin = await User.create(username="backup_admin")
    await second_admin.set_roles((admin_role,))

    # Now removing SYSTEM_ADMIN from default_admin succeeds because second_admin exists
    await default_admin.set_roles((operator_role,))
    cached = await ctx.auth_cache.get_user(default_admin.auth_id)
    assert cached is not None
    assert cached[1] == frozenset({SystemPerms.TIMERS_WRITE, SystemPerms.TIMERS_READ})


def test_api_permissions_validation_and_namespace() -> None:
    """pulsarity.api.permissions validates namespaces, keys, implies, and flags."""
    assert api_permissions.SystemPerms is SystemPerms

    ns = api_permissions.PermissionNamespace("obs_overlay")
    view_key = ns.register(
        "view",
        label_key=LocalizationKey("perm_view", "obs_overlay"),
        allow_unauthenticated=True,
    )
    manage_key = ns.register(
        "manage",
        label_key=LocalizationKey("perm_manage", "obs_overlay"),
        description_key=LocalizationKey("perm_manage_desc", "obs_overlay"),
        implies=(view_key, api_permissions.SystemPerms.EVENTS_READ),
    )
    direct_key = api_permissions.register_permission(
        "reset",
        namespace="obs_overlay",
        label_key=LocalizationKey("perm_reset", "obs_overlay"),
    )

    assert view_key == "obs_overlay:view"
    assert manage_key == "obs_overlay:manage"
    assert direct_key == "obs_overlay:reset"

    spec = ctx.permission_registry.get(manage_key)
    assert spec is not None
    assert spec.builtin is False
    assert spec.domain == "obs_overlay"
    assert spec.allow_unauthenticated is False
    assert spec.implies == ("obs_overlay:view", SystemPerms.EVENTS_READ)

    with pytest.raises(TypeError, match="must be a string"):
        api_permissions.PermissionNamespace(123)  # ty: ignore[invalid-argument-type]

    with pytest.raises(ValueError, match="1-64 characters"):
        api_permissions.PermissionNamespace("Bad.NS")

    with pytest.raises(ValueError, match="reserved"):
        api_permissions.PermissionNamespace("events")

    with pytest.raises(ValueError, match="exceeds 64 characters"):
        api_permissions.register_permission(
            "a" * 40,
            namespace="b" * 30,
            label_key=LocalizationKey("k", "obs_overlay"),
        )

    with pytest.raises(TypeError, match="not a single string"):
        ns.register(
            "bad_implies_str",
            label_key=LocalizationKey("k", "obs_overlay"),
            implies="obs_overlay:view",
        )

    with pytest.raises(TypeError, match="permission key string"):
        ns.register(
            "bad_implies_item",
            label_key=LocalizationKey("k", "obs_overlay"),
            implies=[123],  # ty: ignore[invalid-argument-type]
        )

    with pytest.raises(ValueError, match="non-empty strings"):
        ns.register(
            "bad_implies_empty",
            label_key=LocalizationKey("k", "obs_overlay"),
            implies=("   ",),
        )

    with pytest.raises(TypeError, match="allow_unauthenticated"):
        ns.register(
            "bad_flag",
            label_key=LocalizationKey("k", "obs_overlay"),
            allow_unauthenticated="yes",  # ty: ignore[invalid-argument-type]
        )


def test_api_permissions_works_without_auth_cache_initialized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """register_permission succeeds at import time before ctx.auth_cache exists."""
    monkeypatch.delattr(ctx, "auth_cache", raising=False)
    key = api_permissions.register_permission(
        "early",
        namespace="early_plugin",
        label_key=LocalizationKey("perm_early", "early_plugin"),
    )
    assert key == "early_plugin:early"


async def test_plugin_permission_persists_and_syncs_roles() -> None:
    """Late-registered plugin permissions persist via sync_permissions and Role."""
    ns = api_permissions.PermissionNamespace("replay")
    view_perm = ns.register(
        "view",
        label_key=LocalizationKey("perm_view", "replay"),
        allow_unauthenticated=True,
    )
    clip_perm = ns.register(
        "clip",
        label_key=LocalizationKey("perm_clip", "replay"),
        implies=(view_perm,),
    )

    # Assigning a newly registered permission directly to a role auto-persists it
    operator = await Role.create(name="Replay Operator")
    await operator.set_permissions((clip_perm,))
    assert await operator.get_permissions() == {clip_perm}

    # Unauthenticated role accepts allow_unauthenticated=True, rejects False
    unauth = await Role.get(name=UNAUTHENTICATED_ROLE)
    await unauth.set_permissions((view_perm,))
    with pytest.raises(ValueError, match="not allowed for UNAUTHENTICATED"):
        await unauth.set_permissions((clip_perm,))

    # sync_permissions attaches newly registered permissions to SYSTEM_ADMIN
    await sync_permissions()
    admin_role = await Role.get(name=SYSTEM_ADMIN_ROLE)
    admin_perms = await admin_role.get_permissions()
    assert {view_perm, clip_perm}.issubset(admin_perms)
    db_clip = await Permission.get(value=clip_perm)
    assert db_clip.persistent is False
