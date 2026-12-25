# Backend Architecture & Data-Flow Overview

This document describes the architecture, runtime lifecycle, subsystem
boundaries, and primary data flows of the Pulsarity backend
(`backend/pulsarity/`).

## High-Level Architecture

Pulsarity runs as a single-process `asyncio` application served by an embedded
**Granian** ASGI server (`PulsarityServer`) wrapping **Starlette** and
**Tortoise ORM**. Shared runtime singletons and per-request context variables
live in `pulsarity._core.ctx`, while external plugins interact exclusively
through the public `pulsarity.api` boundary.

```mermaid
flowchart TB
    subgraph Entry["Startup & ASGI Host (backend/pulsarity/__main__.py)"]
        Main["main()"] -->|"init singletons"| Ctx["pulsarity._core.ctx"]
        Main -->|"asyncio.run(_server())"| Granian["PulsarityServer (Granian ASGI)"]
        Granian -->|"CORSMiddleware + Starlette"| App["generate_pulsarity_application()"]
    end

    subgraph Web["Webserver (pulsarity._core.webserver)"]
        App -->|"/ (optional SPA)"| Static["SPAStaticFiles"]
        App -->|"/docs (optional docs)"| Docs["StaticFiles"]
        App -->|"/api"| Auth["Session + PulsarityAuthBackend"]
        Auth --> HTTP["http.py (@endpoint + ProtobufResponse)"]
        Auth --> WS["websockets.py (/ws/simplex, /ws/duplex)"]
    end

    subgraph Core["Core Subsystems (pulsarity._core)"]
        Proto["_protobuf/ (Generated pb2 + .pyi)"]
        Events["events/ (EventBroker + client/server events)"]
        Race["race/ (RaceManager, RaceStateManager, RaceRulesetManager)"]
        Timer["timing_interface/ (TimerInterfaceManager)"]
        DB["database/ (Tortoise ORM: system_db & event_db)"]
        UI["user_interface/ (UIPage, UIElement stores)"]
        Utils["utils/ (config, background, connections, env)"]
    end

    subgraph Plugins["Public Boundary & Native Plugins"]
        API["pulsarity.api (events, ruleset, ui)"]
        Native["_native/rulesets/ (built-in rulesets)"]
        Ext["External Plugins"]
    end

    HTTP <-->|"HTTP + Protobuf"| Proto
    WS <-->|"WS + WebsocketEvent"| Proto
    WS <-->|"subscribe() / client_evt_registry"| Events
    HTTP -->|"queries & auth"| DB
    HTTP -->|"permission-filtered"| UI
    UI -->|"UIElementUpdate"| Events
    Timer -->|"FullLapData / FullSignalData"| Race
    Race -->|"RaceStage/Start/Finish/Stop"| Events
    Race -->|"Lap & SignalHistory"| DB

    API -->|"wraps"| Events
    API -->|"wraps"| Race
    API -->|"wraps"| UI
    Native -->|"imports"| API
    Ext -->|"imports"| API
    App -.->|"lifespan: import_all_submodules()"| Native
```

## Runtime Lifecycle & Shared State

### Startup Initialization

1.  **Configuration & Context Import:** Importing `pulsarity._core.utils.config`
    initializes `config_manager`
    (`PulsarityConfig.from_file(Path("config.json"))`). Importing
    `pulsarity._core.ctx` initializes `env` (`EnvironmentType.get_env_type()`),
    `restart_app = False`, `shutdown_app = asyncio.Event()`, and
    `ws_conn_tracker = WebsocketConnTracker()`.
2.  **`main()` (`backend/pulsarity/__main__.py`):**
    -   Ensures the `logs/` directory exists.
    -   Instantiates the three core singletons on `pulsarity._core.ctx`:
        -   `ctx.event_broker = EventBroker()`
        -   `ctx.race_manager = RaceManager()`
        -   `ctx.timer_manager = TimerInterfaceManager()`
    -   Calls `asyncio.run(_server())`.
