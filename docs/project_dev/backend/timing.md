# Timing Interfaces

`backend/pulsarity/_core/timing_interface/` defines the `asyncio`-native
hardware timing `Protocol`, data records, and active timer lifecycle manager.
Configuration and settings schemas build on [Typed Field Schemas](fields.md).
External plugins extend this subsystem through `pulsarity.api.timing` rather
than importing `_core` directly.

## Subsystem Overview & Boundaries

| Module / Type | Scope | Responsibility |
| :--- | :--- | :--- |
| `timing_interface/timer_interface.py` (`TimerInterface`, `TimerEmitter`, `TimerMeta`, `NodeFieldOptions`, `OverlayScope`, `FullLapData`, `FullSignalData`) | Internal | `asyncio`-native `Protocol` contract, `@timer_action` / `@node_action` decorators, `NodeSettings` overlay eligibility, `ConnectionStatus`, and ordered frozen records |
| `timing_interface/registry.py` (`TimerRegistry`, `RegisteredTimerSpec`, `register_timer`) | Internal | Structural registration (`ctx.timer_registry`), `TimerMeta` / `@field_schema` / `NodeFieldOptions` extraction, and `@timer_action` / `@node_action` indexing |
| `timing_interface/_overlays.py` (`HeatOverlaySnapshot`, `ResolvedNodeOverlay`, `resolve_node_overlay`) | Internal | 6-tier `event.db` pilot/slot overlay resolution, baseline merge helpers, and registry-backed CRUD |
| `timing_interface/timer_manager.py` (`TimerInterfaceManager`, `_TimerSink`) | Internal | Contiguous `0..N-1` track indexing, per-instance `_TimerSink` dispatch, startup restoration, baseline + overlay layering, live UI binding lifecycle, and lifecycle error isolation |
| `timing_interface/_persistence.py` (`PersistedTimerRecord`, `TimerPersistenceSync`) | Internal | Transactional `system` DB persistence for timer instances/config/baseline settings and coalesced background sync for hardware-pushed updates |
| `timing_interface/_ui_bindings.py` (`TIMERS_PAGE_NAME`, `TimerBindingContext`, `TimerUIBinding`, `sync_timers_page_order`) | Internal | Owns per-timer depth-0/1 `LiveSchemaBinding`s, coalesced async node rebuilds, and `"timers"` page ordering under `SystemPerms.TIMERS_WRITE` |
| `pulsarity.api.timing` | Public | Re-exports the timing contract, `ConnectionStatus`, schema bases, emitter, and action decorators for plugins (pair with `pulsarity.api.fields` for `@field_schema` declarations) |

