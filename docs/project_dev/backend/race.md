# Race Management, State Machine & Rulesets

`backend/pulsarity/_core/race/` manages the race finite state machine, active
ruleset lifecycle, lap and signal ingestion, metric calculation, and database
persistence. Ruleset custom field schemas build on [Typed Field
Schemas](fields.md). External and built-in rulesets extend this subsystem
through the public `pulsarity.api.ruleset` boundary rather than importing
`_core.race` directly.

## Subsystem Overview & Boundaries

| Module / Type | Scope | Responsibility |
| :--- | :--- | :--- |
| `manager.py` (`RaceManager`) | Internal | Coordinates `RaceStateManager`, active `RaceRuleset`, signal history, and `event_db` persistence |
| `_state.py` (`RaceStateManager`, `RaceStatus`) | Internal | Enforces state transitions, event-loop timers, race clock calculation, and server event emission |
| `ruleset.py` (`RulesetRegistry`, `RaceRuleset`, `SafeRaceFormat`, `SlotResult`) | Internal | Registers `RaceRuleset`-conforming classes by `uid` on `ctx.ruleset_registry`, validates `@field_schema` format fields, and defines the structural scoring `Protocol` |
| `metrics.py` (`calculate_*`, `CombinedMetrics`, `ConsecutiveMetric`) | Internal | Pure functions calculating lap counts, totals, averages, fastest laps, and consecutive windows |
| `pulsarity.api.ruleset` (`SoloRuleset`, `SoloLapsManager`, `SoloRulesetFields`) | Public | Re-exports core ruleset/metric primitives and provides solo-racing convenience classes for plugins (pair with `pulsarity.api.fields` for custom schemas) |

```mermaid
flowchart LR
    Timer["timing_interface/ (TimerInterfaceManager)"]
    RaceMgr["race/manager.py (RaceManager)"]
    State["race/_state.py (RaceStateManager)"]
    Ruleset["race/ruleset.py (RaceRuleset / Manager)"]
    Fields["fields/ (@field_schema & Validation)"]
    UIProj["user_interface/ (SchemaFormProjection)"]
    Events["events/ (EventBroker)"]
    DB["database/ (RaceFormat, Lap, SignalHistory)"]
    API["pulsarity.api.ruleset"]
    Native["_native/rulesets/ & External Plugins"]

    Timer -->|"FullLapData / FullSignalData"| RaceMgr
    DB -->|"RaceFormat"| RaceMgr
    RaceMgr -->|"delegates transitions & clock"| State
    RaceMgr -->|"instantiates & forwards laps"| Ruleset
    RaceMgr -->|"bulk_create(Lap, SignalHistory)"| DB
    Ruleset -->|"RulesetCustomFields validation"| Fields
    Fields -.->|"planned RaceFormat form projection"| UIProj
    State -->|"trigger_background(Race*)"| Events
    API -->|"wraps"| Ruleset
    Native -->|"imports & @register_ruleset"| API
```

---

## Race State Machine (`_state.py`)

`RaceStatus` (`@unique`, `Enum`) defines seven atomic states and four boolean
grouping properties used for state guards:

| Member / Property | States | Meaning |
| :--- | :--- | :--- |
| `READY` | Atomic | Idle; ready to schedule a new race |
| `SCHEDULED` | Atomic | Race scheduled via `schedule_race()`, awaiting `assigned_start` |
| `STAGING` | Atomic | Pre-start staging countdown active |
| `RACING` | Atomic | Main race duration active; recording laps and signals |
| `OVERTIME` | Atomic | Main duration elapsed; overtime window active |
| `PAUSED` | Atomic | Race timer paused; laps and signals ignored |
| `STOPPED` | Atomic | Race finished; ready for persistence or `reset()` |
| `is_underway` | `RACING`, `OVERTIME` | Active statuses where laps and signals are recorded |
| `is_finished` | `OVERTIME`, `STOPPED` | Post-main-race statuses |
| `is_prerace` | `READY`, `SCHEDULED`, `STAGING` | Statuses before `RACING` begins (`get_race_time()` returns `0.0`) |
| `is_preparation` | `SCHEDULED`, `STAGING` | Pre-start scheduled statuses (early `stop_race()` resets to `READY`) |

