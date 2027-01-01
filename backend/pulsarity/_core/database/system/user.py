"""ORM classes for User data."""

import asyncio
import contextlib
import datetime as dt
import logging
import secrets
import weakref
from functools import cached_property
from typing import TYPE_CHECKING, Final, Self
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import (
    HashingError,
    InvalidHashError,
    VerificationError,
    VerifyMismatchError,
)
from tortoise import fields
from tortoise.models import Model

from pulsarity._core import ctx
from pulsarity._core.database._base import PulsarityBase
from pulsarity._core.database.system.role import (
    SYSTEM_ADMIN_ROLE,
    UNAUTHENTICATED_ROLE,
    Role,
)
from pulsarity._core.utils import config
from pulsarity._core.utils.asyncio import hash_concurrency_limit, run_in_compute_pool

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable

logger = logging.getLogger(__name__)

_PH: Final[PasswordHasher] = PasswordHasher()
_DUMMY_PASSWORD_HASH: Final[str] = _PH.hash(secrets.token_urlsafe(32))

_hash_semaphores: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, asyncio.Semaphore
] = weakref.WeakKeyDictionary()


def _get_hash_semaphore() -> asyncio.Semaphore:
    """Return the Argon2 concurrency semaphore bound to the active event loop."""
    loop = asyncio.get_running_loop()
    sem = _hash_semaphores.get(loop)

    if sem is None:
        limit = hash_concurrency_limit(
            max_workers=config.config_manager.general.max_compute_workers
        )
        sem = asyncio.Semaphore(limit)
        _hash_semaphores[loop] = sem

    return sem


async def _generate_hash(password: str) -> str:
    """Generates a hash of the provided password without blocking.

    Args:
        password: The password to hash.

    Returns:
        The hashed password
    """
    try:
        async with _get_hash_semaphore():
            result = await run_in_compute_pool(_PH.hash, password)
    except HashingError:
        logger.exception("Failed to hash password")
        raise

    return result


async def _verify_password(pw_hash: str, password: str, uuid: UUID) -> bool:
    """Checks a hash of the provided password against the hash in the database."""
    try:
        async with _get_hash_semaphore():
            result = await run_in_compute_pool(_PH.verify, pw_hash, password)
    except VerifyMismatchError:
        logger.warning(
            "Stored hash for %s does not match the provided password",
            uuid.hex,
        )
        return False
    except VerificationError:
        logger.exception("Verification failed for %s", uuid.hex)
        return False
    except InvalidHashError:
        logger.exception("Invalid hash error for %s", uuid.hex)
        return False

    return result


async def _verify_dummy_password(password: str) -> bool:
    """Run an Argon2 verification against a random dummy hash and return False.

    Args:
        password: The candidate password supplied by the client.

    Returns:
        Always ``False``.
    """
    with contextlib.suppress(VerifyMismatchError, VerificationError, InvalidHashError):
        async with _get_hash_semaphore():
            await run_in_compute_pool(_PH.verify, _DUMMY_PASSWORD_HASH, password)

    return False


async def _check_password_rehash(pw_hash: str) -> bool:
    """Checks if the user's password needs to be rehashed due to a configuration change.

    Args:
        pw_hash: The password hash to check

    Returns:
        The status of the check
    """
    async with _get_hash_semaphore():
        return await run_in_compute_pool(_PH.check_needs_rehash, pw_hash)


