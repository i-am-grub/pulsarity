# System Events

> [!NOTE]
> This guide is a work in progress. See {py:mod}`pulsarity.api.events` for the
> event callback registration API reference.

## Registering Async Callbacks

Event callbacks registered with
{py:func}`~pulsarity.api.events.register_event_callback` or
{py:func}`~pulsarity.api.events.register_as_callback` must be `async def`
coroutine functions (or `functools.partial` wrapping one). Registering a
synchronous function raises `TypeError`, and registering the same callback twice
for the same `EventID` raises `ValueError`.

-   Callbacks for an event run **concurrently** via an `asyncio.TaskGroup`, and
    each callback receives its own shallow copy of the public event data
    dictionary merged with its `default_kwargs`.
-   If a callback needs to run blocking I/O (such as serial or synchronous HTTP
    calls), offload it with `await asyncio.to_thread(...)`.
-   If a callback needs to run CPU-bound synchronous work, offload it with
    `await` {py:func}`~pulsarity.api.utils.run_in_compute_pool`.
-   Registered functions and bound methods can be removed later with
    {py:func}`~pulsarity.api.events.unregister_event_callback`.

## Available `EventID` Values

`pulsarity.api.events.EventID` is a Protocol Buffer enum (defined in
`protobuf/websocket.proto`) used when registering callbacks with
{py:func}`~pulsarity.api.events.register_event_callback` or
{py:func}`~pulsarity.api.events.register_as_callback`:

-   **System events:** `EVENT_HEARTBEAT`, `EVENT_PERMISSIONS_UPDATE`,
    `EVENT_STARTUP`, `EVENT_SHUTDOWN`, `EVENT_RESTART`,
    `EVENT_UI_ELEMENT_UPDATE`, `EVENT_UI_MAPPING_UPDATE`
-   **Race sequence:** `EVENT_RACE_SCHEDULE`, `EVENT_RACE_STAGE`,
    `EVENT_RACE_START`, `EVENT_RACE_FINISH`, `EVENT_RACE_STOP`,
    `EVENT_RACE_PAUSE`, `EVENT_RACE_RESUME`
-   **Database objects:** `EVENT_PILOT_ADD`, `EVENT_PILOT_ALTER`,
    `EVENT_PILOT_DELETE`
