"""Runtime external plugin lifecycle manager and DB state persistence."""

from __future__ import annotations

import inspect
import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING, final

import pulsarity
from pulsarity._core.database.system.plugin import PluginState
from pulsarity._core.plugins.contract import (
    PluginContext,
    PluginMeta,
    PluginPlatform,
    PulsarityPlugin,
    validate_plugin_namespace,
)
from pulsarity._core.plugins.discovery import (
    DiscoveredEntryPoint,
    PluginRecord,
    PluginStatus,
    check_runtime_compatibility,
    discover_entry_points,
    is_gil_enabled,
    normalize_platform,
    resolve_load_order,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

logger = logging.getLogger(__name__)


def _load_and_validate_class(
    ep: DiscoveredEntryPoint,
    *,
    pulsarity_version: str,
    gil_enabled: bool,
    current_platform: PluginPlatform | None,
) -> tuple[type[PulsarityPlugin] | None, PluginMeta | None, PluginStatus, str | None]:
    """Import an entry point and validate its ``PulsarityPlugin`` contract."""
    try:
        loaded = ep.loader()
    except Exception as exc:
        logger.exception("Failed importing plugin '%s'", ep.namespace)
        return None, None, PluginStatus.FAILED, f"Import failed: {exc}"

    if (
        not isinstance(loaded, type)
        or not issubclass(loaded, PulsarityPlugin)
        or inspect.isabstract(loaded)
    ):
        return (
            None,
            None,
            PluginStatus.FAILED,
            "Entry point must reference a concrete PulsarityPlugin subclass",
        )

    meta = getattr(loaded, "__meta__", None)

    if not isinstance(meta, PluginMeta):
        return (
            None,
            None,
            PluginStatus.FAILED,
            "Plugin class must define a PluginMeta '__meta__' attribute",
        )

    if meta.namespace != ep.namespace:
        return (
            None,
            meta,
            PluginStatus.FAILED,
            (
                f"PluginMeta.namespace {meta.namespace!r} does not match "
                f"entry-point name {ep.namespace!r}"
            ),
        )

    compatible, reason = check_runtime_compatibility(
        meta,
        pulsarity_version=pulsarity_version,
        gil_enabled=gil_enabled,
        current_platform=current_platform,
    )

    if not compatible:
        return None, meta, PluginStatus.INCOMPATIBLE, reason

    return loaded, meta, PluginStatus.DISCOVERED, None


@final
class PluginManager:
    """Discovers, validates, initializes, and shuts down external plugins."""

    __slots__ = ("_data_dir", "_enabled", "_loaded", "_records")

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        enabled: bool = True,
    ) -> None:
        """Initialize the plugin manager.

        Args:
            data_dir: Root directory for isolated per-plugin data folders.
                Defaults to ``Path("plugins_data")``.
            enabled: When ``False`` (safe mode via ``--no-plugins``), external
                plugin discovery and loading are skipped.
        """
        self._data_dir = data_dir or Path("plugins_data")
        """Root directory containing isolated per-plugin data folders."""
        self._enabled = enabled
        """Whether external plugin loading is enabled for this server run."""
        self._records: dict[str, PluginRecord] = {}
        """Discovered plugin status records keyed by entry-point namespace."""
        self._loaded: list[tuple[PulsarityPlugin, PluginContext]] = []
        """Loaded plugins paired with their contexts in initialization order."""

    @property
    def enabled(self) -> bool:
        """Return whether external plugin loading is enabled."""
        return self._enabled

    def list_plugins(self) -> tuple[PluginRecord, ...]:
        """Return all discovered plugin records in deterministic order."""
        return tuple(self._records.values())

    def get_plugin(self, namespace: str) -> PluginRecord | None:
        """Return the ``PluginRecord`` for ``namespace``, if discovered."""
        return self._records.get(namespace)

    async def set_enabled(self, namespace: str, enabled: bool) -> PluginState:
        """Persist a plugin's enabled state in ``system.db`` for next restart.

        Args:
            namespace: Validated external plugin namespace.
            enabled: Target enabled state.

        Returns:
            Updated or created ``PluginState`` ORM row.
        """
        validate_plugin_namespace(namespace)
        row, created = await PluginState.get_or_create(
            namespace=namespace,
            defaults={"enabled": enabled},
        )

        if not created and row.enabled != enabled:
            row.enabled = enabled
            await row.save(update_fields=["enabled"])

        if namespace in self._records:
            self._records[namespace].enabled = enabled

        return row

    async def startup(
        self,
        *,
        entry_points: Sequence[DiscoveredEntryPoint] | None = None,
        pulsarity_version: str | None = None,
        gil_enabled: bool | None = None,
        current_platform: PluginPlatform | None = None,
    ) -> None:
        """Discover, validate, and initialize enabled external plugins.

        Args:
            entry_points: Optional pre-discovered entry points (for testing).
            pulsarity_version: Optional version override (for testing).
            gil_enabled: Optional GIL state override (for testing).
            current_platform: Optional OS platform override (for testing).
        """
        self._records.clear()
        self._loaded.clear()

        if not self._enabled:
            logger.info("External plugin loading disabled (--no-plugins safe mode)")
            return

        discovered = (
            tuple(entry_points) if entry_points is not None else discover_entry_points()
        )
        version = pulsarity_version or pulsarity.__version__
        resolved_gil = is_gil_enabled() if gil_enabled is None else gil_enabled
        resolved_platform = (
            normalize_platform(sys.platform)
            if current_platform is None
            else current_platform
        )
        valid_eps = self._collect_unique_entry_points(discovered)

        if not valid_eps:
            return

        enabled_map = await self._sync_db_states(valid_eps)
        candidates = self._prepare_candidates(
            valid_eps,
            enabled_map,
            pulsarity_version=version,
            gil_enabled=resolved_gil,
            current_platform=resolved_platform,
        )

        if not candidates:
            return

        await self._initialize_in_order(candidates)

    def _collect_unique_entry_points(
        self,
        discovered: Sequence[DiscoveredEntryPoint],
    ) -> dict[str, DiscoveredEntryPoint]:
        """Validate entry-point namespaces and isolate duplicates."""
        valid_eps: dict[str, DiscoveredEntryPoint] = {}
        duplicate_namespaces: set[str] = set()

        for ep in discovered:
            try:
                validate_plugin_namespace(ep.namespace)
            except (TypeError, ValueError) as exc:
                self._records[ep.namespace] = PluginRecord(
                    namespace=ep.namespace,
                    dist_name=ep.dist_name,
                    dist_version=ep.dist_version,
                    entry_point_value=ep.value,
                    status=PluginStatus.FAILED,
                    error=str(exc),
                )
                logger.warning("Invalid plugin namespace %r: %s", ep.namespace, exc)
                continue

            if ep.namespace in valid_eps or ep.namespace in duplicate_namespaces:
                duplicate_namespaces.add(ep.namespace)
                valid_eps.pop(ep.namespace, None)
                self._records[ep.namespace] = PluginRecord(
                    namespace=ep.namespace,
                    dist_name=ep.dist_name,
                    dist_version=ep.dist_version,
                    entry_point_value=ep.value,
                    status=PluginStatus.FAILED,
                    error=(
                        f"Duplicate plugin entry point for namespace {ep.namespace!r}"
                    ),
                )
                logger.error("Duplicate plugin entry point for %r", ep.namespace)
                continue

            valid_eps[ep.namespace] = ep
            self._records[ep.namespace] = PluginRecord(
                namespace=ep.namespace,
                dist_name=ep.dist_name,
                dist_version=ep.dist_version,
                entry_point_value=ep.value,
            )

        return valid_eps

    async def _sync_db_states(
        self,
        valid_eps: dict[str, DiscoveredEntryPoint],
    ) -> dict[str, bool]:
        """Sync ``PluginState`` rows in ``system.db`` and return enabled flags."""
        enabled_map: dict[str, bool] = {}

        for namespace in valid_eps:
            state, _ = await PluginState.get_or_create(
                namespace=namespace,
                defaults={"enabled": True},
            )
            enabled_map[namespace] = state.enabled
            self._records[namespace].enabled = state.enabled

        return enabled_map

    def _prepare_candidates(
        self,
        valid_eps: dict[str, DiscoveredEntryPoint],
        enabled_map: dict[str, bool],
        *,
        pulsarity_version: str,
        gil_enabled: bool,
        current_platform: PluginPlatform | None,
    ) -> dict[str, tuple[DiscoveredEntryPoint, type[PulsarityPlugin], PluginMeta]]:
        """Import enabled plugins and validate metadata and runtime compatibility."""
        candidates: dict[
            str, tuple[DiscoveredEntryPoint, type[PulsarityPlugin], PluginMeta]
        ] = {}

        for namespace, ep in valid_eps.items():
            record = self._records[namespace]

            if not enabled_map[namespace]:
                record.status = PluginStatus.DISABLED
                logger.info("Skipping disabled plugin '%s'", namespace)
                continue

            plugin_cls, meta, status, error = _load_and_validate_class(
                ep,
                pulsarity_version=pulsarity_version,
                gil_enabled=gil_enabled,
                current_platform=current_platform,
            )
            record.meta = meta

            if plugin_cls is None or meta is None:
                record.status = status
                record.error = error
                logger.error("Plugin '%s' not loaded: %s", namespace, error)
                continue

            candidates[namespace] = (ep, plugin_cls, meta)

        return candidates

    async def _initialize_in_order(
        self,
        candidates: dict[
            str, tuple[DiscoveredEntryPoint, type[PulsarityPlugin], PluginMeta]
        ],
    ) -> None:
        """Resolve dependencies and run ``setup()`` in topological order."""
        metas = {ns: item[2] for ns, item in candidates.items()}
        load_order, dep_errors = resolve_load_order(metas)

        for namespace, error in dep_errors.items():
            record = self._records[namespace]
            record.status = PluginStatus.FAILED
            record.error = error
            logger.error("Plugin '%s' dependency error: %s", namespace, error)

        failed_setup: set[str] = set()

        for namespace in load_order:
            ep, plugin_cls, meta = candidates[namespace]
            record = self._records[namespace]
            failed_deps = [dep for dep in meta.requires if dep in failed_setup]

            if failed_deps:
                reason = f"Required plugin(s) failed setup: {', '.join(failed_deps)}"
                record.status = PluginStatus.FAILED
                record.error = reason
                failed_setup.add(namespace)
                logger.error("Skipping plugin '%s': %s", namespace, reason)
                continue

            plugin_ctx = PluginContext(
                meta=meta,
                version=ep.dist_version,
                base_data_dir=self._data_dir,
            )

            try:
                plugin = plugin_cls()
                await plugin.setup(plugin_ctx)
            except Exception as exc:
                record.status = PluginStatus.FAILED
                record.error = f"setup() failed: {exc}"
                failed_setup.add(namespace)
                logger.exception("Plugin '%s' failed during setup()", namespace)
                continue

            record.status = PluginStatus.LOADED
            self._loaded.append((plugin, plugin_ctx))
            logger.info("Loaded plugin '%s' v%s", namespace, ep.dist_version)

    async def shutdown(self) -> None:
        """Tear down loaded plugins in reverse initialization order."""
        for plugin, plugin_ctx in reversed(self._loaded):
            try:
                await plugin.teardown(plugin_ctx)
            except Exception:
                logger.exception(
                    "Plugin '%s' failed during teardown()",
                    plugin_ctx.namespace,
                )

        self._loaded.clear()