3.  **`_server()` & ASGI Lifespan:**
    -   Captures the running event loop into `ctx.evt_loop` and registers
        `SIGINT` / `SIGTERM` handlers (`_signal_shutdown` sets
        `ctx.shutdown_app`).
    -   `_generate_server()` builds the Starlette application
        (`application.generate_pulsarity_application()`), wraps it with
        `CORSMiddleware`, registers Tortoise ORM (`system_db` -> `system.db`,
        `event_db` -> `event.db`), and returns `PulsarityServer`.
    -   Inside Starlette's `lifespan` context manager
        (`pulsarity._core.webserver.application`):
        -   `database.setup_default_objects()` ensures default `Permission`,
            `Role`, and `User` rows exist.
        -   Starts the 15-second `heartbeat_coroutine()` task
            (`SystemHeartBeat`).
        -   Runs `server_starup_workflow()`: calls
            `_native.import_all_submodules()` (which auto-imports built-in
            rulesets under `_native/rulesets/`), starts
            `ctx.timer_manager.start()`, and triggers `ServerStartup()` via
            `ctx.event_broker.trigger(...)`.

### Shared State on `pulsarity._core.ctx`

`backend/pulsarity/_core/ctx.py` separates process-wide singletons from
per-task/per-connection `ContextVar`s:

| Symbol | Kind | Populated By | Purpose |
| :--- | :--- | :--- | :--- |
| `evt_loop` | Module global | `_server()` | Running `asyncio.AbstractEventLoop` used for scheduling timers, race callbacks, and background tasks |
| `event_broker` | Module global | `main()` | Central `EventBroker` for server event pub/sub and callback dispatch |
| `race_manager` | Module global | `main()` | `RaceManager` coordinating `RaceStateManager`, active `RaceRuleset`, and signal/lap recording |
| `timer_manager` | Module global | `main()` | `TimerInterfaceManager` managing registered and active `TimerInterface` instances |
| `env` | Module global | Import time | `EnvironmentType` flags (`VENV`, `GIL`, `RASP_PI`, `DOCKER`, `PYAPP`, `UV`) |
| `restart_app` | Module global | `ClientServerRestart` | Boolean flag checked after `asyncio.run(_server())` exits |
| `shutdown_app` | Module global | Signal handler / event | `asyncio.Event` coordinating graceful server and WebSocket shutdown |
| `ws_conn_tracker` | Module global | WebSocket endpoints | `WebsocketConnTracker` counting active `/ws/*` connections |
| `request_ctx` | `ContextVar` | `@endpoint` wrapper | Current `PulsarityRequest` for the active HTTP request |
| `websocket_ctx` | `ContextVar` | `ws_connection()` | Current `PulsarityWebsocket` for the active WebSocket task |
| `user_permissions_ctx` | `ContextVar` | `@endpoint` / `ws_connection()` | `set[str]` of granted permission scopes for the current request or WebSocket |

### Graceful Shutdown & Restart

1.  `SIGINT`/`SIGTERM`, `ClientServerShutdown`, or `ClientServerRestart` sets
    `ctx.shutdown_app` (and `ClientServerRestart` sets
    `ctx.restart_app = True`).
2.  Active WebSocket handlers in `ws_connection()` wake on
    `ctx.shutdown_app.wait()`, cancel their receive/send tasks, close
    connections with `WebSocketStatusCodes.GOING_AWAY` (`1001`), and decrement
    `ctx.ws_conn_tracker`.
3.  `_server()` wakes on `ctx.shutdown_app.wait()` and calls
    `await server.shutdown_server()`, which awaits
    `ctx.ws_conn_tracker.wait_all_closed()` before calling `self.stop()` on
    Granian.
4.  Granian exits the Starlette `lifespan`, cancelling `heartbeat_task` and
    running `server_shutdown_workflow()`: triggers `ServerShutdown()`, awaits
    `ctx.timer_manager.shutdown()`, and awaits `background.shutdown(5)` for
    pending background tasks.
5.  After `asyncio.run(_server())` returns in `main()`, if `ctx.restart_app` is
    `True`, the process re-executes itself via
    `os.execv(sys.executable, [sys.executable, *sys.argv])`.

## Subsystem Map

### Core Internals (`backend/pulsarity/_core/`)

