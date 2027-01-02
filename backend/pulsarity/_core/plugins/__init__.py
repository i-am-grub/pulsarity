"""Internal external-plugin discovery, contract, and lifecycle subsystem."""

from pulsarity._core.plugins.contract import (
    PLUGIN_ENTRY_POINT_GROUP,
    RESERVED_PLUGIN_NAMESPACES,
    GpuType,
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
    check_pulsarity_compatibility,
    check_runtime_compatibility,
    discover_entry_points,
    is_gil_enabled,
    normalize_platform,
    resolve_load_order,
)
from pulsarity._core.plugins.manager import PluginManager
from pulsarity._core.plugins.registry import PluginRegistry

__all__ = (
    "PLUGIN_ENTRY_POINT_GROUP",
    "RESERVED_PLUGIN_NAMESPACES",
    "DiscoveredEntryPoint",
    "GpuType",
    "PluginContext",
    "PluginManager",
    "PluginMeta",
    "PluginPlatform",
    "PluginRecord",
    "PluginRegistry",
    "PluginStatus",
    "PulsarityPlugin",
    "check_pulsarity_compatibility",
    "check_runtime_compatibility",
    "discover_entry_points",
    "is_gil_enabled",
    "normalize_platform",
    "resolve_load_order",
    "validate_plugin_namespace",
)
