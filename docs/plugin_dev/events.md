# System Events

> [!NOTE]
> This guide is a work in progress. See {py:mod}`pulsarity.api.events` for the
> event callback registration API reference.

## Registering Async Callbacks

Event callbacks registered with
{py:meth}`~pulsarity.api.plugin.PluginRegistry.on_event` or
{py:func}`~pulsarity.api.events.register_event_callback` must be `async def`
coroutine functions (or `functools.partial` wrapping one). Registering a
synchronous function raises `TypeError`, and registering the same callback twice
for the same `EventID` raises `ValueError`.

-   Callbacks within each priority tier run **concurrently** via an
    `asyncio.TaskGroup`, and each callback receives its own shallow copy of the
    public event data dictionary merged with its `default_kwargs`.
-   If a callback needs to run blocking I/O (such as serial or synchronous HTTP
    calls), offload it with `await asyncio.to_thread(...)`.
-   If a callback needs to run CPU-bound synchronous work, offload it with
    `await` {py:func}`~pulsarity.api.utils.run_in_compute_pool`.
-   Registered functions and bound methods can be removed later with
    {py:func}`~pulsarity.api.events.unregister_event_callback`.

## Callback Priority Tiers & Ordering

Use {py:class}`~pulsarity.api.events.CallbackPriority` to separate
latency-sensitive local hardware actions from heavier secondary listeners:

-   `CallbackPriority.CRITICAL`: Runs first with eager dispatch in background
    events (executing synchronously up to the first `await` when the event
    fires). All `CRITICAL` callbacks complete concurrently inside a strict
    tier barrier before any `NORMAL` callback starts.
-   `CallbackPriority.NORMAL` (default): Runs concurrently after all `CRITICAL`
    callbacks have finished or timed out, deferred to the event loop.

```python
from pulsarity.api.events import CallbackPriority, EventID
from pulsarity.api.plugin import PluginMeta, PluginRegistry

PLUGIN_META = PluginMeta(namespace="my_plugin", display_name="My Plugin")
registry = PluginRegistry(PLUGIN_META)


@registry.on_event(
    EventID.EVENT_RACE_START,
    priority=CallbackPriority.CRITICAL,
)
async def trigger_start_gate(data: dict[str, object]) -> None:
    """Drop the physical starting gate immediately on race start."""
    ...
```

### Isolation and Timeouts

-   **Per-callback error isolation:** An unhandled exception in one callback
    is logged and never prevents sibling `CRITICAL` callbacks or `NORMAL`
    callbacks from running.
-   **`CRITICAL` safety timeout:** Background event dispatches enforce a
    default 1.0-second per-callback timeout on `CRITICAL` callbacks so a stalled
    critical listener cannot starve `NORMAL` callbacks.

## Race Lifecycle State Guarantees

`RaceStateManager` commits its internal `RaceStatus`, monotonic timestamps, and
scheduled next-state timers *before* dispatching any race lifecycle event
(`EVENT_RACE_STAGE`, `EVENT_RACE_START`, `EVENT_RACE_FINISH`,
`EVENT_RACE_STOP`, `EVENT_RACE_PAUSE`, `EVENT_RACE_RESUME`). Both `CRITICAL`
and `NORMAL` callbacks querying `race_manager.status` or timestamp accessors
such as `get_race_start_time()` are guaranteed to observe consistent post-transition
state.

## Best Practices for Latency-Sensitive Listeners

-   **Reserve `CRITICAL` for fast, local triggers:** Use
    `CallbackPriority.CRITICAL` for GPIO drop gates, buzzers, LED controllers,
    or local serial/UDP writes that must happen immediately on race start.
-   **Keep `NORMAL` for heavier fan-out:** Leave database logging, webhooks,
    analytics, and UI notifications at `CallbackPriority.NORMAL` so they never
    compete with or delay critical hardware triggers.
-   **Avoid long awaits in `CRITICAL`:** Perform only the minimal immediate
    hardware trigger in the `CRITICAL` callback and offload any follow-up work
    to a background task or a separate `NORMAL` callback.

## Available `EventID` Values

`pulsarity.api.events.EventID` is a Protocol Buffer enum (defined in
`protobuf/websocket.proto`) used when registering callbacks with
{py:meth}`~pulsarity.api.plugin.PluginRegistry.on_event` or
{py:func}`~pulsarity.api.events.register_event_callback`:

-   **System events:** `EVENT_HEARTBEAT`, `EVENT_PERMISSIONS_UPDATE`,
    `EVENT_STARTUP`, `EVENT_SHUTDOWN`, `EVENT_RESTART`,
    `EVENT_UI_ELEMENT_UPDATE`, `EVENT_UI_MAPPING_UPDATE`
-   **Race sequence:** `EVENT_RACE_SCHEDULE`, `EVENT_RACE_STAGE`,
    `EVENT_RACE_START`, `EVENT_RACE_FINISH`, `EVENT_RACE_STOP`,
    `EVENT_RACE_PAUSE`, `EVENT_RACE_RESUME`
-   **Database objects:** `EVENT_PILOT_ADD`, `EVENT_PILOT_ALTER`,
    `EVENT_PILOT_DELETE`
