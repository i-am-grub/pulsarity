"""ORM model, built-in enum, and metadata registry for application permissions."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum, unique
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, final

from tortoise import fields
from tortoise.models import Model

from pulsarity._core import ctx
from pulsarity._core.database._base import PulsarityBase
from pulsarity._core.fields import validate_bool_value
from pulsarity._core.localization import LocalizationKey

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from pulsarity._core.database.role import Role

MAX_PERMISSION_KEY_LENGTH: Final[int] = 64
CORE_PERMISSION_DOMAINS: Final[frozenset[str]] = frozenset(
    {"events", "pilots", "timers", "race", "users", "system"}
)
_PERM_PART_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9_-]{1,64}$")


@unique
class SystemPerms(StrEnum):
    """Built-in domain-scoped permissions for Pulsarity."""

    EVENTS_READ = "events:read"
    """Read race events, classes, rounds, heats, laps, and race formats."""
    EVENTS_WRITE = "events:write"
    """Create and modify race events, schedules, and race formats."""
    PILOTS_READ = "pilots:read"
    """Read pilot roster entries and attributes."""
    PILOTS_WRITE = "pilots:write"
    """Add, edit, and remove pilot roster entries."""
    TIMERS_READ = "timers:read"
    """Read timer configurations, statuses, and node settings."""
    TIMERS_WRITE = "timers:write"
    """Create, modify, reorder, and control timers."""
    RACE_CONTROL = "race:control"
    """Control live race execution."""
    USERS_READ = "users:read"
    """Read user accounts, assigned roles, and role permissions."""
    USERS_WRITE = "users:write"
    """Create and modify users, role assignments, and role permissions."""
    SYSTEM_CONTROL = "system:control"
    """Configure application settings and control server shutdown/restart."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PermissionSpec:
    """Metadata describing a registered permission for enforcement and Role UI."""

    key: str
    """Unique wire and database identifier (e.g. ``'timers:write'``)."""
    domain: str
    """Grouping key for the Role Editor UI (e.g. ``'timers'`` or plugin UID)."""
    label_key: LocalizationKey
    """Localization key for the human-readable permission name."""
    description_key: LocalizationKey | None = None
    """Optional localization key for permission help text."""
    implies: tuple[str, ...] = ()
    """Permission keys automatically granted when this permission is held."""
    allow_unauthenticated: bool = False
    """Whether this permission may be assigned to the ``UNAUTHENTICATED`` role."""
    builtin: bool = False
    """``True`` for core permissions; ``False`` for plugin-registered ones."""

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not self.key.strip():
            msg = "PermissionSpec.key must be a non-empty string"
            raise ValueError(msg)

        if len(self.key) > MAX_PERMISSION_KEY_LENGTH:
            msg = (
                f"PermissionSpec.key must be at most {MAX_PERMISSION_KEY_LENGTH} "
                "characters"
            )
            raise ValueError(msg)

        if not isinstance(self.domain, str) or not self.domain.strip():
            msg = "PermissionSpec.domain must be a non-empty string"
            raise ValueError(msg)

        if not isinstance(self.label_key, LocalizationKey):
            msg = "PermissionSpec.label_key must be a LocalizationKey instance"
            raise TypeError(msg)

        if self.description_key is not None and not isinstance(
            self.description_key, LocalizationKey
        ):
            msg = "PermissionSpec.description_key must be a LocalizationKey instance"
            raise TypeError(msg)

        validate_bool_value(self.allow_unauthenticated, name="allow_unauthenticated")
        validate_bool_value(self.builtin, name="builtin")


def _has_implication_cycle(
    specs: Mapping[str, PermissionSpec],
    new_key: str,
    implies: tuple[str, ...],
) -> bool:
    """Return whether adding ``new_key -> implies`` introduces a dependency cycle."""
    if new_key in implies:
        return True

    visited: set[str] = set()
    stack = list(implies)

    while stack:
        current = stack.pop()

        if current == new_key:
            return True

        if current in visited:
            continue

        visited.add(current)
        target = specs.get(current)

        if target is not None:
            stack.extend(target.implies)

    return False