### State Transitions

```mermaid
stateDiagram-v2
    [*] --> READY
    READY --> SCHEDULED : "schedule_race(format_, assigned_start)"
    SCHEDULED --> STAGING : "_stage() at assigned_start [RaceStage]"
    SCHEDULED --> READY : "stop_race() (clears records) [RaceStop]"
    STAGING --> RACING : "_start() after stage delay [RaceStart]"
    STAGING --> READY : "stop_race() (clears records) [RaceStop]"
    RACING --> OVERTIME : "_finish() if overtime_sec != 0 [RaceFinish]"
    RACING --> STOPPED : "_finish() if overtime_sec == 0 [RaceFinish, RaceStop]"
    RACING --> STOPPED : "stop_race() [RaceFinish, RaceStop]"
    RACING --> PAUSED : "pause_race() [RacePause]"
    OVERTIME --> STOPPED : "_stop() or stop_race() [RaceStop]"
    OVERTIME --> PAUSED : "pause_race() [RacePause]"
    PAUSED --> RACING : "resume_race() if unlimited or time < race_time_sec [RaceResume]"
    PAUSED --> OVERTIME : "resume_race() if time >= race_time_sec [RaceResume]"
    PAUSED --> STOPPED : "stop_race() [RaceFinish? + RaceStop]"
    STOPPED --> READY : "reset()"
```

### Timer Scheduling & Event Emission

`RaceStateManager` schedules transitions on `ctx.evt_loop` using a single
`TimerHandle` (`_program_handle`):

1.  **`schedule_race(format_, assigned_start)`:** Requires `status is
    RaceStatus.READY` and `assigned_start >= ctx.evt_loop.time()` (raises
    `RuntimeError` or `ValueError` otherwise). Computes:

    ```python
    _random_delay = format_.random_stage_delay * rng.random() * 0.001
    start_delay = format_.stage_time_sec + _random_delay
    start_time = assigned_start + start_delay
    ```

    where `rng` is `secrets.SystemRandom()`. Schedules
    `ctx.evt_loop.call_at(assigned_start, self._stage, start_time)` and sets
    status to `SCHEDULED`.
2.  **`_stage(start_time)`:** Sets `STAGING`, schedules
    `ctx.evt_loop.call_at(start_time, self._start, start_time)`, and emits
    `RaceStage` with `stage_start_ms`, `target_start_ms`, `stage_time_sec`, and
    `random_stage_delay_ms` (in server monotonic milliseconds).
3.  **`_start(scheduled_start_time)`:** Sets `RACING`, records
    `last_start_wakeup_drift_ms` as `(actual_start - scheduled_start_time) *
    1000.0`, logs the drift at `INFO`, and emits a `WARNING` if drift exceeds
    `general.race_start_drift_warn_ms` (default `10.0` ms). Emits `RaceStart`
    and, if `not self._format.unlimited_time`, schedules
    `ctx.evt_loop.call_later(self._format.race_time_sec, self._finish)`. When
    `unlimited_time` is `True`, `_program_handle` is `None` until `pause_race()`
    or `stop_race()` is called.
4.  **`_finish()`:** Emits `RaceFinish` and branches on `overtime_sec`:
    -   `overtime_sec > 0`: Schedules `ctx.evt_loop.call_later(overtime_sec,
        self._stop)` and enters `OVERTIME`.
    -   `overtime_sec == 0`: Calls `_stop()` immediately.
    -   `overtime_sec < 0`: Sets `_program_handle = None` and enters unlimited
        `OVERTIME` until `stop_race()` is called.
5.  **`pause_race()` & `resume_race()`:** `pause_race()` (valid only when
    `is_underway`) emits `RacePause`, transitions to `PAUSED`, and cancels
    `_program_handle`. `resume_race()` (valid only in `PAUSED`) inspects
    `_race_records` for the prior underway state, restores `RACING` or
    `OVERTIME` (rescheduling `_finish` or `_stop` using the remaining duration
    from `get_race_time()`, or leaving `_program_handle` unset when
    `unlimited_time` is `True` or `overtime_sec < 0`), and emits `RaceResume`.
