"""External plugin lifecycle contract and metadata descriptors.

Implement ``PulsarityPlugin`` with a ``PluginMeta`` class attribute and expose
your plugin class via a ``pulsarity.plugins`` entry point in ``pyproject.toml``.

Invariants:
    - ``PluginMeta.namespace`` must match the entry-point name in
      ``[project.entry-points."pulsarity.plugins"]`` and must be 1-64
      characters matching ``[a-z0-9_-]`` (excluding reserved core namespaces).
    - ``setup(ctx)`` runs during server startup before permission syncing, UI
      hydration, and timer restoration.
    - ``teardown(ctx)`` runs during graceful shutdown in reverse load order.
    - ``ctx.data_dir`` resolves to an isolated per-plugin directory created
      lazily on first access.

Example:
    ```python
    from pulsarity.api.plugin import (
        PluginContext,
        PluginMeta,
        PluginRegistry,
        PulsarityPlugin,
    )

    PLUGIN_META = PluginMeta(
        namespace="my_plugin",
        display_name="My Plugin",
        description="Example Pulsarity plugin.",
    )
    registry = PluginRegistry(PLUGIN_META)


    class MyPlugin(PulsarityPlugin):
        __meta__ = PLUGIN_META

        async def setup(self, ctx: PluginContext) -> None:
            registry.apply()
            ctx.logger.info("Initialized %s v%s", ctx.namespace, ctx.version)

        async def teardown(self, ctx: PluginContext) -> None:
            registry.unapply()
            ctx.logger.info("Shutting down %s", ctx.namespace)
    ```

Documentation:
    Run ``pulsarity docs plugin`` for the full guide.
"""

from pulsarity._core.plugins.contract import (
    PLUGIN_ENTRY_POINT_GROUP,
    GpuType,
    PluginContext,
    PluginMeta,
    PluginPlatform,
    PulsarityPlugin,
)
from pulsarity._core.plugins.registry import PluginRegistry

__all__ = (
    "PLUGIN_ENTRY_POINT_GROUP",
    "GpuType",
    "PluginContext",
    "PluginMeta",
    "PluginPlatform",
    "PluginRegistry",
    "PulsarityPlugin",
)