```mermaid
flowchart LR
    Plugin["Timer Plugin (@register_timer, asyncio)"]
    Registry["TimerRegistry (ctx.timer_registry)"]
    Fields["Typed Field Schemas (fields/)"]
    UIProj["UI Projection (user_interface/projection.py)"]
    Mgr["TimerInterfaceManager (Active Timers & Indexing)"]
    Sink["_TimerSink (Bound per-instance TimerEmitter)"]
    OnLap["_on_lap(FullLapData)"]
    OnSig["_on_signal(FullSignalData)"]
    RaceMgr["RaceManager (status_aware_*_record)"]
    FutureWS["Future Live Signal Stream (Pre-race & Live UI)"]

    Plugin -->|"registers class & async methods"| Registry
    Registry -->|"config, timer & node @field_schema"| Fields
    Fields -->|"live & form UI projection"| UIProj
    Mgr -->|"reads schema & instantiates"| Registry
    Mgr -->|"binds LiveSchemaBinding panels"| UIProj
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
    and tuple unpacking accidents. `FullLapData` carries `timer_identifier`
    (instance UUID hex) for rulesets, while `FullSignalData` stamps `timer_uid`
    (registered `TimerMeta.uid`) for portable signal calibration. `timer_mode`
    derives `PRIMARY` when `timer_index == 0` and `SPLIT` otherwise.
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

-   **Explicit `Protocol` registration (`registry.py`):**
    `ctx.timer_registry.register` (`TimerRegistry.register`) validates
    `TimerMeta`, `@field_schema` subclasses, `async def` methods, and action
    specs explicitly without `issubclass(..., TimerInterface)`.
-   **Contiguous track indexing:** `create_timer`, `remove_timer`, and
    `reorder_timers` (`async def`) keep `timer_index` contiguous (`0..N-1`) with
    no duplicate indices or orphaned `PRIMARY` slot. Startup failures roll back
    cleanly, and `shutdown()` flushes pending background persistence before
    isolating exceptions per timer.
-   **System-DB persistence & startup restoration (`_persistence.py`):**
    -   Timer instances (`uuid`, `uid`, track `index`), startup `TimerConfig`,
        baseline `TimerSettings`, and baseline per-node `NodeSettings` are
        persisted transactionally in `system.db` (`TimerInstance` and
        `TimerField`).
    -   `server_startup_workflow()` (`backend/pulsarity/_core/server.py`) calls
        `await ctx.timer_manager.restore_timers()` after `ctx.timer_manager.start()`. Missing plugin UIDs or failed
        `start()` calls log a warning/error, skip activating that timer for the
        session, and preserve its DB record; schema-evolution mismatches fall
        back to schema defaults (`ignore_invalid=True`).
    -   Hardware-pushed `notify_settings_changed()` and `notify_nodes_changed()`
        updates persist asynchronously via a coalesced per-timer
        `TimerPersistenceSync` coordinator. Saved `NODE` rows are preserved
        when a timer temporarily reports `0` nodes on disconnect, and saved
        baselines for late-discovered nodes are applied once when those nodes
        first appear.
-   **Per-pilot & per-slot `NodeSettings` overlays (`_overlays.py`):**
    -   `NodeSettings` fields opt in via `Annotated[T, NodeFieldOptions(overlay=...)]`
        (`OverlayScope.NONE` default, `PILOT`, or `PILOT_NODE`).
    -   `apply_overlays(snapshot)` and `clear_overlays()` layer
        `HeatOverlaySnapshot` overrides (`PilotTimerOverride` and
        `SlotTimerOverride`, retrieved by `RaceManager` from `event.db`) on
        top of `system.db` baselines in 6 ascending precedence tiers:
        `pilot("", -1)` < `pilot("", node_index)` (`PILOT_NODE` only) <
        `pilot(timer_uuid, -1)` < `pilot(timer_uuid, node_index)` (`PILOT_NODE`
        only) < `slot("")` < `slot(timer_uuid)`. Each tier deserializes and
        choice-filters independently so stale portable values fall back cleanly.
    -   Timers page UI (`TimerUIBinding`) and `TimerPersistenceSync` remain
        strictly baseline-backed (`entry.baselines`): `update_node_settings()`
        updates `system.db` + UI and pushes non-overlaid changes to hardware,
        while hardware `notify_nodes_changed()` merges only non-overlaid fields
        into `entry.baselines` (guarded by `entry.applying_overlay` during
        manager overlay pushes).
    -   `RaceManager.set_pilot_node_overrides()`,
        `delete_pilot_node_overrides()`, `set_slot_node_overrides()`, and
        `delete_slot_node_overrides()` validate against `TimerRegistry`
        (supporting offline writes) and call `apply_overlays()` to live-push
        when the affected pilot or slot is currently loaded.
-   **Bound `_TimerSink` & `3.14t`/`3.15t` thread guard:** Each timer receives a
    dedicated slotted `_TimerSink` that stamps `timer_identifier` (on laps),
    `timer_uid` (on signals), and live `timer_index`, drops late emissions after
    `deactivate()`, and raises `RuntimeError` if called from a non-event-loop
    thread.
-   **Live UI projection & sync hooks (`_ui_bindings.py`):**
    -   After `await instance.start()` succeeds, `create_timer()` projects a
        depth-0 `LiveSchemaBinding` for `timer_settings` + `timer_actions` and
        depth-1 child `LiveSchemaBinding`s for each node in `nodes` +
        `node_actions`, all guarded by `SystemPerms.TIMERS_WRITE` and
        mapped to the `"timers"` page. Binding failures roll back cleanly and
        shut down the timer with zero UI store leaks.
    -   `_on_settings_changed` syncs updated `timer_settings` into live fields,
        `_on_nodes_changed` syncs in place when the node count is unchanged,
        rebuilds child node trees synchronously in place when `NodeSettings` has
        no dynamic `ChoiceProvider`s, or schedules a coalesced async rebuild
        when dynamic providers are present, and `_on_connection_status_changed`
        disables or re-enables timer and node controls based on
        `ConnectionStatus.CONNECTED`.
    -   `reorder_timers()` updates `#N` section labels and reorders mapped root
        trees on `"timers"` with a single `UIETreeMappingUpdate`; `remove_timer()`
        and `shutdown()` call `ui_binding.detach()` (canceling pending node
        rebuilds and calling `timer_binding.unregister()`) for leak-free
        recursive teardown.
    -   `_on_signal` remains the single extension point for future live signal
        WebSocket streaming.
