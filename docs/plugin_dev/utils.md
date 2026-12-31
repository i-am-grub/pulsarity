# Plugin Utilities

`pulsarity.api.utils` provides general-purpose runtime helpers and data
structures for Pulsarity plugins.

## Offloading CPU-Bound Work (`run_in_compute_pool`)

Pulsarity runs live race timing and event dispatch on its main `asyncio` event
loop. Never perform CPU-intensive or blocking synchronous work directly inside
`async def` callbacks.

-   Use {py:func}`~pulsarity.api.utils.run_in_compute_pool` for CPU-bound or
    immutable synchronous work (such as heavy scoring, cryptography, or data
    transformations). It preserves `contextvars` and executes on Pulsarity's
    bounded server compute thread pool.
-   Use `asyncio.to_thread()` for blocking I/O (such as serial ports or
    synchronous HTTP clients) so I/O-waiting calls do not occupy compute-pool
    workers.

```python
from pulsarity.api.utils import run_in_compute_pool


def _compute_checksum(payload: bytes, *, rounds: int) -> str: ...


async def on_data(payload: bytes) -> str:
    return await run_in_compute_pool(_compute_checksum, payload, rounds=4)
```

## Scheduling Coroutines from Threads (`run_coroutine_from_thread`)

Use {py:func}`~pulsarity.api.utils.run_coroutine_from_thread` when a background
thread needs to schedule a coroutine on Pulsarity's main `asyncio` event loop.

> [!WARNING]
> Never call `.result()` on the returned `Future` from the event loop thread
> itself (which deadlocks the loop), and avoid blocking compute-pool workers
> waiting on coroutines that submit work back into the compute pool.

## Sorted Mapping (`ValueSortedDict`)

{py:class}`~pulsarity.api.utils.ValueSortedDict` is a `dict` subclass whose
keys, values, and items views stay ordered by value using `bisect` insertion.
