"""Tests for the system database models."""

from pulsarity._core.database.user import User


async def test_user_create() -> None:
    """Verify creating a user persists it in the system database."""
    username = "foo"

    assert await User.get_or_none(username=username) is None
    user = await User.create(username=username)
    assert await User.get_or_none(username=username) is not None
    assert user.username == username
