"""Tests for the system database models."""

import pytest
from pulsarity._core.database.user import User
from tortoise.exceptions import IntegrityError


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