class User(PulsarityBase):
    """User for the application."""

    class Meta(Model.Meta):
        """Tortoise ORM metadata."""

        app = "system"
        table = "user"

    auth_id = fields.UUIDField(default=uuid4, db_index=True)
    """The UUID associated with the user"""
    username = fields.CharField(max_length=32, unique=True)
    """Username of user"""
    first_name = fields.CharField(max_length=32, null=True)
    """First name of user"""
    last_name = fields.CharField(max_length=32, null=True)
    """Last name of user"""
    _password_hash = fields.CharField(max_length=255, null=True)
    """Hash of the user's password"""
    roles: fields.ManyToManyRelation[Role] = fields.ManyToManyField(
        "system.Role",
        related_name="users",
        through="user_role",
    )
    """The role of the user"""
    last_login = fields.DatetimeField(null=True)
    """Time of last authenication"""
    reset_required = fields.BooleanField(default=True)
    """A flag signaling the user's password should be reset"""
    persistent = fields.BooleanField(default=False)
    """Entry is persistent in database"""

    @property
    def display_name(self) -> str:
        """The display name for the user when authenticated.

        :return: The name to display
        """
        if self.first_name is not None and self.last_name is not None:
            return f"{self.first_name} {self.last_name}"

        if self.first_name is not None:
            return f"{self.first_name}"

        return self.username

    @cached_property
    def permissions(self) -> set[str]:
        """Gets the permissions for the user.

        Can only be used when roles and permissions are prefetched for the user.

        Returns:
            The set of permissions
        """

        def perm_generator() -> Generator[str]:
            for role in self.roles:
                yield from (perm.value for perm in role.permissions)

        return set(perm_generator())

    async def verify_password(self, password: str) -> bool:
        """Checks a hash of the provided password against the stored hash for a user."""
        if self._password_hash is None:
            return await _verify_dummy_password(password)

        return await _verify_password(self._password_hash, password, self.auth_id)

    @classmethod
    async def verify_dummy_password(cls, password: str) -> bool:
        """Run a constant-work Argon2 verification when no user record matches.

        Args:
            password: The candidate password supplied by the client.

        Returns:
            Always ``False``.
        """
        return await _verify_dummy_password(password)

    @classmethod
    async def verify_password_uuid(cls, uuid: UUID, password: str) -> bool:
        """Checks a hash of the provided password against the hash in the database.

        Uses the user's uuid as a lookup for the stored hash.
        """
        user = await cls.get_or_none(auth_id=uuid).only("_password_hash")

        if user is None or user._password_hash is None:
            return await _verify_dummy_password(password)

        return await _verify_password(user._password_hash, password, uuid)

    async def check_password_rehash(self) -> bool:
        """Checks if password needs to be rehashed due to a configuration change.

        Returns:
            The status of the check
        """
        if self._password_hash is None:
            return True

        return await _check_password_rehash(self._password_hash)

    @classmethod
    async def update_user_password(cls, uuid: UUID, password: str) -> None:
        """Updates a user's password hash in the database.

        Args:
            uuid: The user's uuid
            password: The password to hash and store
        """
        hashed_password = await _generate_hash(password)
        await cls.filter(auth_id=uuid).update(_password_hash=hashed_password)

    @classmethod
    async def update_user_password_and_status(cls, uuid: UUID, password: str) -> None:
        """Updates a user's password hash in the database.

        Args:
            uuid: The user's uuid
            password: The password to hash and store
        """
        hashed_password = await _generate_hash(password)
        await cls.filter(auth_id=uuid).update(
            _password_hash=hashed_password,
            reset_required=False,
        )

    @classmethod
    async def get_by_uuid(cls, uuid: UUID) -> Self | None:
        """Attempt to retrieve a user by uuid.

        Args:
            uuid: The uuid to search for

        Returns:
            A user or `None`
        """
        return await cls.get_or_none(auth_id=uuid)

    @classmethod
    async def get_by_username(cls, username: str) -> Self | None:
        """Attempt to retrieve a user by username.

        Args:
            username: The username to search for

        Returns:
            A user or `None`
        """
        return await cls.get_or_none(username=username)

    @classmethod
    async def get_by_username_prefetch(cls, username: str) -> Self | None:
        """Attempt to retrieve a user by username.

        Args:
            username: The username to search for

        Returns:
            A user or `None`
        """
        return await cls.get_or_none(username=username).prefetch_related(
            "roles__permissions",
        )

    async def set_roles(self, roles: Iterable[Role]) -> None:
        """Replace the roles assigned to this user with RBAC guardrails.

        Args:
            roles: Roles to assign to the user.

        Raises:
            ValueError: If ``UNAUTHENTICATED`` is included, or if removing
                ``SYSTEM_ADMIN`` would leave no remaining admin users.
        """
        role_list = list(roles)

        if any(role.name == UNAUTHENTICATED_ROLE for role in role_list):
            msg = f"Cannot assign '{UNAUTHENTICATED_ROLE}' role to a user"
            raise ValueError(msg)

        currently_admin = await self.roles.filter(name=SYSTEM_ADMIN_ROLE).exists()
        will_keep_admin = any(role.name == SYSTEM_ADMIN_ROLE for role in role_list)

        if currently_admin and not will_keep_admin:
            other_admin_exists = (
                await User.filter(roles__name=SYSTEM_ADMIN_ROLE)
                .exclude(id=self.id)
                .exists()
            )

            if not other_admin_exists:
                msg = f"Cannot remove '{SYSTEM_ADMIN_ROLE}' from the last admin user"
                raise ValueError(msg)

        await self.roles.clear()

        if role_list:
            await self.roles.add(*role_list)

        await ctx.auth_cache.sync_user_permissions(self.auth_id)

    @classmethod
    async def verify_persistent(cls) -> None:
        """Verify the default admin user exists with the ``SYSTEM_ADMIN`` role."""
        default_username = config.config_manager.secrets.default_username
        default_password = config.config_manager.secrets.default_password

        user, created = await cls.get_or_create(
            username=default_username,
            persistent=True,
        )

        role = await Role.get_or_none(name=SYSTEM_ADMIN_ROLE)
        if role is not None:
            await user.roles.add(role)
        else:
            msg = "Role for system admin does not exist"
            raise RuntimeError(msg)

        if created:
            await cls.update_user_password(user.auth_id, default_password)

    async def check_for_rehash(self, password: str) -> None:
        """Checks to see if a user's hash needs to be updated.

        Update it automatically automatically if it does.

        Args:
            password: The password to rehash if necessary
        """
        if self._password_hash is None:
            return

        if await _check_password_rehash(self._password_hash):
            await self.update_user_password(self.auth_id, password)

    async def update_user_login_time(self) -> None:
        """Update a user's `last_login` time."""
        await self.filter(id=self.id).update(last_login=dt.datetime.now(tz=dt.UTC))

    @classmethod
    async def update_password_required(cls, uuid: UUID, status: bool) -> None:
        """Change the status of the `reset_required` attribute for a user.

        Args:
            uuid: The uuid of the user
            status: The status to set the user's `reset_required` attribute to
        """
        await cls.filter(auth_id=uuid).update(reset_required=status)
