# Timing Interfaces

`backend/pulsarity/_core/timing_interface/` defines the `asyncio`-native
hardware timing `Protocol`, data records, and active timer lifecycle manager.
Configuration and settings schemas build on [Typed Field Schemas](fields.md).
External plugins extend this subsystem through `pulsarity.api.timing` rather
than importing `_core` directly.

## Subsystem Overview & Boundaries

| Module / Type | Scope | Responsibility |
| :--- | :--- | :--- |
| `timing_interface/timer_interface.py` (`TimerInterface`, `TimerEmitter`, `TimerMeta`, `FullLapData`, `FullSignalData`) | Internal | `asyncio`-native `Protocol` contract, `@timer_action` / `@node_action` decorators, `ConnectionStatus`, and ordered frozen records |
| `timing_interface/timer_manager.py` (`TimerInterfaceManager`, `_TimerSink`, `register_timer`) | Internal | Structural registration, contiguous `0..N-1` track indexing, per-instance `_TimerSink` dispatch, and lifecycle error isolation |
| `pulsarity.api.timing` | Public | Re-exports the timing contract, records, and action decorators for plugins (pair with `pulsarity.api.fields` for `@field_schema` declarations) |

```mermaid
flowchart LR
    Plugin["Timer Plugin (@register_timer, asyncio)"]
    Registry["TimerInterfaceManager._registered (TimerMeta + ActionSpecs)"]
    Fields["Typed Field Schemas (utils/fields.py)"]
    UIProj["UI Projection (user_interface/projection.py)"]
    Mgr["TimerInterfaceManager (Active Timers & Indexing)"]
    Sink["_TimerSink (Bound per-instance TimerEmitter)"]
    OnLap["_on_lap(FullLapData)"]
    OnSig["_on_signal(FullSignalData)"]
    RaceMgr["RaceManager (status_aware_*_record)"]
    FutureWS["Future Live Signal Stream (Pre-race & Live UI)"]

    Plugin -->|"registers class & async methods"| Registry
    Registry -->|"config, timer & node @field_schema"| Fields
    Fields -.->|"planned live & form UI projection"| UIProj
    Mgr -->|"reads schema & instantiates"| Registry
    Mgr -->|"binds & controls lifecycle"| Sink
    Plugin -->|"on ctx.evt_loop (direct)"| Sink
    Sink -->|"kw_only FullLapData"| OnLap
    Sink -->|"kw_only FullSignalData"| OnSig
    OnLap --> RaceMgr
    OnSig --> RaceMgr
    OnSig -.->|"future hook"| FutureWS
```

---

## `TimerInterface` Contract & Records (`timer_interface.py`)

-   **`FullLapData` & `FullSignalData`:** Frozen, slotted, keyword-only
    dataclasses (`@dataclass(frozen=True, slots=True, order=True,
    kw_only=True)`) with `millis: int` declared first so `ValueSortedDict` and
    rulesets sort chronologically while preventing positional `int` field swaps
    and tuple unpacking accidents. `timer_mode` derives `PRIMARY` when
    `timer_index == 0` and `SPLIT` otherwise.
-   **`TimerInterface` (`Protocol`):** Requires `async def` lifecycle and
    settings methods (`start`, `shutdown`, `apply_timer_settings`,
    `apply_node_settings`) plus `connection_status`, `timer_settings`, and
    `nodes` properties.
-   **Config & settings schemas:** `TimerMeta` references `@field_schema`
    subclasses of `TimerConfig`, `TimerSettings`, and `NodeSettings` (see
    [Typed Field Schemas](fields.md)).
-   **Firmware-defined per-instance nodes:** Each timer instance owns its live
    `nodes: Sequence[TNodeSettings]` (starting at `0` nodes when disconnected if
    firmware has not yet responded). Two instances of the same interface class
    may expose different node counts.
-   **Actions & status:** `@timer_action` (timer-level) and `@node_action`
    (per-node, taking `node_index: int`) decorate `async def` methods with
    unique `uid`s within each scope. `ConnectionStatus` (`DISCONNECTED`,
    `CONNECTING`, `CONNECTED`, `RECONNECTING`, `ERROR`) is pushed via
    `TimerEmitter.set_connection_status(...)`.

---

## Manager Lifecycle & Thread Guard (`timer_manager.py`)

-   **Explicit `Protocol` registration:** `TimerInterfaceManager.register`
    validates `TimerMeta`, `@field_schema` subclasses, `async def` methods, and
    action specs explicitly without `issubclass(..., TimerInterface)`.
-   **Contiguous track indexing:** `create_timer`, `remove_timer`, and
    `reorder_timers` keep `timer_index` contiguous (`0..N-1`) with no duplicate
    indices or orphaned `PRIMARY` slot. Startup failures roll back cleanly, and
    `shutdown()` isolates exceptions per timer.
-   **Bound `_TimerSink` & `3.14t`/`3.15t` thread guard:** Each timer receives a
    dedicated slotted `_TimerSink` that stamps `timer_identifier` and live
    `timer_index`, drops late emissions after `deactivate()`, and raises
    `RuntimeError` if called from a non-event-loop thread.
-   **Future-ready hooks:** `_on_signal`, `_on_connection_status_changed`,
    `_on_nodes_changed`, and `_on_settings_changed` provide single extension
    points for future frontend WebSocket broadcasts without changing plugins.
