"""Public plugin contract, metadata validation, and runtime context."""

from __future__ import annotations

import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Final, final

from packaging.specifiers import InvalidSpecifier, SpecifierSet

from pulsarity._core.permission import CORE_PERMISSION_DOMAINS

if TYPE_CHECKING:
    from pathlib import Path

PLUGIN_ENTRY_POINT_GROUP: Final[str] = "pulsarity.plugins"
"""Entry-point group name used to discover external Pulsarity plugins."""

RESERVED_PLUGIN_NAMESPACES: Final[frozenset[str]] = CORE_PERMISSION_DOMAINS | frozenset(
    {"pulsarity", "core", "native", "plugins"}
)
"""Namespaces reserved by core Pulsarity subsystems and disallowed for plugins."""

_NAMESPACE_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9_-]{1,64}$")


def validate_plugin_namespace(namespace: str) -> str:
    """Validate an external plugin namespace identifier.

    Args:
        namespace: Candidate plugin namespace string.

    Returns:
        The validated namespace string.

    Raises:
        TypeError: If ``namespace`` is not a ``str``.
        ValueError: If ``namespace`` violates ``[a-z0-9_-]{1,64}`` or is
            reserved by Pulsarity core.
    """
    if not isinstance(namespace, str):
        msg = f"Plugin namespace must be a string, got {type(namespace).__name__}"
        raise TypeError(msg)

    if not _NAMESPACE_RE.fullmatch(namespace):
        msg = (
            f"Invalid plugin namespace {namespace!r}; must be 1-64 characters "
            "matching [a-z0-9_-]"
        )
        raise ValueError(msg)

    if namespace in RESERVED_PLUGIN_NAMESPACES:
        msg = f"Plugin namespace {namespace!r} is reserved by Pulsarity core"
        raise ValueError(msg)

    return namespace


def _validate_requires(namespace: str, requires: tuple[str, ...]) -> None:
    """Validate inter-plugin dependency namespaces for ``PluginMeta``."""
    if not isinstance(requires, tuple):
        msg = (
            "PluginMeta.requires must be a tuple of plugin namespaces, "
            f"got {type(requires).__name__}"
        )
        raise TypeError(msg)

    seen_deps: set[str] = set()

    for dep in requires:
        validate_plugin_namespace(dep)

        if dep == namespace:
            msg = f"Plugin {namespace!r} cannot depend on itself"
            raise ValueError(msg)

        if dep in seen_deps:
            msg = f"Plugin {namespace!r} declares duplicate dependency {dep!r}"
            raise ValueError(msg)

        seen_deps.add(dep)


def _validate_version_specifier(specifier: str) -> None:
    """Validate an optional PEP 440 version specifier string."""
    if not isinstance(specifier, str):
        msg = (
            "PluginMeta.pulsarity_version must be a string, "
            f"got {type(specifier).__name__}"
        )
        raise TypeError(msg)

    if specifier:
        try:
            SpecifierSet(specifier)
        except InvalidSpecifier as exc:
            msg = (
                "PluginMeta.pulsarity_version is not a valid PEP 440 "
                f"specifier: {specifier!r}"
            )
            raise ValueError(msg) from exc


