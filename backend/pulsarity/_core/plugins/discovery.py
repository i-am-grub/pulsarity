"""Pure plugin entry-point discovery, version compatibility, and load ordering."""

from __future__ import annotations

import heapq
import importlib.metadata
import sys
from dataclasses import dataclass
from enum import StrEnum, unique
from typing import TYPE_CHECKING, Any

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from pulsarity._core.plugins.contract import (
    PLUGIN_ENTRY_POINT_GROUP,
    PluginPlatform,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from pulsarity._core.plugins.contract import PluginMeta


@unique
class PluginStatus(StrEnum):
    """Lifecycle status of a discovered external plugin."""

    DISCOVERED = "discovered"
    """Entry point was discovered but has not yet been loaded."""
    LOADED = "loaded"
    """Plugin passed validation and completed ``setup()`` successfully."""
    DISABLED = "disabled"
    """Plugin is disabled in ``system.db`` and was not imported."""
    INCOMPATIBLE = "incompatible"
    """Plugin's ``pulsarity_version`` specifier rejected the running version."""
    FAILED = "failed"
    """Plugin failed validation, import, dependency resolution, or ``setup()``."""


@dataclass(frozen=True, slots=True, kw_only=True)
class DiscoveredEntryPoint:
    """Normalized ``importlib.metadata`` entry-point record."""

    namespace: str
    """Entry-point name, expected to match ``PluginMeta.namespace``."""
    value: str
    """Entry-point ``module:attr`` target string."""
    dist_name: str
    """Distribution package name providing this entry point."""
    dist_version: str
    """Distribution version string (or ``'0.0.0'`` when unavailable)."""
    loader: Callable[[], Any]
    """Zero-argument callable that imports and returns the entry-point object."""


@dataclass(slots=True, kw_only=True)
class PluginRecord:
    """Runtime inspection record for a discovered external plugin."""

    namespace: str
    """Entry-point namespace."""
    dist_name: str
    """Distribution package name."""
    dist_version: str
    """Distribution version string."""
    entry_point_value: str
    """Entry-point ``module:attr`` target string."""
    status: PluginStatus = PluginStatus.DISCOVERED
    """Current lifecycle status."""
    enabled: bool = True
    """Persisted enabled flag from ``system.db``."""
    meta: PluginMeta | None = None
    """Loaded ``PluginMeta`` when available."""
    error: str | None = None
    """Failure or incompatibility reason when ``status`` is not ``LOADED``."""


def discover_entry_points(
    group: str = PLUGIN_ENTRY_POINT_GROUP,
) -> tuple[DiscoveredEntryPoint, ...]:
    """Discover external plugin entry points sorted deterministically.

    Args:
        group: Entry-point group name to query.

    Returns:
        Sorted tuple of ``DiscoveredEntryPoint`` records.
    """
    raw_eps = sorted(
        importlib.metadata.entry_points(group=group),
        key=lambda ep: (ep.name, ep.value),
    )
    discovered: list[DiscoveredEntryPoint] = []

    for ep in raw_eps:
        dist = ep.dist
        dist_name = dist.name if dist is not None else ""
        dist_version = dist.version if dist is not None else "0.0.0"
        discovered.append(
            DiscoveredEntryPoint(
                namespace=ep.name,
                value=ep.value,
                dist_name=dist_name,
                dist_version=dist_version,
                loader=ep.load,
            )
        )

    return tuple(discovered)


def check_pulsarity_compatibility(
    specifier: str,
    current_version: str,
) -> tuple[bool, str | None]:
    """Check whether ``current_version`` satisfies a PEP 440 specifier.

    Prerelease and dev builds (such as ``versioningit`` dev versions) are
    matched against standard release bounds so local development builds remain
    compatible with ranges like ``>=0.1.0,<1.0.0``.

    Args:
        specifier: PEP 440 specifier string, or empty string for no constraint.
        current_version: Running Pulsarity version string.

    Returns:
        ``(True, None)`` if compatible, otherwise ``(False, reason)``.
    """
    if not specifier:
        return True, None

    try:
        spec = SpecifierSet(specifier)
    except InvalidSpecifier as exc:
        return False, f"Invalid pulsarity_version specifier {specifier!r}: {exc}"

    try:
        parsed = Version(current_version)
    except InvalidVersion as exc:
        return False, f"Invalid Pulsarity version {current_version!r}: {exc}"

    allow_prereleases = parsed.is_prerelease or parsed.is_devrelease

    if not spec.contains(parsed, prereleases=allow_prereleases):
        return (
            False,
            f"Requires Pulsarity {specifier}, but running {current_version}",
        )

    return True, None


def normalize_platform(sys_platform: str) -> PluginPlatform | None:
    """Map ``sys.platform`` to a ``PluginPlatform`` member, or ``None`` if unknown."""
    if sys_platform.startswith("linux"):
        return PluginPlatform.LINUX

    if sys_platform == "darwin":
        return PluginPlatform.MACOS

    if sys_platform in {"win32", "cygwin"}:
        return PluginPlatform.WINDOWS

    return None


def is_gil_enabled() -> bool:
    """Return ``True`` when the running Python interpreter has the GIL enabled."""
    checker = getattr(sys, "_is_gil_enabled", None)
    return True if checker is None else bool(checker())


def check_runtime_compatibility(
    meta: PluginMeta,
    *,
    pulsarity_version: str,
    gil_enabled: bool,
    current_platform: PluginPlatform | None,
) -> tuple[bool, str | None]:
    """Check Pulsarity version, free-threading, and OS platform compatibility.

    Args:
        meta: Plugin metadata descriptor.
        pulsarity_version: Running Pulsarity version string.
        gil_enabled: Whether the Python GIL is enabled.
        current_platform: Normalized current OS platform.

    Returns:
        ``(True, None)`` if compatible, otherwise ``(False, reason)``.
    """
    ver_ok, ver_reason = check_pulsarity_compatibility(
        meta.pulsarity_version,
        pulsarity_version,
    )

    if not ver_ok:
        return False, ver_reason

    if not gil_enabled and not meta.free_threaded:
        return (
            False,
            "Plugin does not declare free_threaded=True for GIL-disabled Python",
        )

    if meta.platforms and current_platform not in meta.platforms:
        allowed = ", ".join(p.value for p in meta.platforms)
        actual = current_platform.value if current_platform is not None else "unknown"
        return False, f"Requires platform {allowed}, but running on {actual}"

    return True, None


def _build_dependency_graph(
    metas: Mapping[str, PluginMeta],
) -> tuple[dict[str, list[str]], dict[str, int], dict[str, str]]:
    """Build adjacency/in-degree maps and propagate missing-dependency failures."""
    errors: dict[str, str] = {}
    dependents: dict[str, list[str]] = {ns: [] for ns in metas}
    in_degree: dict[str, int] = dict.fromkeys(metas, 0)
    failed_queue: list[str] = []

    for ns, meta in metas.items():
        missing = [dep for dep in meta.requires if dep not in metas]

        if missing:
            errors[ns] = f"Missing required plugin(s): {', '.join(missing)}"
            failed_queue.append(ns)

    for ns, meta in metas.items():
        if ns in errors:
            continue

        for dep in meta.requires:
            dependents[dep].append(ns)
            in_degree[ns] += 1

    while failed_queue:
        failed_ns = failed_queue.pop(0)

        for dep_ns in dependents[failed_ns]:
            if dep_ns not in errors:
                errors[dep_ns] = f"Required plugin {failed_ns!r} is unavailable"
                failed_queue.append(dep_ns)

    return dependents, in_degree, errors


def resolve_load_order(
    metas: Mapping[str, PluginMeta],
) -> tuple[tuple[str, ...], dict[str, str]]:
    """Compute a deterministic topological load order for candidate plugins.

    Uses Kahn's algorithm with a min-heap so independent plugins load in
    alphabetical order. Missing dependencies propagate failure transitively to
    downstream dependents, and dependency cycles are reported cleanly.

    Args:
        metas: Mapping of candidate plugin ``namespace`` to ``PluginMeta``.

    Returns:
        A ``(load_order, errors)`` tuple where ``load_order`` lists namespaces
        safe to initialize in order, and ``errors`` maps failed namespaces to
        human-readable error reasons.
    """
    dependents, in_degree, errors = _build_dependency_graph(metas)
    ready_heap: list[str] = [
        ns for ns, deg in in_degree.items() if ns not in errors and deg == 0
    ]
    heapq.heapify(ready_heap)
    order: list[str] = []

    while ready_heap:
        current = heapq.heappop(ready_heap)
        order.append(current)

        for nxt in dependents[current]:
            in_degree[nxt] -= 1

            if in_degree[nxt] == 0:
                heapq.heappush(ready_heap, nxt)

    for ns in sorted(metas):
        if ns not in errors and in_degree[ns] > 0:
            errors[ns] = "Circular plugin dependency detected"

    return tuple(order), errors
