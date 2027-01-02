"""Isolated plugin test context without Granian or SQLite."""

from __future__ import annotations

import asyncio
import contextlib
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self, final

from pulsarity._core import ctx
from pulsarity._core.database.field_stores import FieldStoreRegistry
from pulsarity._core.events import EventBroker
from pulsarity._core.localization import LocalizationRegistry
from pulsarity._core.permission import PermissionRegistry
from pulsarity._core.plugins.contract import PluginContext, PulsarityPlugin
from pulsarity._core.race.ruleset import RulesetRegistry
from pulsarity._core.testing._contracts import assert_valid_plugin
from pulsarity._core.testing._fakes import EventDispatcher
from pulsarity._core.timing_interface.registry import TimerRegistry
from pulsarity._core.user_interface.registry import UIRegistry
from pulsarity._core.utils.background import BackgroundTaskManager
from pulsarity._core.webserver._auth import AuthScopeCache

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from types import TracebackType

    from pulsarity._core.localization import LocalizationKey

_UNSET = object()

_MANAGED_ATTRS = (
    "auth_cache",
    "background_tasks",
    "event_broker",
    "field_registry",
    "localization_registry",
    "permission_registry",
    "ruleset_registry",
    "timer_registry",
    "ui_registry",
)


def ensure_registries_initialized() -> None:
    """Populate missing `ctx` registries so import-time decorators succeed.

    Existing attributes on `pulsarity._core.ctx` are left untouched so already
    configured test suites (including Pulsarity's internal test suite) are not
    overwritten.
    """
    factories: tuple[tuple[str, type[Any]], ...] = (
        ("auth_cache", AuthScopeCache),
        ("background_tasks", BackgroundTaskManager),
        ("event_broker", EventBroker),
        ("field_registry", FieldStoreRegistry),
        ("localization_registry", LocalizationRegistry),
        ("permission_registry", PermissionRegistry),
        ("ruleset_registry", RulesetRegistry),
        ("timer_registry", TimerRegistry),
        ("ui_registry", UIRegistry),
    )

    for attr_name, factory in factories:
        if not hasattr(ctx, attr_name):
            setattr(ctx, attr_name, factory())