@final
class PermissionRegistry:
    """In-memory registry of core and plugin permissions."""

    __slots__ = ("_specs",)

    def __init__(self) -> None:
        """Initialize the registry with Pulsarity's built-in permissions."""
        self._specs: dict[str, PermissionSpec] = {}
        self._register_defaults()

    def register(self, spec: PermissionSpec) -> None:
        """Register a core or plugin permission specification.

        Args:
            spec: Metadata describing the permission.

        Raises:
            TypeError: If ``spec`` is not a ``PermissionSpec``.
            ValueError: If ``spec.key`` is already registered or introduces an
                implication cycle.
        """
        if not isinstance(spec, PermissionSpec):
            msg = "spec must be a PermissionSpec instance"
            raise TypeError(msg)

        if spec.key in self._specs:
            msg = f"Permission '{spec.key}' is already registered"
            raise ValueError(msg)

        if _has_implication_cycle(self._specs, spec.key, spec.implies):
            msg = f"Permission '{spec.key}' introduces an implication cycle"
            raise ValueError(msg)

        self._specs[spec.key] = spec

    def get(self, key: str) -> PermissionSpec | None:
        """Return the ``PermissionSpec`` registered under ``key``, or ``None``."""
        return self._specs.get(key)

    @property
    def specs(self) -> Mapping[str, PermissionSpec]:
        """Read-only mapping of registered permission keys to ``PermissionSpec``."""
        return MappingProxyType(self._specs)

    def list_by_domain(self) -> Mapping[str, tuple[PermissionSpec, ...]]:
        """Group registered permissions by ``domain`` in registration order."""
        grouped: dict[str, list[PermissionSpec]] = defaultdict(list)

        for spec in self._specs.values():
            grouped[spec.domain].append(spec)

        return MappingProxyType(
            {domain: tuple(items) for domain, items in grouped.items()}
        )

    def resolve_scopes(self, granted: Iterable[str]) -> frozenset[str]:
        """Expand ``granted`` permission keys with all transitively implied keys.

        Unknown keys present in ``granted`` are preserved so legacy or disabled
        plugin scopes do not fail lookup, though they imply nothing.
        """
        effective = set(granted)
        stack = list(effective)

        while stack:
            key = stack.pop()
            spec = self._specs.get(key)

            if spec is None:
                continue

            for implied in spec.implies:
                if implied not in effective:
                    effective.add(implied)
                    stack.append(implied)

        return frozenset(effective)

    def clear(self) -> None:
        """Reset registered permissions to only the built-in defaults."""
        self._specs.clear()
        self._register_defaults()

    def _register_defaults(self) -> None:
        """Register all built-in ``SystemPerms`` specifications."""
        defaults = (
            PermissionSpec(
                key=SystemPerms.EVENTS_READ,
                domain="events",
                label_key=LocalizationKey("perm_events_read"),
                description_key=LocalizationKey("perm_events_read_description"),
                allow_unauthenticated=True,
                builtin=True,
            ),
            PermissionSpec(
                key=SystemPerms.EVENTS_WRITE,
                domain="events",
                label_key=LocalizationKey("perm_events_write"),
                description_key=LocalizationKey("perm_events_write_description"),
                implies=(SystemPerms.EVENTS_READ,),
                builtin=True,
            ),
            PermissionSpec(
                key=SystemPerms.PILOTS_READ,
                domain="pilots",
                label_key=LocalizationKey("perm_pilots_read"),
                description_key=LocalizationKey("perm_pilots_read_description"),
                allow_unauthenticated=True,
                builtin=True,
            ),
            PermissionSpec(
                key=SystemPerms.PILOTS_WRITE,
                domain="pilots",
                label_key=LocalizationKey("perm_pilots_write"),
                description_key=LocalizationKey("perm_pilots_write_description"),
                implies=(SystemPerms.PILOTS_READ,),
                builtin=True,
            ),
            PermissionSpec(
                key=SystemPerms.TIMERS_READ,
                domain="timers",
                label_key=LocalizationKey("perm_timers_read"),
                description_key=LocalizationKey("perm_timers_read_description"),
                builtin=True,
            ),
            PermissionSpec(
                key=SystemPerms.TIMERS_WRITE,
                domain="timers",
                label_key=LocalizationKey("perm_timers_write"),
                description_key=LocalizationKey("perm_timers_write_description"),
                implies=(SystemPerms.TIMERS_READ,),
                builtin=True,
            ),
            PermissionSpec(
                key=SystemPerms.RACE_CONTROL,
                domain="race",
                label_key=LocalizationKey("perm_race_control"),
                description_key=LocalizationKey("perm_race_control_description"),
                implies=(SystemPerms.EVENTS_READ, SystemPerms.PILOTS_READ),
                builtin=True,
            ),
            PermissionSpec(
                key=SystemPerms.USERS_READ,
                domain="users",
                label_key=LocalizationKey("perm_users_read"),
                description_key=LocalizationKey("perm_users_read_description"),
                builtin=True,
            ),
            PermissionSpec(
                key=SystemPerms.USERS_WRITE,
                domain="users",
                label_key=LocalizationKey("perm_users_write"),
                description_key=LocalizationKey("perm_users_write_description"),
                implies=(SystemPerms.USERS_READ,),
                builtin=True,
            ),
            PermissionSpec(
                key=SystemPerms.SYSTEM_CONTROL,
                domain="system",
                label_key=LocalizationKey("perm_system_control"),
                description_key=LocalizationKey("perm_system_control_description"),
                builtin=True,
            ),
        )

        for spec in defaults:
            self.register(spec)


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


