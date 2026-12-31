# Localization & Plugin Translations

`backend/pulsarity/_core/localization.py` manages runtime registration,
validation, merging, and caching of plugin localization packs alongside the
standalone `pulsarity-localization` workspace package (`localization/`).
External plugins register translations and build typed keys through
`pulsarity.api.localization`, while built-in `_native/` rulesets and timers
reference core keys shipped in `pulsarity-localization`.

```mermaid
flowchart LR
    CorePacks["Core Packs (pulsarity-localization / locals/*.json)"]
    Plugins["External Plugins (pulsarity.api.localization)"]
    Native["Built-in _native/ Rulesets & Timers"]

    subgraph L10n["Localization Subsystem (_core/localization.py)"]
        API["Registration API (register_localizations / register_localization_dir)"]
        Types["Typed Handles (LocalizationPack, LocalizationNamespace, LocalizationKey)"]
        Registry["LocalizationRegistry (ctx.localization_registry, RLock)"]
        Cache["Per-Locale Merged Cache (_cache)"]
    end

    Meta["RulesetMeta & TimerMeta (display_name_key, description_key)"]
    Startup["Startup Check (_warn_missing_localization_keys)"]
    UIBind["Timer UI Bindings (resolve_default_message)"]
    REST["REST Routes (/localization-pack/{key}, /rulesets, /timers)"]
    Frontend["Vue I18n Frontend (useLocalizedMessage, en-us fallback)"]

    Plugins -->|"LocalizationPack or locals/ dir"| API
    API -->|"validates & stores under namespace:key"| Registry
    API -->|"returns handle"| Types
    Types -->|"l10n.key('...')"| Meta
    Native -->|"LocalizationKey('core_key')"| Meta
    CorePacks -->|"load_language_pack_async / sync"| Registry
    Registry <-->|"merges core + plugin maps & invalidates on write"| Cache
    Meta -->|"validated at registration"| Startup
    Registry -->|"has_default_message()"| Startup
    Registry -->|"en-us label fallback"| UIBind
    Cache -->|"http_pb2.LocalizationData"| REST
    Meta -->|"qualified key strings"| REST
    REST -->|"Protobuf HTTP payloads"| Frontend
```

## Module Layout & Boundaries

| Module / Type | Scope | Responsibility |
| :--- | :--- | :--- |
| `localization/` (`pulsarity_localization`) | Workspace package | Ships built-in `<locale>.json` packs (`en-us.json` default/fallback) and sync/async loaders (`load_language_pack_sync`, `load_language_pack_async`, `get_language_packs`) |
| `_core/localization.py` (`LocalizationRegistry`, `LocalizationPack`, `LocalizationNamespace`, `LocalizationKey`) | Internal | Thread-safe runtime registry (`ctx.localization_registry`), validation helpers, server-side core + plugin merging, and per-locale cache management |
| `pulsarity.api.localization` | Public | Re-exports `LocalizationKey`, `LocalizationNamespace`, `LocalizationPack`, `register_localizations`, and `register_localization_dir` for plugins |
| `_core/webserver/routes/auth.py` (`get_localization_pack`, `get_server_info`) | Internal | Exposes `GET /api/server-info` (`language_packs` from core) and `GET /api/localization-pack/{key}` (merged `http_pb2.LocalizationData` or `204`) |
| `_core/webserver/application.py` (`_warn_missing_localization_keys`) | Internal | Logs startup warnings for registered rulesets or timers whose `display_name_key` or `description_key` is absent from `en-us` |

## Key & Validation Contracts

-   **Identifiers (`[a-z0-9_-]{1,64}`):** Both plugin `namespace` and local
    keys forbid dots (`.`), colons (`:`), uppercase letters, and whitespace so
    Vue I18n never splits flat keys as nested object paths.
-   **Typed key references:**
    -   `LocalizationKey(key, namespace=None)` validates both fields on
        construction and exposes `.qualified` (`"key"` for core keys,
        `"namespace:key"` for plugin keys).
    -   `LocalizationNamespace(namespace)` is returned by
        `register_localizations(...)` and `register_localization_dir(...)`,
        providing `.key(key) -> LocalizationKey`.
    -   `RulesetMeta` and `TimerMeta` require `LocalizationKey` for
        `display_name_key` and `LocalizationKey | None` for `description_key`,
        raising `TypeError` during registration if raw strings are supplied.
-   **Locale normalization:** Locale keyword arguments passed to
    `register_localizations` and JSON filenames loaded by
    `register_localization_dir` are normalized via
    `locale.lower().replace("_", "-")` (for example, `es_es` becomes
    `"es-es"`).
-   **Required `en-us` fallback & atomicity:**
    -   Every key in any secondary locale must also exist in `en-us` for the
        same `(namespace, section)` (`messages` or `pluralization`).
    -   Duplicate `(namespace, locale, section, key)` registrations raise
        `ValueError`.
    -   All checks run under `self._lock` (`threading.RLock`) before mutating
        registry maps so failed calls leave zero partial state.

## Merging, Caching & Delivery

1.  **Server-side merge:** `ctx.localization_registry.get_pack_async(locale)`
    loads the core pack from `pulsarity_localization` and merges plugin
    `messages` and `pluralization` maps for `locale` onto fresh copies of the
    core dicts. If no core pack exists for `locale`, it returns `None` and the
    route responds with `204 No Content`.
2.  **Registry-managed cache:** Merged packs are cached in
    `LocalizationRegistry._cache` per locale under `threading.RLock` (safe for
    free-threaded Python `3.14t`/`3.15t`) and cleared on every successful
    registration or `clear()` call.
3.  **Metadata serialization:** `GET /api/rulesets`, `GET /api/timers/registered`,
    and `GET /api/timers` serialize `.qualified` key strings in
    `display_name_key` / `description_key` fields of `http.proto`. The frontend
    resolves them via `useLocalizedMessage()` against both the active locale
    and `"en-us"`, falling back to `uid` for missing display names and hiding
    missing descriptions.
4.  **Internal default lookups:** `resolve_default_message(key, fallback=...)`
    resolves `en-us` strings synchronously for backend-projected labels (such
    as `TimerUIBinding` depth-0 section headers).

## See also

-   [Plugin Localization Guide](../../plugin_dev/localization.md)
-   [REST API & Protobuf Mapping](rest_api.md)
-   [Race Management & Rulesets](race.md)
-   [Timing Interfaces](timing.md)