@final
class PluginTestContext:
    """Context manager providing isolated Pulsarity registries for plugin tests."""

    __slots__ = (
        "_active",
        "_auth_cache",
        "_background_tasks",
        "_dispatcher",
        "_event_broker",
        "_field_registry",
        "_localization_registry",
        "_permission_registry",
        "_ruleset_registry",
        "_saved",
        "_timer_registry",
        "_ui_registry",
    )

    def __init__(self) -> None:
        """Initialize an inactive isolated plugin test context."""
        self._active = False
        """Whether this context is currently entered."""
        self._saved: dict[str, Any] = {}
        """Previous `ctx` attribute values saved on entry."""
        self._auth_cache = AuthScopeCache()
        """Isolated auth scope cache."""
        self._background_tasks = BackgroundTaskManager()
        """Isolated background task manager."""
        self._event_broker = EventBroker()
        """Isolated event broker."""
        self._field_registry = FieldStoreRegistry()
        """Isolated entity/system field registry."""
        self._localization_registry = LocalizationRegistry()
        """Isolated localization registry."""
        self._permission_registry = PermissionRegistry()
        """Isolated permission registry."""
        self._ruleset_registry = RulesetRegistry()
        """Isolated race ruleset registry."""
        self._timer_registry = TimerRegistry()
        """Isolated timer interface registry."""
        self._ui_registry = UIRegistry()
        """Isolated UI element and page registry."""
        self._dispatcher = EventDispatcher(broker=self._event_broker)
        """Event dispatcher bound to this context's isolated `EventBroker`."""

    def __enter__(self) -> Self:
        """Bind fresh isolated registries onto `pulsarity._core.ctx`.

        Returns:
            This active `PluginTestContext`.

        Raises:
            RuntimeError: If this context is already active.
        """
        if self._active:
            msg = "PluginTestContext is already active"
            raise RuntimeError(msg)

        for attr_name in (*_MANAGED_ATTRS, "evt_loop"):
            self._saved[attr_name] = getattr(ctx, attr_name, _UNSET)

        ctx.auth_cache = self._auth_cache
        ctx.background_tasks = self._background_tasks
        ctx.event_broker = self._event_broker
        ctx.field_registry = self._field_registry
        ctx.localization_registry = self._localization_registry
        ctx.permission_registry = self._permission_registry
        ctx.ruleset_registry = self._ruleset_registry
        ctx.timer_registry = self._timer_registry
        ctx.ui_registry = self._ui_registry

        with contextlib.suppress(RuntimeError):
            ctx.evt_loop = asyncio.get_running_loop()

        self._active = True
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Clear isolated registries and restore previous `ctx` attributes."""
        _ = (exc_type, exc, tb)

        if not self._active:
            return

        try:
            self.clear()
        finally:
            for attr_name, prev in self._saved.items():
                if prev is _UNSET:
                    if hasattr(ctx, attr_name):
                        delattr(ctx, attr_name)
                else:
                    setattr(ctx, attr_name, prev)

            self._saved.clear()
            self._active = False

    async def __aenter__(self) -> Self:
        """Enter the isolated context asynchronously."""
        return self.__enter__()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Drain background tasks, clear registries, and restore `ctx`."""
        try:
            if self._active:
                await self.drain_background_tasks()
        finally:
            self.__exit__(exc_type, exc, tb)

    @property
    def events(self) -> EventDispatcher:
        """`EventDispatcher` bound to this context's isolated `EventBroker`."""
        if not self._active:
            msg = "PluginTestContext is not active"
            raise RuntimeError(msg)

        return self._dispatcher

    @property
    def registered_timers(self) -> tuple[str, ...]:
        """UIDs of all `TimerInterface` classes registered in this context."""
        return tuple(spec.meta.uid for spec in self._timer_registry.list_registered())

    @property
    def registered_rulesets(self) -> tuple[str, ...]:
        """UIDs of all `RaceRuleset` classes registered in this context."""
        return tuple(
            cls.__meta__.uid for cls in self._ruleset_registry.list_registered()
        )

    @property
    def registered_permissions(self) -> frozenset[str]:
        """Qualified keys of all permissions registered in this context."""
        return frozenset(self._permission_registry.specs)

    def has_localization_key(self, key: LocalizationKey | str) -> bool:
        """Return whether `key` is defined in the `en-us` message table."""
        return self._localization_registry.has_default_message(key)

    def resolve_localization(
        self, key: LocalizationKey | str, *, fallback: str = ""
    ) -> str:
        """Resolve `key` from the `en-us` message table, or return `fallback`."""
        return self._localization_registry.resolve_default_message(
            key, fallback=fallback
        )

    async def drain_background_tasks(self, timeout: float = 5.0) -> None:
        """Await all pending background tasks scheduled in this context.

        Args:
            timeout: Maximum wait duration in seconds before cancelling tasks.
        """
        await self._background_tasks.shutdown(timeout)

    @contextlib.asynccontextmanager
    async def load_plugin[T: PulsarityPlugin](
        self,
        plugin_cls: type[T],
        *,
        data_dir: Path | None = None,
        version: str = "0.0.0",
    ) -> AsyncGenerator[tuple[T, PluginContext]]:
        """Validate, set up, yield, and tear down a `PulsarityPlugin`.

        Args:
            plugin_cls: Concrete `PulsarityPlugin` subclass to load.
            data_dir: Optional root directory for isolated plugin data.
                Defaults to a temporary directory cleaned up on exit.
            version: Distribution version string exposed on `PluginContext`.

        Yields:
            `(plugin_instance, plugin_context)` after `await plugin.setup(...)`.
        """
        assert_valid_plugin(plugin_cls)
        plugin = plugin_cls()

        with contextlib.ExitStack() as stack:
            base_dir = (
                data_dir
                if data_dir is not None
                else Path(stack.enter_context(tempfile.TemporaryDirectory()))
            )
            plugin_ctx = PluginContext(
                meta=plugin_cls.__meta__,
                version=version,
                base_data_dir=base_dir,
            )
            await plugin.setup(plugin_ctx)

            try:
                yield plugin, plugin_ctx
            finally:
                await plugin.teardown(plugin_ctx)

    def clear(self) -> None:
        """Clear all isolated registries, caches, and event dispatch history."""
        self._auth_cache.invalidate_all()
        self._field_registry.clear()
        self._localization_registry.clear()
        self._permission_registry.clear()
        self._ruleset_registry.clear()
        self._timer_registry.clear()
        self._ui_registry.clear()
        self._dispatcher.clear()


def plugin_test_context() -> PluginTestContext:
    """Create a fresh isolated `PluginTestContext` (sync or async)."""
    return PluginTestContext()
