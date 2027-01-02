"""Internal external-plugin discovery, contract, and lifecycle subsystem."""

from pulsarity._core.plugins.contract import (
    PLUGIN_ENTRY_POINT_GROUP,
    RESERVED_PLUGIN_NAMESPACES,
    PluginContext,
    PluginMeta,
    PulsarityPlugin,
    validate_plugin_namespace,
)
from pulsarity._core.plugins.discovery import (
    DiscoveredEntryPoint,
    PluginRecord,
    PluginStatus,
    check_pulsarity_compatibility,
    discover_entry_points,
    resolve_load_order,
)
from pulsarity._core.plugins.manager import PluginManager
from pulsarity._core.plugins.registry import PluginRegistry

__all__ = (
    "PLUGIN_ENTRY_POINT_GROUP",
    "RESERVED_PLUGIN_NAMESPACES",
    "DiscoveredEntryPoint",
    "PluginContext",
    "PluginManager",
    "PluginMeta",
    "PluginRecord",
    "PluginRegistry",
    "PluginStatus",
    "PulsarityPlugin",
    "check_pulsarity_compatibility",
    "discover_entry_points",
    "resolve_load_order",
    "validate_plugin_namespace",
)