| Subpackage | Responsibility | Key Entry Points & Types |
| :--- | :--- | :--- |
| `webserver/` | ASGI app assembly, SPA static fallback, session/cookie auth, HTTP & WebSocket routing, Protobuf request/response validation | `application.py` (`generate_pulsarity_application`, `lifespan`), `_auth.py` (`PulsarityAuthBackend`, `requires`), `_wrapper.py` (`endpoint`, `ProtobufResponse`, `RequestModelType`), `http.py` (`ROUTES`), `websockets.py` (`simplex_ws`, `duplex_ws`) |
| `events/` | Pub/sub event bus for WebSocket fan-out and priority-ordered server callbacks; client-to-server event registry | `broker.py` (`EventBroker`), `_base.py` (`ServerEventData`, `ClientEventData`, `EvtPriority`, `client_evt_registry`), `server.py`, `client.py` |
| `race/` | Race finite state machine, active ruleset lifecycle, lap/signal aggregation, and metrics calculation | `manager.py` (`RaceManager`), `_state.py` (`RaceStateManager`, `RaceStatus`), `ruleset.py` (`RaceRuleset`, `RaceRulesetManager`, `SafeRaceFormat`, `SlotResult`), `metrics.py` |
| `timing_interface/` | Abstraction and lifecycle management for hardware/software lap timers | `timer_interface.py` (`TimerInterface`, `BasicLapData`, `BasicSignalData`), `timer_manager.py` (`TimerInterfaceManager`, `FullLapData`, `FullSignalData`, `TimerMode`, `register_interface`) |
| `database/` | Tortoise ORM models split across `system_db` (users, roles, permissions) and `event_db` (events, raceclasses, rounds, heats, slots, pilots, laps, signals, formats) | `__init__.py` (`setup_default_objects`), `_base.py` (`PulsarityBase`, `PulsarityMessageBase`, `PulsarityRaceBase`), `user.py`, `role.py`, `permission.py`, `lap.py`, `signal.py` |
| `user_interface/` | Server-driven UI page and element registry with permission filtering and live `UIElementUpdate` notifications | `pages.py` (`UIPage`), `elements.py` (`UIElement`, `UIETree`, `UIButtonField`, `UIMarkdownField`, `UIValueField`) |
| `utils/` | Configuration, logging, environment detection, background task tracking, WebSocket connection tracking, sorted collections, and crypto helpers | `config.py` (`config_manager`, `PulsarityConfig`), `background.py` (`add_background_task`, `shutdown`), `connections.py` (`WebsocketConnTracker`), `asyncio.py`, `env.py`, `collections.py`, `crypto.py`, `logging.py` |
| `_protobuf/` | Generated Python Protobuf classes and `.pyi` stubs compiled from `protobuf/*.proto` | `http_pb2.py`, `websocket_pb2.py`, `database_pb2.py`, `ui_pb2.py` |

### Public Plugin Boundary (`backend/pulsarity/api/`) & Native Plugins (`backend/pulsarity/_native/`)

| Package | Responsibility | Key Entry Points & Types |
| :--- | :--- | :--- |
| `pulsarity/api/` | Stable public interface for external plugins (and native plugins) | `async/` & `sync/` (reserved placeholders), `events.py` (`register_event_callback`, `unregister_event_callback`, `register_as_callback`, `EventID`, `EvtPriority`), `ruleset.py` (`RaceRuleset`, `SoloRuleset`, `SoloLapsManager`, `SoloRulesetFields`, `RulesetMeta`, `SafeRaceFormat`, `SlotResult`, `register_ruleset`), `ui.py` (`UIPage`, `UIETree`, `UI*Field`, `SystemDefaultPerms`) |
| `pulsarity/_native/` | Built-in plugin-style implementations auto-imported during `server_starup_workflow()` | `__init__.py` (`import_all_submodules`), `rulesets/` (`fastest_lap.py`, `fastest_consec.py`, `first_to_lap.py`, `most_laps.py`, `most_progress.py`) |

## Cross-Cutting Flows

### 1. HTTP & WebSocket Protobuf Request Flow

1.  **Middleware & Auth:** Requests under `/api` pass through
    `SessionMiddleware` (`CookieStore`), `SessionAutoloadMiddleware`, and
    `AuthenticationMiddleware` (`PulsarityAuthBackend`). If the session contains
    an `auth_id` UUID, `User.get_authentication_by_uuid` loads the user's
    scopes; otherwise, scopes are loaded from the `UNAUTHENTICATED` `Role`.
2.  **HTTP Dispatch (`_wrapper.py` & `http.py`):**
    -   `@endpoint(*permissions, requires_auth=..., request_model=..., query_model=..., path_model=...)`
        enforces `SystemDefaultPerms.AUTHENTICATED` and route-specific
        permissions via `@requires(...)`.
    -   It binds `ctx.request_ctx` and `ctx.user_permissions_ctx` for the
        duration of the call, validates `application/x-protobuf` payloads via
        `RequestModelType.from_protobuf(data)` (plus optional query/path
        dataclasses), invokes the handler, and serializes `ProtobufResponse`
        (`application/x-protobuf`).
