"""Tests for the system database models."""

import pytest
from pulsarity._core.database.permission import Permission, SystemDefaultPerms
from pulsarity._core.database.role import Role
from pulsarity._core.database.user import User
from tortoise.exceptions import IntegrityError

pytestmark = pytest.mark.usefixtures("database_init")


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


async def test_timer_and_raceformat_permissions_persisted_for_system_admin() -> None:
    """Timer and race-format permissions are persisted and granted to SYSTEM_ADMIN."""
    expected = {
        SystemDefaultPerms.READ_TIMERS,
        SystemDefaultPerms.WRITE_TIMERS,
        SystemDefaultPerms.READ_RACEFORMAT,
        SystemDefaultPerms.WRITE_RACEFORMAT,
    }
    persisted = set(await Permission.all().values_list("value", flat=True))
    assert expected.issubset(persisted)

    admin_role = await Role.get(name="SYSTEM_ADMIN")
    admin_perms = await admin_role.get_permissions()
    assert expected.issubset(admin_perms)
