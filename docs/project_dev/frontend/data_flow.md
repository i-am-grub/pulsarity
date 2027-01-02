# Data Flow and Stores

The Pulsarity frontend separates HTTP/WebSocket transport, shared Pinia domain
state, and component-local UI state into distinct layers so data flows
predictably and reactive overhead stays minimal.

```mermaid
flowchart LR
    UI["Vue Component"] -->|"calls run()"| Composable["useAsyncAction()"]
    Composable -->|"invokes action"| Store["Pinia Store"]
    Store -->|"requests protobuf"| HTTP["api/http/*"]
    HTTP -->|"fetch / POST"| Backend["Backend Server"]
    Backend -.->|"WebSocket events"| WS["api/ws/*"]
    WS -.->|"updates state"| Store
```

1.  **Transport (`frontend/src/api/http/`):** Encodes and decodes Protocol
    Buffer payloads, normalizes wire responses into `readonly` domain models,
    forwards `AbortSignal`, and throws `HttpApiError` on non-OK responses.
2.  **Domain state (`frontend/src/stores/`):** Pinia setup stores hold shared
    domain state, synchronize side effects (such as WebSocket mode), and expose
    `clear()` actions to release data when no longer needed.
3.  **UI request lifecycle (`frontend/src/composables/useAsyncAction.ts`):**
    Components manage local `isLoading` and `errorMessage` state per form or
    action so unrelated views never share or overwrite each other's form errors.

## HTTP transport layer

The HTTP client is split by domain under `frontend/src/api/http/` and
re-exported from `index.ts`:

-   `client.ts`: Shared `fetchProtobuf`, `fetchOptionalProtobuf` (returns `null`
    on `204 No Content`), `postProtobuf`, `fetchVoid`, `HttpRequestOptions`
    (`signal?: AbortSignal`), `HttpErrorCode`, and `HttpApiError`.
-   `auth.ts`: Authentication and password reset endpoints (`UserInfo`,
    `AuthStatus`, `LoginResult`).
-   `database.ts`: Paginated cursor and single-record endpoints for `Pilot`,
    `RaceEvent`, `RaceClass`, `Round`, and `Heat`.
-   `server.ts`: Server metadata (`ServerInfo`) and localization packs
    (`LocalizationPack`).
-   `ui.ts`: Dynamic UI pages (`UIPage`), element trees, and field snapshots
    (`UIData`).

### Protobuf boundary conventions

-   **Normalize at the edge:** Wire quirks (such as `dispayName` to
    `displayName`), `google.protobuf.Timestamp` to `Date | null`, and
    `Attribute[]` to `readonly string[]` are converted once in `api/http/` so
    stores and components never handle raw wire shapes.
-   **Bulk and hot-path exception:** Because `protobuf/*.proto` is co-located
    and kept in sync with the backend, `ui.ts` and `ui_elements.ts` pass decoded
    `pulsarity.ui.*` field instances directly as `readonly` payloads rather
    than cloning every item. Callers must treat these instances as immutable.

## WebSocket transport layer

Real-time server events and client updates flow through `frontend/src/api/ws/`
(re-exported from `index.ts`) using binary Protocol Buffers
(`pulsarity.ws.WebsocketEvent`):

-   `types.ts`: Shared `WebSocketMode` (`OFF`, `SIMPLEX`, `DUPLEX`),
    `WebSocketConnectionState` (`disconnected`, `connecting`, `connected`,
    `reconnecting`), `ClientToWorkerMessage` / `WorkerToClientMessage`
    discriminated unions, and `resolveEffectiveMode()`.
-   `clockSync.ts`: Pure NTP-style RTT, jitter (`jitterMs`), and min-RTT median
    clock-offset estimator (`createClockSyncEstimator`) with staleness expiry and
    post-sleep step detection.
-   `connection.ts`: Reusable WebSocket state machine managing `/api/ws/simplex`
    and `/api/ws/duplex`, capped exponential backoff with jitter (1 s to 30 s),
    clean mode switching, NTP `EVENT_HEARTBEAT` ping bursts (5 pings at 200 ms
    on connect/reconnect/wake, then 5 s steady-state) and filtering, and handling
    close code `4403` (`PERMISSIONS_REVOKED`) by resetting to `OFF` and
    triggering a session re-check instead of reconnecting.
-   `worker.ts`: `SharedWorker` host that shares a single WebSocket connection
    across browser tabs, resolves the active mode as the highest privilege
    requested across open tabs (`DUPLEX > SIMPLEX > OFF`), broadcasts anchored
    `clock_sync` snapshots, elects a single eligible `audio_leader` tab so tones
    never double-play, and prunes closed or crashed tabs via explicit
    `disconnect` messages and the Web Locks API (`navigator.locks`).
-   `client.ts`: Main-thread transport client (imports no Pinia stores). Uses
    `SharedWorker` when available and falls back to an in-tab `connection.ts`
    instance on browsers without `SharedWorker` support. Exposes `readonly`
    refs (`wsMode`, `wsConnectionState`, `isDuplexConnected`, `clockSyncState`,
    `isAudioLeader`), `setWebsocketMode()`, `sendEventMessage()`,
    `setAudioEligible()`, `getEstimatedServerNowMs()`, `serverTimeToLocalMs()`,
    `closeWebsocketConnection()`, and `setEventDispatcher()`, plus tab-wake
    resync on `visibilitychange`.