6.  **`stop_race()`:** Cancels `_program_handle`. When `is_preparation`,
    resets to `READY`, clears `_race_records`, and emits `RaceStop` so clients
    cancel pre-scheduled staging cues. In
    `RACING` (or `PAUSED` from `RACING`), emits `RaceFinish` then `RaceStop`;
    in `OVERTIME` (or `PAUSED` from `OVERTIME`), emits `RaceStop`; transitions
    to `STOPPED`.

> **Note:** Every `_set_status()` call appends `_RaceEventRecord(status,
> ctx.evt_loop.time())` and invalidates `_duration_cache`. `get_race_time()`
> sums active `RACING`/`OVERTIME` intervals while excluding `PAUSED` time.

### Wakeup Jitter Benchmark

Use the built-in benchmark harness
(`backend/pulsarity/_scripts/benchmark_race_start_jitter.py`) to measure
`p50`/`p95`/`p99` race-start wakeup drift under simulated WebSocket and timer
signal traffic on target hardware:

```bash
uv run pulsarity benchmark race-start-jitter --iterations 25
```

---

## Race Lifecycle & Data Flow (`manager.py`)

`RaceManager` (instantiated as `ctx.race_manager`) owns `_state`
(`RaceStateManager`), `_save_lock` (`asyncio.Lock`), `_signal_data`
(`defaultdict(_SignalHistory)` keyed by `_SignalKey(node_index, timer_index,
timer_uid)`), `_ruleset` (`RaceRuleset | None`), and `_heat_snapshot`
(`HeatOverlaySnapshot | None`).

### Heat Loading & Scheduling

-   **`await load_heat(heat_id)` / `await unload_heat()`:** Require
    `status is RaceStatus.READY`. `load_heat()` retrieves the
    `HeatOverlaySnapshot` (slot bindings and `event.db` overrides) into
    `_heat_snapshot` and pushes it to active timers via
    `ctx.timer_manager.apply_overlays(snapshot)`. `unload_heat()` clears
    `_heat_snapshot` and reverts active timers to `system.db` baselines via
    `ctx.timer_manager.clear_overlays()`.
-   **`set_pilot_node_overrides()` / `delete_pilot_node_overrides()` /
    `set_slot_node_overrides()` / `delete_slot_node_overrides()`:** Persist
    `event.db` overrides via `_overlays.py` and, if the affected pilot or slot
    is in `_heat_snapshot`, reload the snapshot and call
    `ctx.timer_manager.apply_overlays(...)`.
-   **`schedule_race(format_: RaceFormat, assigned_start: float)`:** Verifies
    `status is RaceStatus.READY`, resolves the ruleset class via
    `ctx.ruleset_registry.get(format_.ruleset_id)`, builds an immutable
    `SafeRaceFormat.from_format(format_)`, instantiates
    `self._ruleset = ruleset(safe_format)`, and delegates timing to
    `self._state.schedule_race()`.
-   **`status_aware_lap_record(slot, record)` /
    `status_aware_signal_record(record)`:** Gate incoming timer data on
    `self.status.is_underway`. When underway, laps are forwarded to
    `self._ruleset.add_lap_record(slot, record)` and signals are appended to
    `self._signal_data[_SignalKey(...)]`.
-   **Manual adjustments:** `add_lap_record(slot, record)` and
    `remove_lap_record(slot, key)` (which translates `KeyError` into
    `ValueError`) require an active `_ruleset`.

### Persistence & Reset

-   **`await save_race_data()`:** Runs only when `self._state.status is
    RaceStatus.STOPPED` and raises `RuntimeError` if `_heat_snapshot is None`.
    Acquires `self._save_lock` and runs `_save_lap_data()` and
    `_save_signal_data()` concurrently inside an `asyncio.TaskGroup`:
    -   `_save_lap_data()` maps `lap.node_index` through
        `_heat_snapshot.slots_by_node` (skipping unslotted lanes) and calls
        `Lap.bulk_create(..., batch_size=25)`.
    -   `_save_signal_data()` maps `node_index` through
        `_heat_snapshot.slots_by_node`, sorts each `_SignalHistory` by `millis`
        via `_sort_history()`, serializes it into `database_pb2.SignalHistory`,
        and calls `SignalHistory.bulk_create(..., batch_size=5)` with
        `timer_uid`.
