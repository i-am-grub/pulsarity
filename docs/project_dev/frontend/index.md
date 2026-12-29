# Frontend Architecture

The Pulsarity frontend is a Vue 3 TypeScript SPA under `frontend/src/` that
separates transport, shared domain state, routing, and dynamic UI rendering
into distinct layers. Click any solid-bordered block in the diagram below to
jump to its reference section.

```mermaid
flowchart LR
    Router["Router & Dynamic Pages (router/)"]
    Views["Views & App Shell (views/, App.vue)"]
    UIElements["Dynamic UI Elements (components/elements/)"]
    AsyncAction["Async Action Lifecycle (useAsyncAction)"]
    Stores["Pinia Stores (stores/)"]
    I18n["Localization (i18n/)"]
    HTTP["HTTP Transport (api/http/)"]
    WS["WebSocket Transport (api/ws/ + SharedWorker)"]
    Backend["Backend Server (/api)"]

    Router -->|"renders"| Views
    Router -->|"auth guards"| Stores
    Router -->|"fetches /api/ui-pages"| HTTP
    Router -->|"route titles"| I18n
    Views -->|"renders route trees"| UIElements
    Views -->|"calls run()"| AsyncAction
    Views -->|"translations"| I18n
    AsyncAction -->|"invokes actions"| Stores
    UIElements -->|"reads element maps"| Stores
    Stores -->|"requests protobuf"| HTTP
    Stores -->|"mode & outbound events"| WS
    WS -.->|"dispatches updates"| Stores
    I18n -->|"loads locale packs"| HTTP
    HTTP <-->|"REST (Protobuf)"| Backend
    WS <-->|"WebSockets (Protobuf)"| Backend

    click Router "routing.html" "Routing and Dynamic Pages"
    click UIElements "ui_elements.html" "Dynamic UI Elements"
    click AsyncAction "data_flow.html#error-and-cancellation-flow" "Error and Cancellation Flow"
    click Stores "data_flow.html#pinia-stores" "Pinia Stores"
    click HTTP "data_flow.html#http-transport-layer" "HTTP Transport Layer"
    click WS "data_flow.html#websocket-transport-layer" "WebSocket Transport Layer"

    classDef linked stroke-width:2px
    classDef unlinked stroke-dasharray: 5 5
    class Router,UIElements,AsyncAction,Stores,HTTP,WS linked
    class Views,I18n,Backend unlinked
```

> [!NOTE]
> Solid-bordered blocks link to their reference sections below; dashed blocks
> represent external boundaries or subsystems without a dedicated reference
> page yet.

## Subsystems

-   **Transport (`api/http/`, `api/ws/`):** Encodes and decodes Protocol Buffer
    payloads for REST requests and shares a single WebSocket connection across
    browser tabs via `SharedWorker` (with in-tab fallback).
-   **Domain State & Request Lifecycle (`stores/`, `useAsyncAction`):** Pinia
    setup stores hold shallow reactive domain state with explicit `clear()`
    unloading, while `useAsyncAction()` keeps loading and error state local to
    each component.
-   **Routing & Dynamic Pages (`router/`):** Serves static views, enforces auth
    and password-reset guards, and registers server-provided `UIPage` routes at
    runtime.
-   **Dynamic UI Elements (`components/elements/`):** Renders server-projected
    element trees and typed value fields from `useUIElementStore` (and
    standalone `UIFormSchema` forms).
-   **Views & Localization (`views/`, `i18n/`):** Top-level application shell,
    page views, and Vue I18n localization pack loading.

```{toctree}
:maxdepth: 1
:glob:

*
```
