---
name: pulsarity-plugin-dev
description: >-
  Build external plugins for Pulsarity using the public `pulsarity.api`
  interface. Use when authoring rulesets, hardware timing interfaces, custom
  database entity fields or system settings, RBAC permissions, localized
  strings, UI pages/controls, mDNS discovery, or async event callbacks.
---

# Pulsarity Plugin Development

Use this skill when building or reviewing external Pulsarity plugins. Detailed
guides for the installed `pulsarity` version are bundled directly inside the
package so they never drift from the runtime API.

## Discovering Exact APIs & Live Docs

Always consult the installed `pulsarity` CLI and package before writing code:

```bash
pulsarity --version
pulsarity skill check
pulsarity docs
pulsarity docs <topic>
pulsarity docs --all
```

If this skill was copied into a project, compare `metadata.pulsarity-version`
in its frontmatter against `pulsarity --version` (or run
`pulsarity skill check`). If they differ, refresh it with
`pulsarity skill install --force` or read `pulsarity skill show` before
proceeding.

`pulsarity.api` also ships with `py.typed` and full Google-style docstrings, so
type checkers (`ty`, `mypy`, `pyright`) and `pydoc pulsarity.api.<module>`
reflect the exact signatures for the installed version.

## Strict Public Boundary

-   **Import only from `pulsarity.api.*`.** Never import `pulsarity._core.*` or
    `pulsarity._native.*`; internal modules have no stability guarantee.
-   **Entry-point plugin contract (`pulsarity.api.plugin`):** External plugins
    are standard Python packages exposing a `PulsarityPlugin` subclass (with
    `__meta__ = PLUGIN_META`) under `[project.entry-points."pulsarity.plugins"]`
    whose entry-point name matches `PluginMeta.namespace`. Declare components
    on `PluginRegistry(PLUGIN_META)` (zero import-time side effects), then call
    `registry.apply()` inside `async def setup(self, ctx)` and
    `registry.unapply()` inside `async def teardown(self, ctx)`.
    Set `free_threaded=True` on `PluginMeta` (opt-in; default `False`) only
    when the plugin and all its dependencies are safe under GIL-disabled Python
    (`3.14t`/`3.15t`), and optionally declare `platforms` (`PluginPlatform`) and
    `gpus` (`GpuType`).
-   **Scaffolding & diagnostics CLI:**
    -   `pulsarity plugin new <namespace>` scaffolds a `pip`/`uv`-ready package
        with `pyproject.toml`, `py.typed`, `locales/en-us.json`, and tests.
    -   `pulsarity plugin check [target] [--json]` validates forbidden imports,
        import-time registry side effects, `PulsarityPlugin` contract,
        lifecycle, schemas, rulesets, timers, and `en-us` keys in an isolated
        context.
    -   `pulsarity plugin inspect` prints live server version, `EventID`s,
        `EntityTarget`s, default UI pages, and `SystemPerms` in JSON.
    -   `assert_valid_plugin` and `pulsarity_context.load_plugin(...)` test the
        plugin contract in `pytest`.

## Runtime & Free-Threaded Concurrency

Pulsarity targets Python 3.14–3.15, including free-threaded builds
(`3.14t`/`3.15t`), and runs live race timing on a single `asyncio` event loop:

-   **Never rely on the GIL:** Do not assume shared mutable dicts, lists, or
    module globals are thread-safe across worker threads. Keep shared mutable
    state on the event loop or protect it explicitly.
-   **Event callbacks must be `async def`:** Registering a synchronous function
    with `PluginRegistry.on_event` or `register_event_callback` raises
    `TypeError`.
-   **Never block the event loop:**
    -   Offload blocking I/O (serial ports, synchronous HTTP) with
        `await asyncio.to_thread(...)`.
    -   Offload CPU-bound work with
        `await pulsarity.api.utils.run_in_compute_pool(...)`.
-   **`CallbackPriority` tiers:** Reserve `CallbackPriority.CRITICAL` for fast
    local triggers (for example, start-gate GPIO or UDP). `CRITICAL` callbacks
    enforce a 1.0-second safety timeout before `CallbackPriority.NORMAL`
    callbacks run.
-   **`TimerEmitter` thread affinity:** All `TimerEmitter` methods (`emit_lap`,
    `emit_signal`, `set_connection_status`, `notify_nodes_changed`,
    `notify_settings_changed`) must run on the `asyncio` event-loop thread.
    Marshal calls from driver threads with `loop.call_soon_threadsafe(...)` or
    `pulsarity.api.utils.run_coroutine_from_thread(...)` (never call
    `.result()` on the returned `Future` from the event-loop thread).

## Schemas, Database, & Localization

-   **`@field_schema` (`pulsarity.api.fields`):** Subclass the subsystem's base
    (`RulesetCustomFields`, `TimerConfig`, `TimerSettings`, `NodeSettings`,
    `EntityFieldSchema`, or `SystemSettingsSchema`) and decorate with
    `@field_schema`. Resulting classes are frozen, slotted, keyword-only
    dataclasses.