3.  **WebSocket Dispatch (`websockets.py`):**
    -   `simplex_ws` (`/api/ws/simplex`) and `duplex_ws` (`/api/ws/duplex`)
        check permissions (`READ_WEBSOCKET`, and `WRITE_WEBSOCKET` for duplex),
        reject connections if `ctx.shutdown_app.is_set()`, and register the
        connection in `ctx.ws_conn_tracker`.
    -   `ws_connection()` binds `ctx.websocket_ctx` and
        `ctx.user_permissions_ctx`, then runs two concurrent tasks in an
        `asyncio.TaskGroup`:
        -   **Outbound (`send_event_data`):** Subscribes to
            `ctx.event_broker.subscribe()` (`asyncio.PriorityQueue`), filters
            events by `event.permission in permissions`, and sends
            `event.message_dump_protobuf()` bytes.
        -   **Inbound (`duplex_recieve_event_data`):** Decodes
            `websocket_pb2.WebsocketEvent` frames, looks up the handler in
            `events.client_evt_registry[event.event_id]`, checks
            `evt_cls.permission in permissions`, constructs
            `evt_cls.from_ws_event(event)`, and schedules
            `background.add_background_task(validated_evt.execute)`.

### 2. Timing, Lap Event, & Race Lifecycle Flow

1.  **Timer Ingestion (`timing_interface/`):** Active `TimerInterface`
    instances push `BasicLapData` and `BasicSignalData` into
    `TimerInterfaceManager._lap_queue` and `_signal_queue`. Background tasks
    `_process_lap_data()` and `_process_signal_data()` enrich each record with
    the timer's `index` (`0` = `TimerMode.PRIMARY`, non-zero =
    `TimerMode.SPLIT`) to produce `FullLapData` / `FullSignalData`.
2.  **Race State & Ruleset Scoring (`race/`):**
    -   `ctx.race_manager.schedule_race(format_, assigned_start)` resolves the
        ruleset class via `RaceRulesetManager.get_ruleset(format_.ruleset_id)`,
        builds an immutable `SafeRaceFormat`, and delegates timing transitions
        (`SCHEDULED` -> `STAGING` -> `RACING` -> `OVERTIME` -> `STOPPED`) to
        `RaceStateManager` using `ctx.evt_loop.call_at` / `call_later`.
    -   Each state transition calls `ctx.event_broker.trigger_background(...)`
        with `RaceStage`, `RaceStart`, `RaceFinish`, `RaceStop`, `RacePause`, or
        `RaceResume`.
    -   Incoming laps and signals call
        `ctx.race_manager.status_aware_lap_record()` /
        `status_aware_signal_record()`, which only record data when
        `RaceStatus.is_underway` is `True` (`RACING` or `OVERTIME`),
        forwarding laps to `RaceRuleset.add_lap_record(slot, record)`.
3.  **Persistence:** Once `RaceStatus` reaches `STOPPED`,
    `RaceManager.save_race_data()` acquires `_save_lock` and concurrently
    bulk-creates `Lap` and `SignalHistory` rows in `event_db` via Tortoise ORM.

### 3. Plugin Integration via `pulsarity.api`

1.  **Rulesets (`pulsarity.api.ruleset`):** Built-in rulesets under
    `backend/pulsarity/_native/rulesets/` (imported automatically at startup by
    `_native.import_all_submodules()`) and external plugins subclass
    `RaceRuleset` (or `SoloRuleset`) and apply `@register_ruleset`, which
    registers the class in `RaceRulesetManager` by `__meta__.uid`.
2.  **Event Callbacks (`pulsarity.api.events`):** Plugins subscribe to server
    events with `register_event_callback()` or
    `@register_as_callback(event, priority=...)`. When `EventBroker.trigger()`
    or `trigger_background()` runs, it publishes the event to WebSocket clients
    and executes registered callbacks sequentially in priority order.
3.  **Dynamic UI (`pulsarity.api.ui`):** Plugins register `UIPage`, `UIETree`,
    and `UI*Field` elements. HTTP endpoints (`/api/ui-pages`,
    `/api/all-elements`, etc.) serialize only items whose `permission` is
    `None` or present in `ctx.user_permissions_ctx.get()`. Mutating an element
    (e.g., `set_visible()`) calls `publish_update_event()`, pushing a
    `UIElementUpdate` through `ctx.event_broker.publish()` to subscribed
    WebSocket clients.
