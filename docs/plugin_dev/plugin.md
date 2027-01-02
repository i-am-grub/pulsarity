# External Plugins & Lifecycle

External Pulsarity plugins are standard Python distributions that expose a
{py:class}`~pulsarity.api.plugin.PulsarityPlugin` subclass through the
`pulsarity.plugins` entry-point group. See {py:mod}`pulsarity.api.plugin` for
the full API reference.

## Quickstart with `pulsarity plugin new`

Scaffold a ready-to-install plugin package (configured for standard `pip` as
well as `uv`):

```bash
pulsarity plugin new my_plugin
cd my_plugin
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
pulsarity plugin check .
```

## Package Layout & `pyproject.toml`

Every external plugin declares its entry point under
`[project.entry-points."pulsarity.plugins"]`:

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "pulsarity-my-plugin"
version = "0.1.0"
description = "Example plugin for Pulsarity."
requires-python = ">=3.14,<3.16"
dependencies = ["pulsarity"]

[project.entry-points."pulsarity.plugins"]
my_plugin = "my_plugin.plugin:MyPlugin"

[tool.pulsarity]
namespace = "my_plugin"
display_name = "My Plugin"
free-threaded = true
platforms = ["linux", "macos"]
gpus = ["cuda"]
```

-   **Entry-point name = `namespace`:** The entry-point key must match
    `PluginMeta.namespace` (1–64 characters matching `[a-z0-9_-]`) and must not
    use a reserved core namespace (`events`, `pilots`, `timers`, `race`,
    `users`, `system`, `pulsarity`, `core`, `native`, `plugins`).
-   **Static `[tool.pulsarity]` metadata:** Including `[tool.pulsarity]` lets
    external tools and future community registries filter compatibility
    (`free-threaded`, `platforms`, `gpus`, `pulsarity-version`) before
    installing or executing Python code. `free_threaded` is opt-in (`False` by
    default), so GIL-disabled (`3.14t`/`3.15t`) servers require
    `free_threaded=True` to load a plugin.
-   **Direct GitHub installs:** Because plugins are standard Python packages,
    users can install them directly from PyPI or a GitHub repository via
    `pip install git+https://github.com/<org>/<repo>.git` without needing a PyPI
    account.

## `PulsarityPlugin`, `PluginRegistry`, and `PluginContext`

Declare plugin components on a namespace-scoped
{py:class}`~pulsarity.api.plugin.PluginRegistry` at module level (with zero
import-time side effects), then call `registry.apply()` explicitly inside
`setup()` and `registry.unapply()` inside `teardown()`:

```python
from pathlib import Path

from pulsarity.api.database import SystemSettingsSchema
from pulsarity.api.events import EventID
from pulsarity.api.fields import bool_field
from pulsarity.api.plugin import (
    PluginContext,
    PluginMeta,
    PluginRegistry,
    PulsarityPlugin,
)

PLUGIN_META = PluginMeta(
    namespace="my_plugin",
    display_name="My Plugin",
    description="Adds custom race features.",
    pulsarity_version=">=0.1.0,<1.0.0",
)

registry = PluginRegistry(PLUGIN_META)
registry.localization_dir(Path(__file__).parent / "locales")


@registry.system_settings
class MySettings(SystemSettingsSchema):
    enabled: bool = bool_field(
        default=True,
        display_name_key=registry.l10n.key("enabled"),
    )


@registry.on_event(EventID.EVENT_RACE_START)
async def on_race_start(data: dict[str, object]) -> None:
    _ = data


class MyPlugin(PulsarityPlugin):
    __meta__ = PLUGIN_META

    async def setup(self, ctx: PluginContext) -> None:
        registry.apply()
        (ctx.data_dir / "state.json").write_text("{}", encoding="utf-8")
        ctx.logger.info("Loaded %s v%s", ctx.namespace, ctx.version)

    async def teardown(self, ctx: PluginContext) -> None:
        registry.unapply()
        ctx.logger.info("Unloaded %s", ctx.namespace)
```

-   **`@registry.system_settings` / `@registry.entity_fields(target)`:**
    Automatically wrap `@field_schema` so you do not need to stack both
    decorators.
-   **`ctx.data_dir`:** Isolated per-plugin directory under
    `plugins_data/<namespace>/` (configurable via `plugins.data_dir` in
    `config.json`). Created lazily on first access and preserved across plugin
    disables or uninstalls.
-   **`ctx.logger`:** Pre-configured logger named
    `pulsarity.plugins.<namespace>`.
-   **`ctx.version`:** Installed package version from distribution metadata.

## Lifecycle Order, Dependencies, & Failure Isolation

1.  **Discovery & DB state sync:** On startup, Pulsarity discovers
    `pulsarity.plugins` entry points and syncs `PluginState` rows in
    `system.db` (new plugins default to enabled). Disabled plugins are marked
    `DISABLED` without importing their modules.
2.  **Compatibility & topological ordering:** Enabled plugins are checked against
    `PluginMeta.pulsarity_version` (using PEP 440 specifiers) and sorted
    topologically by `PluginMeta.requires` (alphabetically for independent
    plugins).
3.  **`setup(ctx)` before core hydration:** Plugins run `await plugin.setup(ctx)`
    before `sync_permissions()`, UI binding hydration, and timer restoration, so
    registered permissions, localizations, schemas, rulesets, and timers are
    immediately active.
4.  **Failure isolation:** Import errors, contract violations, version
    mismatches, dependency cycles, or exceptions in `setup()` isolate the
    failing plugin (and any plugins in `requires` that depend on it) without
    preventing the server or other plugins from starting.
5.  **Shutdown:** `await plugin.teardown(ctx)` runs in reverse load order after
    `ServerShutdown` events fire.

## CLI Validation, Inspection, & Safe Mode

-   `pulsarity plugin list`: List discovered entry points and compatibility.
-   `pulsarity plugin check [target] [--json]`: Boot an isolated test context,
    check for forbidden `pulsarity._core` / `pulsarity._native` imports and
    import-time global registry side effects, run `setup()` / `teardown()`, and
    validate all registered schemas, rulesets, timers, permissions, and `en-us`
    localization keys.
-   `pulsarity plugin inspect [--format json|text]`: Print live server version,
    `EventID`s, `EntityTarget`s, default UI page names, and built-in
    permissions.
-   `pulsarity --no-plugins`: Start the server in safe mode without loading any
    external plugins.

## Testing Plugins

Use {py:func}`~pulsarity.api.testing.assert_valid_plugin` and
`pulsarity_context.load_plugin(...)` in `pytest`:

```python
from pulsarity.api.testing import PluginTestContext, assert_valid_plugin


def test_contract() -> None:
    assert_valid_plugin(MyPlugin)


async def test_lifecycle(pulsarity_context: PluginTestContext) -> None:
    async with pulsarity_context.load_plugin(MyPlugin) as (plugin, plugin_ctx):
        assert plugin_ctx.namespace == "my_plugin"
```