@dataclass(frozen=True, slots=True, kw_only=True)
class PluginMeta:
    """Validated metadata descriptor declared by an external ``PulsarityPlugin``."""

    namespace: str
    """Unique plugin namespace (1-64 chars matching ``[a-z0-9_-]``)."""
    display_name: str
    """Human-readable plugin name displayed in CLI and UI views."""
    description: str = ""
    """Short summary of what the plugin provides."""
    author: str = ""
    """Plugin author or maintainer name."""
    homepage: str = ""
    """Optional repository or documentation URL."""
    requires: tuple[str, ...] = ()
    """Optional plugin namespaces that must load before this plugin."""
    pulsarity_version: str = ""
    """Optional PEP 440 version specifier (e.g. ``'>=0.1.0,<1.0.0'``)."""

    def __post_init__(self) -> None:
        """Validate metadata fields on construction."""
        validate_plugin_namespace(self.namespace)

        if not isinstance(self.display_name, str):
            msg = (
                "PluginMeta.display_name must be a string, "
                f"got {type(self.display_name).__name__}"
            )
            raise TypeError(msg)

        if not self.display_name.strip():
            msg = "PluginMeta.display_name must be a non-empty string"
            raise ValueError(msg)

        for field_name in ("description", "author", "homepage"):
            value = getattr(self, field_name)

            if not isinstance(value, str):
                msg = (
                    f"PluginMeta.{field_name} must be a string, "
                    f"got {type(value).__name__}"
                )
                raise TypeError(msg)

        _validate_requires(self.namespace, self.requires)
        _validate_version_specifier(self.pulsarity_version)


@final
class PluginContext:
    """Runtime context injected into ``PulsarityPlugin.setup`` and ``teardown``."""

    __slots__ = (
        "_base_data_dir",
        "_data_dir",
        "_logger",
        "_meta",
        "_version",
    )

    def __init__(
        self,
        *,
        meta: PluginMeta,
        version: str,
        base_data_dir: Path,
    ) -> None:
        """Initialize a plugin runtime context.

        Args:
            meta: Validated plugin metadata descriptor.
            version: Installed distribution version string.
            base_data_dir: Root directory containing per-plugin data folders.
        """
        self._meta = meta
        """Validated plugin metadata descriptor."""
        self._version = version
        """Installed distribution version string."""
        self._base_data_dir = base_data_dir
        """Root directory under which this plugin's isolated directory resides."""
        self._data_dir: Path | None = None
        """Cached resolved per-plugin data directory, created lazily on access."""
        self._logger = logging.getLogger(f"pulsarity.plugins.{meta.namespace}")
        """Namespaced logger for this plugin."""

    @property
    def namespace(self) -> str:
        """Return the plugin's unique namespace."""
        return self._meta.namespace

    @property
    def meta(self) -> PluginMeta:
        """Return the plugin's validated ``PluginMeta`` descriptor."""
        return self._meta

    @property
    def version(self) -> str:
        """Return the installed plugin distribution version string."""
        return self._version

    @property
    def logger(self) -> logging.Logger:
        """Return a logger scoped to ``pulsarity.plugins.<namespace>``."""
        return self._logger

    @property
    def data_dir(self) -> Path:
        """Return this plugin's isolated data directory, creating it on first access.

        Returns:
            Resolved ``Path`` inside the configured plugin data root.
        """
        if self._data_dir is None:
            base_root = self._base_data_dir.resolve()
            plugin_dir = (base_root / self._meta.namespace).resolve()

            if not plugin_dir.is_relative_to(base_root) or plugin_dir == base_root:
                msg = (
                    f"Plugin data directory {plugin_dir} escapes base root {base_root}"
                )
                raise ValueError(msg)

            plugin_dir.mkdir(parents=True, exist_ok=True)
            self._data_dir = plugin_dir

        return self._data_dir


class PulsarityPlugin(ABC):
    """Base class for external Pulsarity plugins loaded via entry points."""

    __meta__: ClassVar[PluginMeta]
    """Static metadata descriptor for this plugin."""

    @abstractmethod
    async def setup(self, ctx: PluginContext) -> None:
        """Register plugin components and initialize state before server start.

        Runs during server startup prior to permission syncing, UI binding
        hydration, and timer restoration.

        Args:
            ctx: Runtime context providing metadata, logger, and ``data_dir``.
        """

    async def teardown(self, ctx: PluginContext) -> None:
        """Clean up plugin resources during graceful server shutdown.

        Called in reverse load order after ``ServerShutdown`` events fire.

        Args:
            ctx: Runtime context for this plugin.
        """
        _ = ctx
