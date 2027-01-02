# Backend Architecture

The Pulsarity backend lives under `backend/pulsarity/` with internal subsystems
in `_core/`, built-in extensions in `_native/`, and the public plugin boundary
in `api/`. Click any solid-bordered block in the diagram below to jump to its
reference section.

```mermaid
flowchart LR
    REST["REST API (webserver/routes/)"]
    WS["Event WebSockets (webserver/websockets.py)"]
    Events["Event Broker & Registry (events/)"]
    Race["Race Manager, State & Rulesets (race/)"]
    DB[("Database & ORM (database/)")]
    TimerIF["Timer Interface (timing_interface/)"]
    Fields["Typed Field Schemas (fields/)"]
    L10n["Localization Registry (_core/localization.py)"]
    UIElements["UI Elements & Projection (user_interface/)"]
    PluginAPI["Plugin API (pulsarity.api)"]
    Plugins["Built-in & External Plugins"]

    REST -->|"auth & entity queries"| DB
    REST -->|"merged packs"| L10n
    REST -->|"pages & element snapshots"| UIElements
    WS <-->|"inbound dispatch & outbound push"| Events
    Events <-->|"race commands & Race* events"| Race
    Events <-->|"entity mutations & change events"| DB
    Events -->|"timer config & commands"| TimerIF
    Events <-->|"UI updates & broadcasts"| UIElements
    Race -->|"RaceFormat, Lap & SignalHistory"| DB
    TimerIF -->|"lap & signal records"| Race
    Race -->|"ruleset schemas"| Fields
    TimerIF -->|"config & settings schemas"| Fields
    Race -->|"display & description keys"| L10n
    TimerIF -->|"display & description keys"| L10n
    Fields -->|"FieldSpec projection & validation"| UIElements
    PluginAPI <-->|"event callbacks"| Events
    PluginAPI -->|"field schemas"| Fields
    PluginAPI -->|"translations & keys"| L10n
    PluginAPI -->|"rulesets"| Race
    PluginAPI -->|"timers"| TimerIF
    Plugins -->|"imports"| PluginAPI

    click REST "rest_api.html" "REST API & Protobuf Handler Mapping"
    click WS "websockets.html" "Event WebSockets & Protobuf Dispatch"
    click Events "websockets.html#architecture-message-flow" "Event Broker & Dispatch"
    click Race "race.html" "Race Management, State Machine & Rulesets"
    click DB "database.html" "Database Schema & ORM Entities"
    click TimerIF "timing.html" "Timer Interface & Manager"
    click Fields "fields.html" "Typed Field Schemas"
    click L10n "localization.html" "Localization & Plugin Translations"
    click UIElements "ui_elements.html" "UI Elements & Schema Projection"
    click PluginAPI "../../plugin_dev/index.html" "Plugin Development API"

    classDef linked stroke-width:2px
    classDef unlinked stroke-dasharray: 5 5
    class REST,WS,Events,Race,DB,TimerIF,Fields,L10n,UIElements,PluginAPI linked
    class Plugins unlinked
```

> [!NOTE]
> Solid-bordered blocks link to their reference sections below (and to the
> Plugin API docs); dashed blocks represent subsystems without a dedicated
> reference page yet.

## Subsystems

-   **REST API (`webserver/routes/`):** Starlette HTTP routes mounted at `/api`
    with session/RBAC middleware and `@endpoint` Protobuf request/response
    mapping.
-   **Event WebSockets & Broker (`webserver/websockets.py`, `events/`):**
    Binary Protobuf WebSockets (`/api/ws/simplex` and `/api/ws/duplex`),
    inbound client command dispatch across backend subsystems (race state,
    database entities, timer interfaces, and UI configuration), and
    priority-queued `EventBroker` broadcasts and plugin callbacks.
-   **Race Management & Rulesets (`race/`):** Race finite state machine, active
    `RaceRuleset` scoring, lap/signal ingestion, metric helpers, and result
    persistence.
-   **Database & ORM (`database/`):** Tortoise ORM models partitioned into
    `system` (auth/RBAC) and `event` (race hierarchy, telemetry, and EAV
    attributes).
-   **Timer Interface (`timing_interface/`):** `asyncio`-native
    `TimerInterface` protocol and `TimerInterfaceManager` lifecycle/indexing
    feeding `RaceManager`.
-   **Typed Field Schemas (`fields/`):** Required intermediate schema
    and validation layer ([Typed Field Schemas](fields.md)) providing
    `@field_schema`, typed `*_field()` specifiers, static and dynamic choice
    resolution, and shared validation between domain subsystems and
    `user_interface/`.
-   **Localization & Plugin Translations (`localization.py`):** [Localization &
    Plugin Translations](localization.md) managing `LocalizationRegistry`
    (`ctx.localization_registry`), typed `LocalizationKey` /
    `LocalizationNamespace` handles, server-side merging with
    `pulsarity-localization`, and per-locale caching.
-   **UI Elements & Projection (`user_interface/`):** [UI Elements & Schema
    Projection](ui_elements.md) managing `UIRegistry` (`ctx.ui_registry`),
    `UIPage`, `UIElementTree`, validated `UIValueField`/`UIButtonField`
    controls, and `@field_schema` projections (`LiveSchemaBinding` and
    `SchemaFormProjection`).
-   **mDNS Discovery & Self-Signed TLS (`mdns.py`, `utils/crypto.py`):**
    [mDNS Discovery & Self-Signed TLS](mdns.md) managing `MdnsManager`
    (`ctx.mdns_manager`) for `_pulsarity._tcp.local.` / `_http(s)._tcp.local.`
    advertisement, device browsing, and local CA + short-lived TLS cert
    generation.
-   **Plugin Manager (`plugins/`):**
    [Plugin Manager & Installation](plugin_manager.md) managing
    `PluginManager` (`ctx.plugin_manager`) for `pulsarity.plugins` entry-point
    discovery, `PluginState` persistence, topological dependency loading,
    isolated per-plugin `data_dir`s, and planned online registry updates.
-   **Plugin API (`pulsarity.api`):** Stable public interface used by built-in
    `_native/` modules and external community plugins (`database`, `events`,
    `fields`, `localization`, `mdns`, `ruleset`, and `timing`).

```{toctree}
:maxdepth: 1
:glob:

*
```