-   **`await reset()`:** Requires `RaceStatus.STOPPED` and acquires
    `self._save_lock` (preventing reset mid-save) before calling
    `self._state.reset()`, clearing `self._ruleset = None`, and calling
    `self._signal_data.clear()`. `_heat_snapshot` is preserved across `reset()`
    so operators can re-run the heat or swap/unload cleanly while `READY`.

---

## Ruleset Registry & Scoring (`ruleset.py` & `metrics.py`)

### Registration & Format Safety (`ruleset.py`)

-   **`RulesetRegistry` & `@register_ruleset`:** Registers concrete classes
    conforming to the `RaceRuleset` `Protocol` on `ctx.ruleset_registry`
    (`dict[str, type[RaceRuleset[Any, Any]]]`) keyed by
    `ruleset_class.__meta__.uid` using explicit runtime contract validation
    (without calling `issubclass` on the `Protocol`). Rejecting non-classes,
    abstract classes or `Protocol` definitions, missing/invalid `RulesetMeta`,
    non-`@field_schema` or non-`RulesetCustomFields` field classes, non-`LocalizationKey`
    `display_name_key` / `description_key`, and missing/unimplemented protocol
    methods raises `TypeError`; blank `uid` raises `ValueError`; duplicate `uid`s
    raise `RuntimeError`.
    `register_ruleset` is a PEP 695 generic preserving the concrete ruleset
    class type. `ctx.ruleset_registry.get(uid)` raises `KeyError` if missing.
-   **`RulesetMeta` & `RulesetCustomFields`:** `RulesetMeta(uid=...,
    display_name_key=..., description_key=None, fields=RulesetCustomFields)`
    is a keyword-only frozen dataclass binding a unique `uid` and
    `LocalizationKey`s to a `@field_schema` subclass of `RulesetCustomFields`
    (which extends `FieldSchema`; see [Typed Field Schemas](fields.md)).
-   **`SafeRaceFormat[T]`:** Immutable `NamedTuple` (`stage_time_sec`,
    `random_stage_delay`, `unlimited_time`, `race_time_sec`, `overtime_sec`,
    `fields: T`) with `overtime_enabled` (`not self.unlimited_time and
    self.overtime_sec != 0`). `SafeRaceFormat.from_format(format_)` coerces
    and validates persisted `RulesetField` rows (including `EnumFieldSpec`
    members) via `deserialize_schema_values(..., ignore_invalid=True)` and
    `build_schema_instance(..., ignore_invalid=True)` from
    [Typed Field Schemas](fields.md), rejecting invalid types (including `bool`
    for `int` fields), constraint violations, and stale persisted keys so schema
    defaults apply.
-   **`RaceRuleset[T, U]` (`Protocol`) & `SlotResult[T]`:** Structural
    `typing.Protocol` requiring `__meta__: ClassVar[RulesetMeta]` plus
    `__init__`, `add_lap_record`, `remove_lap_record`, `is_slot_done`,
    `all_slots_finished`, `get_race_results`, `get_slot_result`, and
    `get_laps_iterable`. Results are returned as `SlotResult(position, slots,
    data)` instances ordered by `position`.

### Metric Helpers (`metrics.py`)

All helpers in `metrics.py` are pure functions operating on `FullLapData`
sequences (frozen, ordered, keyword-only dataclasses defined in
`timing_interface/timer_interface.py` and re-exported by
`pulsarity.api.ruleset`). They are **not** lap-timestamp aware (callers must pass
chronologically sorted `sorted_lap_data`). When `holeshot=True`, the first
crossing is treated as the start trigger rather than a completed lap.