-   `router.ts`: 1-to-1 `EventID` route table (`wsRoutes`) wired into
    `client.ts` via `initWebsocketRouter()` in `main.ts` after `app.use(pinia)`
    so handlers can safely call Pinia stores without circular imports.

### Worker serialization boundary

-   **Binary frames across `MessagePort`:** `worker.ts` forwards raw serialized
    `Uint8Array` payloads to tabs and `client.ts` decodes them once into real
    `pulsarity.ws.WebsocketEvent` instances, avoiding structured-clone prototype
    stripping. Outbound events are encoded in `client.ts` and transferred as
    owned `ArrayBuffer`s.

### Planned Playwright test scenarios

When end-to-end Playwright tests are added, automate the following WebSocket
behaviors against a running backend:

-   **Multi-tab sharing:** Open two authenticated tabs and verify only one
    backend `/api/ws/duplex` connection is established.
-   **Per-tab mode arbitration:** Open an unauthenticated or loading tab
    alongside an authenticated tab and verify the active `DUPLEX` connection is
    preserved.
-   **Tab disconnect cleanup:** Close all tabs (including abrupt tab close and
    reload) and verify the backend closes the shared WebSocket promptly.
-   **Reconnect backoff:** Restart the backend while a tab is open and verify
    `wsConnectionState` transitions `connected -> reconnecting -> connected`
    with capped backoff and no duplicate sockets.
-   **Direct fallback:** Verify WebSocket connect, receive, and send work when
    `SharedWorker` is unavailable (`window.SharedWorker = undefined`).

## Pinia stores

Stores are implemented as Pinia setup stores (`defineStore(id, () => ...)`) and
own **domain state only**:

-   `auth.ts` (`useAuthenticationStore`): Tracks the authenticated `UserInfo |
    null` and `passwordResetRequired`, derives permission helpers, and updates
    the WebSocket mode via `resolveWebSocketMode()` whenever the session
    changes.
-   `server_data.ts` (`useServerStore`): Caches `ServerInfo` (`systemName`,
    `systemVersion`, `languagePackVersion`, `languagePackKeys`).
-   `race.ts` (`useRaceStore`): Tracks `RacePhase`, pre-scheduled `RaceStageTiming`
    metadata, and audio unlock/mute state; drives `audio/raceAudio.ts`
    (`createRaceAudioScheduler`) to pre-schedule `OscillatorNode` countdown and
    start tones on `AudioContext.currentTime` for the elected `audio_leader`
    tab (canceling cleanly on `EVENT_RACE_STOP` and falling back to immediate
    playback on `EVENT_RACE_START` if clock sync has not converged).
-   `ui_elements.ts` (`useUIElementStore`): Holds the five element maps
    (`elementTreeMapping`, `elementTreeValues` as full `UIElementTree` messages,
    `markdownFields`, `buttonFields`, `valueFields`). See
    [Dynamic UI Elements](ui_elements.md) for the component rendering contracts.

### Reactivity and memory rules

-   **Shallow containers:** Stores use `shallowRef` for replaced domain objects
    (`UserInfo`, `ServerInfo`) and `shallowReactive(new Map())` exposed as
    `ReadonlyMap` for keyed collections (`ui_elements.ts`).
-   **Why `shallowReactive(new Map())`:** Exposing `ReadonlyMap` keeps mutations
    encapsulated inside store actions while allowing O(1) per-key updates (for
    incoming WebSocket updates) and per-key Vue dependency tracking without deep
    proxy overhead.
-   **Explicit unloading:** Every store provides a `clear()` action to release
    cached state and reset session or UI data when no longer needed.

## Error and cancellation flow

```mermaid
sequenceDiagram
    participant C as Vue Component
    participant A as useAsyncAction()
    participant S as Pinia Store
    participant H as api/http/*

    C->>A: run()
    A->>S: storeAction(options)
    S->>H: fetch(..., { signal })
    alt Request aborted
        H-->>S: AbortError
        S-->>A: return (preserve state)
        A-->>C: false
    else HTTP error status
        H-->>S: throw HttpApiError(code, status, message)
        S-->>A: rethrow HttpApiError
        A-->>C: false (sets local errorMessage)
    else 2xx response
        H-->>S: decoded domain model
        S-->>A: update store state
        A-->>C: true
    end
```

-   **HTTP errors:** `client.ts` maps known status codes (via `LOGIN_ERROR_MAP`
    and `RESET_PASSWORD_ERROR_MAP`) to `HttpApiError` with a machine-readable
    `HttpErrorCode` so UI layers can localize messages with `useI18n()`.
-   **Abort handling:** All HTTP functions and store actions accept `options?:
    HttpRequestOptions`. Store actions ignore `AbortError` (leaving existing
    domain state intact) and rethrow all other errors.
-   **Component handling:** Interactive forms and buttons (such as `Login.vue`,
    `PasswordReset.vue`, and `SystemMenu.vue`) wrap store actions in
    `useAsyncAction()`, which captures `AsyncActionError` into local `isLoading`
    and `errorMessage` refs and returns `true` only on success.