def _validate_permission_part(value: str, label: str) -> str:
    """Validate a plugin permission namespace or action segment."""
    if not isinstance(value, str):
        msg = f"{label} must be a string"
        raise TypeError(msg)

    if _PERM_PART_RE.fullmatch(value) is None:
        msg = (
            f"{label} must be 1-64 characters using only lowercase letters, "
            "digits, '_', or '-'"
        )
        raise ValueError(msg)

    return value


def _validate_namespace_not_reserved(namespace: str) -> str:
    """Validate a plugin permission namespace and reject reserved core domains."""
    _validate_permission_part(namespace, "Permission namespace")

    if namespace in CORE_PERMISSION_DOMAINS:
        msg = (
            f"Permission namespace '{namespace}' is reserved for core system "
            "permissions"
        )
        raise ValueError(msg)

    return namespace


def _normalize_implies(implies: Iterable[str]) -> tuple[str, ...]:
    """Validate and normalize an iterable of implied permission keys."""
    if isinstance(implies, str | bytes):
        msg = "implies must be an iterable of permission keys, not a single string"
        raise TypeError(msg)

    normalized: list[str] = []

    for item in implies:
        if not isinstance(item, str):
            msg = "Every entry in implies must be a permission key string"
            raise TypeError(msg)

        if not item.strip():
            msg = "Implied permission keys must be non-empty strings"
            raise ValueError(msg)

        normalized.append(item)

    return tuple(normalized)


def register_permission(  # noqa: PLR0913
    name: str,
    *,
    namespace: str,
    label_key: LocalizationKey,
    description_key: LocalizationKey | None = None,
    implies: Iterable[str] = (),
    allow_unauthenticated: bool = False,
) -> str:
    """Register a plugin permission and return its qualified key string.

    Args:
        name: Action identifier within ``namespace`` (1-64 characters using
            lowercase letters, digits, ``'_'``, or ``'-'``).
        namespace: Unique plugin namespace (1-64 characters using lowercase
            letters, digits, ``'_'``, or ``'-'``; cannot be a reserved core
            domain).
        label_key: Localization key for the permission display name.
        description_key: Optional localization key for permission help text.
        implies: Permission keys (such as ``SystemPerms.EVENTS_READ`` or other
            plugin permissions) automatically granted when this permission is
            held.
        allow_unauthenticated: Whether administrators may grant this permission
            to the ``UNAUTHENTICATED`` role. Defaults to ``False``.

    Returns:
        Qualified permission key (``"<namespace>:<name>"``).

    Raises:
        TypeError: If any argument has an incompatible type.
        ValueError: If ``name`` or ``namespace`` is invalid or reserved, the
            combined key exceeds 64 characters, the permission is already
            registered, or ``implies`` introduces a dependency cycle.
    """
    _validate_namespace_not_reserved(namespace)
    _validate_permission_part(name, "Permission name")

    key = f"{namespace}:{name}"

    if len(key) > MAX_PERMISSION_KEY_LENGTH:
        msg = (
            f"Qualified permission key '{key}' exceeds {MAX_PERMISSION_KEY_LENGTH} "
            "characters"
        )
        raise ValueError(msg)

    spec = PermissionSpec(
        key=key,
        domain=namespace,
        label_key=label_key,
        description_key=description_key,
        implies=_normalize_implies(implies),
        allow_unauthenticated=allow_unauthenticated,
        builtin=False,
    )
    ctx.permission_registry.register(spec)

    if hasattr(ctx, "auth_cache"):
        ctx.auth_cache.invalidate_all()

    return key


@dataclass(frozen=True, slots=True)
class PermissionNamespace:
    """Handle for registering multiple permissions under one plugin namespace."""

    namespace: str
    """Validated plugin permission namespace."""

    def __post_init__(self) -> None:
        """Validate that `namespace` is well-formed and not a core domain."""
        _validate_namespace_not_reserved(self.namespace)

    def register(
        self,
        name: str,
        *,
        label_key: LocalizationKey,
        description_key: LocalizationKey | None = None,
        implies: Iterable[str] = (),
        allow_unauthenticated: bool = False,
    ) -> str:
        """Register a permission under this namespace and return its key.

        Args:
            name: Action identifier within this namespace (1-64 characters
                using lowercase letters, digits, ``'_'``, or ``'-'``).
            label_key: Localization key for the permission display name.
            description_key: Optional localization key for help text.
            implies: Permission keys automatically granted when this permission
                is held.
            allow_unauthenticated: Whether administrators may grant this
                permission to the ``UNAUTHENTICATED`` role.

        Returns:
            Qualified permission key (``"<namespace>:<name>"``).

        Raises:
            TypeError: If any argument has an incompatible type.
            ValueError: If ``name`` is invalid, the combined key exceeds 64
                characters, the permission is already registered, or ``implies``
                introduces a dependency cycle.
        """
        return register_permission(
            name,
            namespace=self.namespace,
            label_key=label_key,
            description_key=description_key,
            implies=implies,
            allow_unauthenticated=allow_unauthenticated,
        )
