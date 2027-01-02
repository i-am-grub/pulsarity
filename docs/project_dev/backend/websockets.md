# Event WebSockets & Protobuf Dispatch

Pulsarity uses binary WebSockets serialized with Protocol Buffers
(`pulsarity.ws.WebsocketEvent` in `protobuf/websocket.proto`) for real-time
server-to-client push events and client-to-server commands.

## Endpoints & Connection Lifecycle

WebSocket routes are defined in
`backend/pulsarity/_core/webserver/websockets.py` (`ROUTES`) and mounted under
`backend/pulsarity/_core/webserver/application.py`:

| Endpoint | Handler | Access Gate (`_auth.py`) | Direction | Receive Loop |
| :--- | :--- | :--- | :--- | :--- |
| `/api/ws/simplex` | `simplex_ws` | `can_read_websocket(scopes)` (any non-empty scope set) | Server → Client (+ `EVENT_HEARTBEAT` echo) | `simplex_recieve_event_data()` (accepts `EVENT_HEARTBEAT` pings only; ignores all other frames) |
| `/api/ws/duplex` | `duplex_ws` | `can_read_websocket(scopes)` and `can_write_websocket(scopes)` (any `client_evt_registry` permission) | Bidirectional | `duplex_recieve_event_data()` (parses incoming `WebsocketEvent` frames) |

Both endpoints share the same connection lifecycle via `ws_connection()`:

1.  **Authorization:** Each endpoint checks derived WebSocket access from
    `websocket.auth.scopes` before accepting the handshake and closes
    unauthorized attempts immediately with
    `WebSocketStatusCodes.PERMISSIONS_REVOKED` (`4403`).
2.  **Shutdown guard:** If `ctx.shutdown_app.is_set()`, the endpoint closes the
    socket with `WebSocketStatusCodes.GOING_AWAY` (`1001`) and returns.
3.  **Tracking & context:** Active connections register with
    `ctx.ws_conn_tracker.track(conn)`
    (`WebsocketConnTracker` in `backend/pulsarity/_core/utils/connections.py`),
    accept the socket with `Content-Type: application/x-protobuf`, and bind
    `ctx.websocket_ctx` and a live-updatable `_LiveScopes` view to
    `ctx.user_permissions_ctx`. When role/user permissions change via
    `ctx.auth_cache`, sockets whose WS mode is no longer allowed are closed
    with `PERMISSIONS_REVOKED` (`4403`), while remaining sockets update their
    scopes in place and receive `SystemPermissionUpdate`.
4.  **Concurrent send/receive:** An `asyncio.TaskGroup` runs the endpoint's
    receive coroutine alongside `send_event_data()` while awaiting
    `ctx.shutdown_app` or revocation.
5.  **Disconnect & error handling:** `WebSocketDisconnect` closes with
    `NORMAL_CLOSURE` (`1000`); unexpected exceptions close with `INTERNAL_ERROR`
    (`1011`) and re-raise.

---

## Architecture & Message Flow

```mermaid
flowchart LR
    Client["WebSocket Client"]

    subgraph WS["websockets.py (/api/ws/simplex & /api/ws/duplex)"]
        Recv["duplex_recieve_event_data()"]
        Send["send_event_data()"]
    end

    subgraph Dispatch["Inbound Dispatch"]
        ProtoIn["WebsocketEvent.FromString()"]
        Reg["client_evt_registry[event_id]"]
        PermIn["permission in user_permissions_ctx"]
        Parse["evt_cls.from_ws_event()"]
        BG["ctx.background_tasks.add_background_task(evt.execute)"]
    end

    subgraph Broker["Outbound Broadcast (broker.py)"]
        EB["EventBroker.publish() / trigger()"]
        PermOut["event.is_authorized(scopes)"]
        PQ["Per-client PriorityQueue (maxsize=1000)"]
        Ser["event.message_dump_protobuf()"]
    end

    Client -- "binary frames (/ws/duplex)" --> Recv
    Recv --> ProtoIn --> Reg --> PermIn --> Parse --> BG

    EB --> PermOut --> PQ --> Send --> Ser
    Ser -- "binary frames" --> Client
```