-   **Required labels:** Every `*_field()` specifier requires `display_name_key`
    (`LocalizationKey`), and accepts optional `description_key` and
    `nullable=True` (paired with `T | None`).
-   **Localization (`pulsarity.api.localization`):** Register translations via
    `register_localizations(...)` or `register_localization_dir(...)`, which
    return a `LocalizationNamespace` handle (`l10n.key("...")`).
    -   Namespace and key names must be 1–64 characters matching `[a-z0-9_-]`.
    -   Every key in any secondary locale must also exist in `en-us`.
-   **Database schemas (`pulsarity.api.database`):**
    -   Prefer `@registry.entity_fields(EntityTarget.<TARGET>)` or
        `@registry.system_settings` on `PluginRegistry` (wraps `@field_schema`
        automatically), or call `register_entity_fields(..., schema=...)` /
        `register_system_settings(..., schema=...)` inside `setup()`.
    -   Attach `FieldOptions(...)` via `typing.Annotated` for `visibility`
        (`EDITABLE`, `READ_ONLY`, `HIDDEN`), `indexed`, `unique`, or RBAC
        overrides.
    -   Every field on persisted schemas must define a `default`. Setting
        `unique=True` requires `nullable=True` and `default=None`.
    -   Read and write asynchronously through `get_entity_field_store(...)` and
        `get_system_settings_store(...)`.

## Permissions & UI Hierarchy

-   **Permissions (`pulsarity.api.permissions`):** Use
    `PermissionNamespace("<namespace>")` to register `<namespace>:<name>` keys
    (max 64 chars; reserved core domains: `events`, `pilots`, `timers`,
    `race`, `users`, `system`). `allow_unauthenticated` defaults to `False`.
-   **UI layout (`pulsarity.api.ui`):** Pulsarity enforces a strict two-level
    hierarchy: `Page` or `AdminPage` -> `Section` -> `Group` / controls
    (`Markdown`, `Button`, `ValueField`, `SettingsBinding`, `SchemaBinding`).
    Nested `Section` or `Group` instances are rejected.
-   **Mounting:** Elements remain unregistered until mounted via
    `section.mount(page)` (sync, safe at import) or
    `await section.mount_async(page)` (hydrates bindings and dynamic choices).

## Topic Reference

Run `pulsarity docs <topic>` for complete examples and API details:

| Topic | Command | Covers |
| :--- | :--- | :--- |
| `database` | `pulsarity docs database` | `EntityFieldSchema`, `SystemSettingsSchema`, `FieldOptions`, stores |
| `events` | `pulsarity docs events` | `EventID`, `PluginRegistry.on_event`, `CallbackPriority`, timeouts |
| `fields` | `pulsarity docs fields` | `@field_schema`, `*_field()` specifiers, `ChoiceProvider` |
| `localization` | `pulsarity docs localization` | `LocalizationPack`, `register_localization_dir`, `en-us` rules |
| `mdns` | `pulsarity docs mdns` | `browse_services`, `discover_services`, `register_service` |
| `permissions` | `pulsarity docs permissions` | `PermissionNamespace`, `SystemPerms`, `implies` |
| `plugin` | `pulsarity docs plugin` | `PulsarityPlugin`, `PluginRegistry`, `PluginMeta`, `PluginContext` |
| `ruleset` | `pulsarity docs ruleset` | `RaceRuleset`, `SoloRuleset`, `SoloLapsManager`, metrics |
| `testing` | `pulsarity docs testing` | `pulsarity_context`, `RecordingTimerEmitter`, `RaceDriver`, contracts |
| `timing` | `pulsarity docs timing` | `TimerInterface`, `TimerEmitter`, `NodeFieldOptions`, actions |
| `ui` | `pulsarity docs ui` | `Page`, `AdminPage`, `Section`, `Group`, `SettingsBinding` |
| `utils` | `pulsarity docs utils` | `run_in_compute_pool`, `run_coroutine_from_thread`, `ValueSortedDict` |

## Testing Tips

-   Use `pulsarity.api.testing` (`pulsarity_context` pytest fixture or
    `plugin_test_context()`) for isolated registries without booting Granian or
    SQLite.
-   Validate plugins with `assert_valid_timer_interface(...)`,
    `assert_valid_ruleset(...)`, and `assert_valid_field_schema(...)`, and
    drive scenarios with `RecordingTimerEmitter`, `RaceDriver`, and
    `EventDispatcher`.
-   Test pure scoring, metric, and validation helpers directly without booting
    the server.
-   Verify `@field_schema` bounds, defaults, `nullable` behavior, and invalid
    inputs (including `bool` rejected for `int` fields).
-   In async tests, synchronize with `asyncio.Event` or `asyncio.Queue` rather
    than `asyncio.sleep`, and exercise thread-marshaling paths under
    free-threaded Python (`3.14t`/`3.15t`) when using driver threads.
