# Project Architecture

Pulsarity pairs an asynchronous Python backend with a Vue single-page
application, communicating over binary Protocol Buffers. The diagram below maps
the top-level system and the edge boundaries of the backend.

```mermaid
flowchart LR
    Frontend["Frontend (Vue SPA)"]
    Protobuf["Protobuf Contracts (protobuf/)"]
    Backend["Backend (Granian / Starlette)"]
    L10n["Localization Packs (pulsarity-localization)"]
    StaticDocs["Built Docs (/docs)"]
    PluginAPI["Plugin API (pulsarity.api)"]
    Plugins["Community Plugins"]
    TimerIF["Timer Interface"]
    Hardware["Timing Hardware"]
    DB[("Database (system_db & event_db)")]

    Frontend <-->|"REST (/api)"| Protobuf
    Frontend <-->|"WebSockets (/api/ws)"| Protobuf
    Protobuf <-->|"REST (/api)"| Backend
    Protobuf <-->|"WebSockets (/api/ws)"| Backend
    Backend -.->|"optional SPA mount (/)"| Frontend
    L10n -->|"locale packs"| Backend
    Backend -.->|"optional static mount"| StaticDocs
    Backend <--> PluginAPI
    PluginAPI <--> Plugins
    Backend <--> TimerIF
    TimerIF <-->|"Serial / Hardware I/O"| Hardware
    Backend <-->|"Tortoise ORM"| DB

    click Frontend "frontend/index.html" "Frontend Architecture"
    click Backend "backend/index.html" "Backend Architecture"
    click PluginAPI "../plugin_dev/index.html" "Plugin Development API"

    classDef linked stroke-width:2px
    classDef unlinked stroke-dasharray: 5 5
    class Frontend,Backend,PluginAPI linked
    class Protobuf,L10n,StaticDocs,Plugins,TimerIF,Hardware,DB unlinked
```

> [!NOTE]
> Blocks with a solid border link directly to their architecture or API
> reference section; dashed blocks show surrounding boundaries and packages.

## System Boundaries

-   **Frontend and Backend (`/api`, `/`, `/docs`):** The Vue SPA talks to the
    Granian/Starlette backend over Protobuf-encoded REST endpoints (`/api/*`)
    and binary WebSockets (`/api/ws/*`). When bundled, the backend also serves
    the built SPA at `/` and Sphinx documentation at `/docs`.
-   **Protocol Buffer Contracts (`protobuf/`):** Shared `.proto` schemas define
    the wire contract compiled for both the Python backend and TypeScript
    frontend.
-   **Localization Packs (`pulsarity-localization`):** Standalone workspace
    package providing language packs served to clients via
    `/api/localization-pack/{key}`.
-   **Plugin API (`pulsarity.api`):** Public extension boundary connecting the
    backend to community plugins (events, field schemas, race rulesets, and
    timing interfaces).
-   **Timer Interface:** Hardware abstraction layer managing serial and
    hardware I/O with external timing hardware.
-   **Database (`system_db` & `event_db`):** Tortoise ORM persistence split
    between authentication/RBAC (`system`) and race domain/telemetry (`event`).

```{toctree}
:maxdepth: 2

backend/index
frontend/index
```