### Outbound Delivery (`send_event_data`)

-   `EventBroker.subscribe(*, scopes=None)`
    (`backend/pulsarity/_core/events/broker.py`) is an async context manager
    that creates a per-connection
    `asyncio.PriorityQueue[ServerEventData](maxsize=1000)` ordered by
    `(priority, _id)`. When `scopes` is provided, `EventBroker.publish()`
    checks `event.is_authorized(scopes)` before enqueuing so unauthorized
    events (including per-element permissions such as `UIElementUpdate`) do not
    consume queue capacity or trigger slow-subscriber disconnects.
-   `send_event_data()` enters
    `async with ctx.event_broker.subscribe(scopes=permissions) as stream:` and
    sends `event.message_dump_protobuf()` via `websocket.send_bytes()`.
    Permission-filtered events (`UIElementTree` updates and
    `UIETreeMappingUpdate`) still serialize per subscriber using
    `ctx.user_permissions_ctx` instead of sharing a cached payload.
-   If a client's queue reaches `maxsize=1000`, `EventBroker.publish()` drops
    the event for that slow consumer, rate-limits the warning log (logging on
    the first drop and a summary on recovery), and disconnects the subscriber
    with `SlowSubscriberError` after `100` consecutive dropped events
    (`ws_connection()` closes the socket with `TRY_AGAIN_LATER` / `1013`).

### Inbound Dispatch (`duplex_recieve_event_data`)

