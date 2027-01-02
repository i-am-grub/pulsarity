"""Deferred plugin registration collector applied explicitly in ``setup()``."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, final

from pulsarity._core import ctx
from pulsarity._core.database.field_stores import (
    EntityFieldSchema,
    EntityTarget,
    SystemSettingsSchema,
)
from pulsarity._core.events.broker import CallbackPriority, validate_event_callback
from pulsarity._core.fields.schema import apply_field_schema, is_field_schema
from pulsarity._core.localization import LocalizationNamespace
from pulsarity._core.permission import PermissionSpec, build_permission_spec
from pulsarity._core.plugins.contract import PluginMeta

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pulsarity._core._protobuf.websocket_pb2 import EventID
    from pulsarity._core.events.broker import EventCallback
    from pulsarity._core.localization import LocalizationKey, LocalizationPack
    from pulsarity._core.race.ruleset import RaceRuleset
    from pulsarity._core.timing_interface.timer_interface import TimerInterface


class _EntityFieldDecorator(Protocol):
    """Protocol for ``@registry.entity_fields(...)`` class decorator."""

    def __call__[T: EntityFieldSchema](self, schema: type[T], /) -> type[T]: ...


class _EventCallbackDecorator(Protocol):
    """Protocol for ``@registry.on_event(...)`` callback decorator."""

    def __call__[T: EventCallback](self, callback: T, /) -> T: ...


@final
class PluginRegistry:
    """Namespace-scoped collector for deferred plugin component registrations.

    Declare localizations, permissions, schemas, rulesets, timers, and event
    callbacks at module level without mutating global ``ctx`` registries at
    import time, then call ``registry.apply()`` inside ``setup(ctx)`` and
    ``registry.unapply()`` inside ``teardown(ctx)``.
    """

    __slots__ = (
        "_entity_fields",
        "_event_callbacks",
        "_l10n",
        "_localization_dirs",
        "_localization_packs",
        "_meta",
        "_namespace",
        "_permissions",
        "_rulesets",
        "_system_settings",
        "_timers",
    )

    def __init__(self, meta: PluginMeta) -> None:
        """Initialize a deferred registry bound to ``meta``.

        Args:
            meta: Validated ``PluginMeta`` descriptor for this plugin.

        Raises:
            TypeError: If ``meta`` is not a ``PluginMeta`` instance.
        """
        if not isinstance(meta, PluginMeta):
            msg = (
                f"PluginRegistry requires a PluginMeta instance, "
                f"got {type(meta).__name__}"
            )
            raise TypeError(msg)

        self._meta = meta
        """Validated plugin metadata descriptor."""
        self._namespace = meta.namespace
        """Validated external plugin namespace."""
        self._l10n = LocalizationNamespace(meta.namespace)
        """Pre-bound localization key factory for this namespace."""
        self._localization_dirs: list[Path] = []
        """Deferred localization directory paths."""
        self._localization_packs: list[
            tuple[LocalizationPack, dict[str, LocalizationPack]]
        ] = []
        """Deferred programmatic localization packs."""
        self._permissions: list[PermissionSpec] = []
        """Deferred RBAC permission specifications."""
        self._system_settings: list[type[SystemSettingsSchema]] = []
        """Deferred global system settings schema classes."""
        self._entity_fields: list[tuple[EntityTarget, type[EntityFieldSchema]]] = []
        """Deferred entity field schema registrations."""
        self._rulesets: list[type[RaceRuleset]] = []
        """Deferred race ruleset classes."""
        self._timers: list[type[TimerInterface[Any, Any, Any]]] = []
        """Deferred timer interface classes."""
        self._event_callbacks: list[
            tuple[EventCallback, EventID, dict[str, Any] | None, CallbackPriority]
        ] = []
        """Deferred event broker callback registrations."""

    @property
    def meta(self) -> PluginMeta:
        """Return the ``PluginMeta`` bound to this registry."""
        return self._meta

    @property
    def namespace(self) -> str:
        """Return the plugin namespace bound to this registry."""
        return self._namespace

    @property
    def l10n(self) -> LocalizationNamespace:
        """Return a ``LocalizationNamespace`` handle bound to this plugin."""
        return self._l10n

    def localization_dir(self, directory: Path | str) -> LocalizationNamespace:
        """Queue a directory of ``<locale>.json`` packs for registration on ``apply()``.

        Args:
            directory: Directory containing ``en-us.json`` and optional locales.

        Returns:
            The plugin's ``LocalizationNamespace`` handle.
        """
        self._localization_dirs.append(Path(directory))
        return self._l10n

    def localizations(
        self,
        *,
        en_us: LocalizationPack,
        **locales: LocalizationPack,
    ) -> LocalizationNamespace:
        """Queue programmatic localization packs for registration on ``apply()``.

        Args:
            en_us: Required default/fallback ``en-us`` localization pack.
            **locales: Additional locale packs keyed by locale identifier.

        Returns:
            The plugin's ``LocalizationNamespace`` handle.
        """
        self._localization_packs.append((en_us, locales))
        return self._l10n

    def permission(
        self,
        name: str,
        *,
        label_key: LocalizationKey,
        description_key: LocalizationKey | None = None,
        implies: Iterable[str] = (),
        allow_unauthenticated: bool = False,
    ) -> str:
        """Validate and queue a plugin permission, returning its qualified key.

        Args:
            name: Action identifier within this plugin's namespace.
            label_key: Localization key for the permission display name.
            description_key: Optional localization key for help text.
            implies: Permission keys automatically granted when held.
            allow_unauthenticated: Whether guests may be granted this permission.

        Returns:
            Qualified permission key (``"<namespace>:<name>"``).

        Raises:
            TypeError: If any argument has an incompatible type.
            ValueError: If ``name`` is invalid or already queued in this registry.
        """
        spec = build_permission_spec(
            name,
            namespace=self._namespace,
            label_key=label_key,
            description_key=description_key,
            implies=implies,
            allow_unauthenticated=allow_unauthenticated,
        )

        if any(existing.key == spec.key for existing in self._permissions):
            msg = (
                f"Permission {spec.key!r} is already registered in this PluginRegistry"
            )
            raise ValueError(msg)

        self._permissions.append(spec)
        return spec.key

    def system_settings[T: SystemSettingsSchema](self, schema: type[T], /) -> type[T]:
        """Wrap a ``SystemSettingsSchema`` with ``@field_schema`` and queue it.

        Args:
            schema: Subclass of ``SystemSettingsSchema``.

        Returns:
            Frozen, slotted, keyword-only dataclass schema class.
        """
        resolved = schema if is_field_schema(schema) else apply_field_schema(schema)
        self._system_settings.append(resolved)
        return resolved

    def entity_fields(self, target: EntityTarget) -> _EntityFieldDecorator:
        """Decorate an ``EntityFieldSchema`` with ``@field_schema`` and queue it.

        Args:
            target: Target race database entity (e.g., ``EntityTarget.PILOT``).

        Returns:
            Class decorator for ``EntityFieldSchema`` subclasses.

        Raises:
            TypeError: If ``target`` is not an ``EntityTarget`` member.
        """
        if not isinstance(target, EntityTarget):
            msg = (
                "entity_fields target must be an EntityTarget member, "
                f"got {type(target).__name__}"
            )
            raise TypeError(msg)

        def _decorator[T: EntityFieldSchema](schema: type[T], /) -> type[T]:
            resolved = schema if is_field_schema(schema) else apply_field_schema(schema)
            self._entity_fields.append((target, resolved))
            return resolved

        return _decorator

    def ruleset[T: RaceRuleset](self, cls: type[T], /) -> type[T]:
        """Decorate a ``RaceRuleset`` subclass and queue it for ``apply()``."""
        self._rulesets.append(cls)
        return cls

    def timer[T: TimerInterface[Any, Any, Any]](self, cls: type[T], /) -> type[T]:
        """Decorate a ``TimerInterface`` subclass and queue it for ``apply()``."""
        self._timers.append(cls)
        return cls

    def on_event(
        self,
        event: EventID,
        *,
        default_kwargs: dict[str, Any] | None = None,
        priority: CallbackPriority = CallbackPriority.NORMAL,
    ) -> _EventCallbackDecorator:
        """Return a decorator that validates and queues an async event callback.

        Args:
            event: Event identifier to subscribe to.
            default_kwargs: Optional default payload merged into event data.
            priority: Callback execution priority tier.

        Returns:
            Decorator preserving the decorated async function.
        """
        if not isinstance(priority, CallbackPriority):
            msg = "priority must be a CallbackPriority member"
            raise TypeError(msg)

        def _decorator[T: EventCallback](callback: T, /) -> T:
            validate_event_callback(callback, priority)
            self._event_callbacks.append((callback, event, default_kwargs, priority))
            return callback

        return _decorator

    def _apply_localizations_and_permissions(self) -> None:
        """Register queued localizations and RBAC permissions."""
        for directory in self._localization_dirs:
            ctx.localization_registry.register_localization_dir(
                self._namespace,
                directory,
            )

        for en_us, locales in self._localization_packs:
            ctx.localization_registry.register_localizations(
                self._namespace,
                en_us=en_us,
                **locales,
            )

        if self._permissions:
            for spec in self._permissions:
                ctx.permission_registry.register(spec)

            if hasattr(ctx, "auth_cache"):
                ctx.auth_cache.invalidate_all()

    def apply(self) -> None:
        """Replay all queued registrations into the active Pulsarity context."""
        self._apply_localizations_and_permissions()

        for sys_schema in self._system_settings:
            ctx.field_registry.register_system_settings(
                namespace=self._namespace,
                schema=sys_schema,
            )

        for target, ent_schema in self._entity_fields:
            ctx.field_registry.register_entity_fields(
                target,
                namespace=self._namespace,
                schema=ent_schema,
            )

        for ruleset_cls in self._rulesets:
            ctx.ruleset_registry.register(ruleset_cls)

        for timer_cls in self._timers:
            ctx.timer_registry.register(timer_cls)

        for callback, event, default_kwargs, priority in self._event_callbacks:
            ctx.event_broker.register_event_callback(
                callback,
                event,
                default_kwargs=default_kwargs,
                priority=priority,
            )

    def unapply(self) -> None:
        """Unregister event callbacks previously registered by this registry."""
        for callback, event, _default_kwargs, _priority in reversed(
            self._event_callbacks
        ):
            with contextlib.suppress(RuntimeError):
                ctx.event_broker.unregister_event_callback(callback, event)
