# Backend Architecture

The Pulsarity backend lives under `backend/pulsarity/` with internal subsystems
in `_core/`, built-in extensions in `_native/`, and the public plugin boundary
in `api/`. Click any solid-bordered block in the diagram below to jump to its
reference section.

```mermaid
flowchart LR
    REST["REST API (webserver/http.py)"]
    WS["Event WebSockets (webserver/websockets.py)"]
    Events["Event Broker & Registry (events/)"]
    Race["Race Manager, State & Rulesets (race/)"]
    DB[("Database & ORM (database/)")]
    TimerIF["Timer Interface (timing_interface/)"]
    UIRegistry["UI Registry (user_interface/)"]
    PluginAPI["Plugin API (pulsarity.api)"]
    Plugins["Built-in & External Plugins"]

    REST -->|"auth & entity queries"| DB
    REST -->|"pages & element snapshots"| UIRegistry
    WS <-->|"inbound dispatch & outbound push"| Events
    Events <-->|"race commands & Race* events"| Race
    Events <-->|"entity mutations & change events"| DB
    Events -->|"timer config & commands"| TimerIF
    Events <-->|"UI updates & broadcasts"| UIRegistry
    Race -->|"RaceFormat, Lap & SignalHistory"| DB
    TimerIF -->|"lap & signal records"| Race
    PluginAPI <-->|"event callbacks"| Events
    PluginAPI -->|"rulesets"| Race
    PluginAPI -->|"pages & UI fields"| UIRegistry
    Plugins -->|"imports"| PluginAPI

    click REST "rest_api.html" "REST API & Protobuf Handler Mapping"
    click WS "websockets.html" "Event WebSockets & Protobuf Dispatch"
    click Events "websockets.html#architecture-message-flow" "Event Broker & Dispatch"
    click Race "race.html" "Race Management, State Machine & Rulesets"
    click DB "database.html" "Database Schema & ORM Entities"
    click TimerIF "timing.html" "Timer Interface & Manager"
    click PluginAPI "../../plugin_dev/index.html" "Plugin Development API"

    classDef linked stroke-width:2px
    classDef unlinked stroke-dasharray: 5 5
    class REST,WS,Events,Race,DB,TimerIF,PluginAPI linked
    class UIRegistry,Plugins unlinked
```

> [!NOTE]
> Solid-bordered blocks link to their reference sections below (and to the
> Plugin API docs); dashed blocks represent subsystems without a dedicated
> reference page yet.

## Subsystems

-   **REST API (`webserver/http.py`):** Starlette HTTP routes mounted at `/api`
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
-   **Timer Interface & UI Registry (`timing_interface/`, `user_interface/`):**
    `asyncio`-native `TimerInterface` protocol, `TimerInterfaceManager`
    lifecycle/indexing feeding `RaceManager`, and in-memory registries for UI
    pages and elements.
-   **Shared Utilities (`utils/fields.py`):** Reusable [Typed Field
    Schemas](fields.md) (`@field_schema`, typed `*_field()` specifiers, static
    and dynamic choice resolution, and validation helpers) used across timing
    interfaces and configurable subsystems.
-   **Plugin API (`pulsarity.api`):** Stable public interface used by built-in
    `_native/` modules and external community plugins.

```{toctree}
:maxdepth: 1
:glob:

*
```