For each incoming binary frame on `/api/ws/duplex`,
`duplex_recieve_event_data()` executes five steps (ignoring invalid frames

1.  **Receive bytes:** Calls `websocket.receive_bytes()` (text frames raise
    `KeyError` and are skipped).
2.  **Decode Protobuf:** Calls `websocket_pb2.WebsocketEvent.FromString(data)`
    (catches `DecodeError`).
3.  **Registry lookup:** Looks up `events.client_evt_registry[event.event_id]`
    (catches `KeyError` for unregistered `EventID`s).
4.  **Permission check:** Verifies `evt_cls.permission in permissions`
    (`ctx.user_permissions_ctx`).
5.  **Validate & schedule:** Calls `evt_cls.from_ws_event(event)` (catches
    `TypeError` and `ValueError`), then schedules `validated_evt.execute` via
    `ctx.background_tasks.add_background_task()`
    (`BackgroundTaskManager` in `backend/pulsarity/_core/utils/background.py`).

---

## Protobuf Wire Contract (`protobuf/websocket.proto`)

All WebSocket frames use `pulsarity.ws.WebsocketEvent`:

```protobuf
message WebsocketEvent {
    bytes uuid = 1;       // 16-byte UUID
    EventID event_id = 2; // Routing key

    oneof event_data {
        pulsarity.ui.UIElementUpdate ui_element_update = 4;
        pulsarity.ui.UIETreeMappingUpdate ui_mapping_update = 5;
        HeartbeatData heartbeat = 6;
        RaceStageData race_stage = 7;
        PilotAddData pilot_add = 16;
        PilotAlterData pilot_alter = 17;
        PilotDeleteData pilot_delete = 18;
    }
}
```

-   `EventID` groups numeric ranges by domain: System (`0x01`–`0x06`), Race
    Sequence (`0x20`–`0x26`), and Database Objects Management (`0x40`–`0x42`).
-   Generated Python modules live in
    `backend/pulsarity/_core/_protobuf/websocket_pb2.py`. Follow
    `protobuf/README.md` when modifying `.proto` files.

---

## Mapping Protobuf Payloads to Internal Handlers

Event abstractions live in `backend/pulsarity/_core/events/_base.py`.

### Inbound: `@client_event` & `ClientEventData`

-   Subclasses of `ClientEventData` decorated with `@client_event` are converted
    into frozen, slotted dataclasses and automatically registered in
    `client_evt_registry[cls.event_id]`. Duplicate `event_id` registrations
    raise `ValueError`.
-   Each handler defines `event_id: ClassVar[EventID]` and
    `permission: ClassVar[SystemPerms | str | None]`.
-   `from_ws_event(cls, msg: WebsocketEvent) -> Self` parses
    `UUID(bytes=msg.uuid)` by default. Handlers that accept a `oneof event_data`
    payload override `from_ws_event()` to extract and validate fields (raising
    `TypeError` or `ValueError` on invalid input).
-   `execute(self) -> None` runs asynchronously as a background task. Note that
    `ClientHeartbeat` accesses `ctx.websocket_ctx.get()` directly to echo a
    `SystemHeartBeat` with the incoming `uuid`.

Registered handlers in `backend/pulsarity/_core/events/client.py`:

| Class | `EventID` | Required Permission | `oneof` Payload | `execute()` Behavior |
| :--- | :--- | :--- | :--- | :--- |
| `ClientHeartbeat` | `EVENT_HEARTBEAT` | `None` | Optional `heartbeat.client_send_ms` | Echoes `SystemHeartBeat` (with `server_recv_ms`/`server_send_ms` in server monotonic ms when `heartbeat` is present) on `ctx.websocket_ctx` |
| `ClientServerShutdown` | `EVENT_SHUTDOWN` | `SYSTEM_CONTROL` | — | Sets `ctx.shutdown_app` |
| `ClientServerRestart` | `EVENT_RESTART` | `SYSTEM_CONTROL` | — | Sets `ctx.restart_app = True` and `ctx.shutdown_app` |
| `ClientScheduleRace` | `EVENT_RACE_SCHEDULE` | `RACE_CONTROL` | — | Raises `NotImplementedError` |
| `ClientStopRace` | `EVENT_RACE_STOP` | `RACE_CONTROL` | — | Calls `ctx.race_manager.stop_race()` |
| `ClientPilotAdd` | `EVENT_PILOT_ADD` | `PILOTS_WRITE` | `pilot_add.pilot_id` | Raises `NotImplementedError` |
| `ClientPilotAlter` | `EVENT_PILOT_ALTER` | `PILOTS_WRITE` | `pilot_alter.pilot_id` | Raises `NotImplementedError` |
| `ClientPilotDelete` | `EVENT_PILOT_DELETE` | `PILOTS_WRITE` | `pilot_delete.pilot_id` | Raises `NotImplementedError` |

### Outbound: `@server_event`, `ServerEventData`, & `EventBroker`

-   Subclasses of `ServerEventData` decorated with `@server_event` are validated
    against `server_evt_registry` (preventing duplicate `event_id`s) and
    converted into frozen, slotted dataclasses.
-   Each class defines `event_id: ClassVar[EventID]`,
    `priority: ClassVar[EvtPriority]` (`HIGHEST` = `1` through `LOWEST` = `7`),
    and `permission: ClassVar[SystemPerms | str | None]`.
-   `message_dump_protobuf()` calls `serialize_message()` once and caches the
    serialized bytes in `_cached_message` so broadcasts to multiple clients
    avoid re-serializing.
-   `EventBroker` (`backend/pulsarity/_core/events/broker.py`, instantiated as
    `ctx.event_broker`) is event-loop-only and holds per-instance subscriber
    queues and callback registrations, providing:
    -   `publish(data)`: Enqueues the event to all connected WebSocket
        subscribers whose optional `scopes` authorize `data`.
    -   `trigger(data, *, timeout=5.0)` / `trigger_background(data)`: Publishes
        to WebSocket subscribers **and** runs registered `async def` callbacks
        in two priority tiers (`CallbackPriority.CRITICAL` concurrently to
        completion before `CallbackPriority.NORMAL` starts), each receiving an
        isolated shallow copy of `data.to_callback_data()` merged with
        `default_kwargs`. In `trigger_background()`, `CRITICAL` callbacks start
        eagerly (`eager_start=True`) and are bounded by `critical_timeout`
        (default `1.0` second) so a hung critical callback cannot starve
        `NORMAL` callbacks. `trigger()` applies its per-callback `timeout`
        (defaulting to `5.0` seconds) to both tiers. Plugins register callbacks
        via `pulsarity.api.events` (`CallbackPriority`,
        `register_event_callback`, `register_as_callback`,
        `unregister_event_callback`); synchronous callbacks and invalid
        priorities are rejected with `TypeError`, and duplicate
        `(callback, event)` registrations raise `ValueError`.

Server event classes in `backend/pulsarity/_core/events/server.py`:

| Class | `EventID` | `EvtPriority` | Required Permission | Payload / Serialization |
| :--- | :--- | :--- | :--- | :--- |
| `SystemHeartBeat` | `EVENT_HEARTBEAT` | `LOW` | `None` | `uuid` + `event_id` (+ optional `heartbeat`) |
| `SystemPermissionUpdate` | `EVENT_PERMISSIONS_UPDATE` | `HIGH` | `None` | `uuid` + `event_id` |
| `ServerStartup` | `EVENT_STARTUP` | `HIGHEST` | `None` | `uuid` + `event_id` |
| `ServerShutdown` | `EVENT_SHUTDOWN` | `HIGHEST` | `None` | `uuid` + `event_id` |
| `ServerRestart` | `EVENT_RESTART` | `LOW` | `None` | `uuid` + `event_id` |
| `UIElementUpdate` | `EVENT_UI_ELEMENT_UPDATE` | `LOW` | `None` (element-scoped) | `uuid` + `ui_element_update` |
| `UIETreeMappingUpdate` | `EVENT_UI_MAPPING_UPDATE` | `LOW` | `None` | `uuid` + `ui_mapping_update` |
| `RaceSchedule` | `EVENT_RACE_SCHEDULE` | `HIGHEST` | `EVENTS_READ` | `uuid` + `event_id` |
| `RaceStage` | `EVENT_RACE_STAGE` | `HIGHEST` | `EVENTS_READ` | `race_stage` (`stage_start_ms`, `target_start_ms`, `stage_time_sec`, `random_stage_delay_ms`) |
| `RaceStart` | `EVENT_RACE_START` | `HIGHEST` | `EVENTS_READ` | `uuid` + `event_id` |
| `RaceFinish` | `EVENT_RACE_FINISH` | `HIGHEST` | `EVENTS_READ` | `uuid` + `event_id` |
| `RaceStop` | `EVENT_RACE_STOP` | `HIGHEST` | `EVENTS_READ` | `uuid` + `event_id` |
| `RacePause` | `EVENT_RACE_PAUSE` | `HIGHEST` | `EVENTS_READ` | `uuid` + `event_id` |
| `RaceResume` | `EVENT_RACE_RESUME` | `HIGHEST` | `EVENTS_READ` | `uuid` + `event_id` |
| `PilotAdd` | `EVENT_PILOT_ADD` | `MEDIUM` | `PILOTS_READ` | `pilot_add.pilot_id` |
| `PilotAlter` | `EVENT_PILOT_ALTER` | `MEDIUM` | `PILOTS_READ` | `pilot_alter.pilot_id` |
| `PilotDelete` | `EVENT_PILOT_DELETE` | `MEDIUM` | `PILOTS_READ` | `pilot_delete.pilot_id` |

---

## Adding a New Event

1.  **Protobuf schema:** Add the `EventID` member and (if carrying data) a
    message + `oneof event_data` field in `protobuf/websocket.proto`, then
    regenerate `backend/pulsarity/_core/_protobuf/` per `protobuf/README.md`.
2.  **Server-to-client event:** Add a `@server_event` subclass of
    `ServerEventData` in `backend/pulsarity/_core/events/server.py`. Override
    `serialize_message()` if the event populates a `oneof event_data` field.
3.  **Client-to-server event:** Add a `@client_event` subclass of
    `ClientEventData` in `backend/pulsarity/_core/events/client.py`. Override
    `from_ws_event()` to parse and validate any `oneof event_data` payload, and
    implement `async def execute()`.
4.  **Verify:** Run `uv run ruff format --check --diff`, `uv run ruff check`,
    `uv run ty check`, and `uv run pytest`.
