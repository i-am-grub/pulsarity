# Plugin Testing Harness & Contract Assertions

External plugin repositories can test timers, rulesets, schemas, and event
callbacks without starting Granian or SQLite by using
{py:mod}`pulsarity.api.testing`. Installing `pulsarity` also registers the
`pulsarity_context` `pytest` fixture via the `pytest11` entry point and
initializes missing registries before test collection so import-time decorators
succeed.

## Isolated Test Context

Use the `pulsarity_context` `pytest` fixture or
{py:func}`~pulsarity.api.testing.plugin_test_context` context manager (sync or
async) to run tests against clean, isolated registries without touching global
runtime state:

```python
from pulsarity.api.localization import LocalizationPack, register_localizations
from pulsarity.api.testing import (
    PluginTestContext,
    assert_valid_ruleset,
    plugin_test_context,
)


def test_with_fixture(pulsarity_context: PluginTestContext) -> None:
    l10n = register_localizations(
        "my_plugin",
        en_us=LocalizationPack(messages={"ruleset_name": "My Ruleset"}),
    )
    assert pulsarity_context.has_localization_key(l10n.key("ruleset_name"))


async def test_with_async_context() -> None:
    async with plugin_test_context() as test_ctx:
        assert test_ctx.registered_timers == ()
```

`async with plugin_test_context()` automatically drains background tasks on
exit. Inside an `async def` test using the sync `pulsarity_context` fixture,
call `await pulsarity_context.drain_background_tasks()` before asserting on
background event callbacks.

## Recording Timer Emitter

{py:class}`~pulsarity.api.testing.RecordingTimerEmitter` implements
{py:class}`~pulsarity.api.timing.TimerEmitter` in memory, recording emitted
laps, signals, connection status transitions, and change notifications:

```python
from pulsarity.api.testing import RecordingTimerEmitter
from pulsarity.api.timing import ConnectionStatus


async def test_timer_emits_laps() -> None:
    emitter = RecordingTimerEmitter(enforce_thread_affinity=True)
    timer = MyTimer(MyTimerConfig(), emitter)

    await timer.start()
    try:
        await emitter.wait_for_status(ConnectionStatus.CONNECTED)
        assert emitter.last_status is ConnectionStatus.CONNECTED
    finally:
        await timer.shutdown()
```

Pass `enforce_thread_affinity=True` to catch accidental calls to
`TimerEmitter` methods from worker threads instead of the event-loop thread.

## Race Driver

{py:class}`~pulsarity.api.testing.RaceDriver` steps any
{py:class}`~pulsarity.api.ruleset.RaceRuleset` through `stage()`, `start()`,
`record_lap()`, optional overtime, and `finish()`:

```python
from pulsarity.api.testing import RaceDriver, RacePhase


def test_my_ruleset() -> None:
    driver = RaceDriver(MyRuleset, race_time_sec=60, overtime_sec=10)
    driver.stage().start()
    driver.record_laps([(0, 12_500), (1, 11_800), (0, 24_900)])
    results = driver.finish()

    assert driver.phase is RacePhase.FINISHED
    assert results[0].slots == (0,)
```

## Event Dispatcher

Use `pulsarity_context.events` (or
{py:class}`~pulsarity.api.testing.EventDispatcher`) to trigger typed
{py:class}`~pulsarity.api.events.EventID` events against callbacks registered
in the isolated context:

```python
from pulsarity.api.events import EventID, register_event_callback
from pulsarity.api.testing import PluginTestContext


async def test_event_callback(pulsarity_context: PluginTestContext) -> None:
    seen: list[int] = []

    async def on_pilot_add(data: dict[str, object]) -> None:
        seen.append(int(data["pilot_id"]))  # type: ignore[arg-type]

    register_event_callback(on_pilot_add, EventID.EVENT_PILOT_ADD)
    await pulsarity_context.events.dispatch(EventID.EVENT_PILOT_ADD, pilot_id=7)
    assert seen == [7]
```

## Built-in Contract Assertions

Run the built-in contract checks to verify your plugin components satisfy
Pulsarity's runtime invariants:

1.  {py:func}`~pulsarity.api.testing.assert_valid_field_schema`: Validates
    `@field_schema` registration, `en-us` localization keys, and
    serialize/deserialize round-trips.
2.  {py:func}`~pulsarity.api.testing.assert_valid_timer_interface`: Verifies
    `TimerMeta`, async method and action signatures, schema round-trips,
    localization keys, `start()` / `apply_*()` / `shutdown()` lifecycle,
    `ConnectionStatus.DISCONNECTED` on shutdown, and zero leaked tasks.
3.  {py:func}`~pulsarity.api.testing.assert_valid_ruleset`: Verifies
    `RulesetMeta`, synchronous method signatures, schema round-trips,
    localization keys, and a sample race lifecycle via `RaceDriver`.

```python
from pulsarity.api.testing import (
    PluginTestContext,
    assert_valid_ruleset,
    assert_valid_timer_interface,
)


async def test_plugin_contracts(pulsarity_context: PluginTestContext) -> None:
    _ = pulsarity_context
    await assert_valid_timer_interface(MyTimer)
    assert_valid_ruleset(MyRuleset)
```

## See also

-   [Hardware Timing Interfaces](timing.md)
-   [Custom Race Rulesets](ruleset.md)
-   [Typed Field Schemas](fields.md)
-   [System Events](events.md)