| Function | Return Type | Purpose |
| :--- | :--- | :--- |
| `calculate_num_laps(lap_data, holeshot)` | `int` | Count of completed laps (clamped to `>= 0`) |
| `calculate_total_time_ms(sorted_lap_data, holeshot)` | `int` | Elapsed time in ms (last lap minus first if `holeshot`) |
| `calculate_average_lap_time_ms(sorted_lap_data, holeshot)` | `int \| None` | Integer-divided average lap time in ms |
| `calculate_fastest_time_ms(sorted_lap_data, holeshot)` | `int \| None` | Minimum delta between consecutive crossings |
| `calculate_fastest_consecutive_metric(sorted_lap_data, holeshot, consec_laps)` | `ConsecutiveMetric \| None` | Fastest consecutive laps window (up to `consec_laps` laps) |
| `calculate_combined_metrics(sorted_lap_data, holeshot, consec_laps)` | `CombinedMetrics \| None` | Single-pass calculation of all six metrics above |

### Public Plugin Boundary (`backend/pulsarity/api/ruleset.py`)

External plugins and built-in rulesets must import from `pulsarity.api.ruleset`
(and `pulsarity.api.fields` for `@field_schema` / `*_field()` declarations)
rather than `pulsarity._core.race`. In addition to re-exporting `RaceRuleset`,
`RulesetCustomFields`, `RulesetMeta`, `SafeRaceFormat`, `SlotResult`,
`register_ruleset`, `FullLapData`, `TimerMode`, and all `metrics.py` helpers,
`pulsarity.api.ruleset` provides:

-   **`SoloLapsManager`:** Categorizes `FullLapData` into `ValueSortedDict`
    buckets by `TimerMode` (`PRIMARY` vs `SPLIT`) and overtime threshold
    (`lap.millis > race_time_sec * 1000`), caches `CombinedMetrics` and
    `build_score()`, and implements rich comparison operators for ranking.
-   **`SoloRulesetFields`:** `@field_schema` subclass of `RulesetCustomFields`
    with `holeshot: bool = bool_field(default=False, display_name="Holeshot")`
    and `consecutive: int = int_field(default=3, display_name="Consecutive
    Laps", min=1)`.
-   **`SoloRuleset[T, U]`:** Optional convenience base class implementing
    `RaceRuleset[T, SoloResultData]` that manages per-slot `SoloLapsManager`
    instances, ranks slots by score (handling ties), and caches
    `SlotResult[SoloResultData]`.

---

## Adding or Modifying a Ruleset or Race Behavior

1.  **New solo ruleset:** Import `SoloRuleset`, `SoloLapsManager`,
    `SoloRulesetFields`, `RulesetMeta`, `SafeRaceFormat`, and `register_ruleset`
    from `pulsarity.api.ruleset` (plus `field_schema` and typed `*_field()`
    specifiers from `pulsarity.api.fields` if adding custom fields). Subclass
    `SoloLapsManager`
    (implementing `build_score()`), subclass `SoloRuleset` with
    `__meta__: ClassVar[RulesetMeta] = RulesetMeta(uid=...,
    display_name_key=..., fields=...)`, and
    decorate with `@register_ruleset`. Built-in rulesets live in
    `backend/pulsarity/_native/rulesets/` (see `most_laps.py` and
    `first_to_lap.py` for examples) and are auto-imported at startup.
2.  **Custom multi-slot or non-solo ruleset:** Implement the structural
    `RaceRuleset` `Protocol` directly (no base-class inheritance required) with
    `__meta__: ClassVar[RulesetMeta]` and a `@field_schema` subclass of
    `RulesetCustomFields`, then decorate with `@register_ruleset`.
3.  **Modifying race state or persistence:** Keep state transitions in
    `backend/pulsarity/_core/race/_state.py` and data/ORM coordination in
    `backend/pulsarity/_core/race/manager.py` without breaking
    `pulsarity.api.ruleset`.
4.  **Add or update tests:** Add state-machine tests in
    `tests/test_race/test_state.py`, manager tests in
    `tests/test_race/test_manager.py`, and ruleset/metric tests under
    `tests/test_race/test_ruleset/`. Note that `tests/conftest.py` resets
    `ctx.ruleset_registry` for every test.
5.  **Verify:** Run `uv run ruff format --check --diff`, `uv run ruff check`,
    `uv run ty check`, and `uv run pytest`.
