"""Built-in contract assertions for Pulsarity plugins."""

from __future__ import annotations

import annotationlib
import asyncio
import inspect
from collections.abc import Sequence
from typing import Any, NoReturn

from pulsarity._core import ctx
from pulsarity._core.fields import (
    ChoiceFieldSpec,
    FieldSchema,
    build_schema_instance,
    deserialize_schema_values,
    get_field_specs,
    is_field_schema,
    serialize_schema_values,
)
from pulsarity._core.fields.specs import is_choice_provider
from pulsarity._core.localization import LocalizationKey, LocalizationRegistry
from pulsarity._core.plugins.contract import PluginMeta, PulsarityPlugin
from pulsarity._core.race.ruleset import (
    RaceRuleset,
    RulesetCustomFields,
    RulesetRegistry,
    SlotResult,
)
from pulsarity._core.testing._fakes import RaceDriver, RecordingTimerEmitter
from pulsarity._core.timing_interface.registry import (
    RegisteredTimerSpec,
    TimerRegistry,
)
from pulsarity._core.timing_interface.timer_interface import (
    ConnectionStatus,
    FullLapData,
    NodeSettings,
    TimerConfig,
    TimerInterface,
    TimerSettings,
)

_RULESET_METHOD_SIGNATURES: tuple[tuple[str, tuple[object, ...]], ...] = (
    (
        "add_lap_record",
        (
            0,
            FullLapData(
                millis=1000,
                node_index=0,
                timer_identifier="contract",
                timer_index=0,
            ),
        ),
    ),
    ("remove_lap_record", (0, 0)),
    ("is_slot_done", (0,)),
    ("all_slots_finished", ()),
    ("get_race_results", ()),
    ("get_slot_result", (0,)),
    ("get_laps_iterable", ()),
)


def _fail(msg: str) -> NoReturn:
    """Raise `AssertionError` with a contract failure message."""
    raise AssertionError(msg)


def _require_localization_registry() -> LocalizationRegistry:
    """Return `ctx.localization_registry` or raise `AssertionError`."""
    registry = getattr(ctx, "localization_registry", None)

    if not isinstance(registry, LocalizationRegistry):
        _fail(
            "ctx.localization_registry is not initialized; enter "
            "plugin_test_context() or pass check_localizations=False"
        )

    return registry


def _assert_localization_key_present(
    registry: LocalizationRegistry,
    key: object,
    *,
    label: str,
) -> None:
    """Assert that a `LocalizationKey` is registered in `en-us`."""
    if isinstance(key, LocalizationKey) and not registry.has_default_message(key):
        _fail(f"Missing en-us localization entry for {label} key '{key.qualified}'")


def _assert_schema_localizations(
    schema_cls: type[FieldSchema],
    registry: LocalizationRegistry,
) -> None:
    """Assert that all localization keys declared on `schema_cls` exist in `en-us`."""
    schema_name = schema_cls.__name__

    for field_name, spec in get_field_specs(schema_cls).items():
        _assert_localization_key_present(
            registry,
            spec.display_name,
            label=f"{schema_name}.{field_name}.display_name_key",
        )

        if spec.description is not None:
            _assert_localization_key_present(
                registry,
                spec.description,
                label=f"{schema_name}.{field_name}.description_key",
            )

        if isinstance(spec, ChoiceFieldSpec) and not is_choice_provider(spec.choices):
            for idx, choice in enumerate(spec.choices):
                _assert_localization_key_present(
                    registry,
                    choice.label,
                    label=f"{schema_name}.{field_name}.choices[{idx}]",
                )


def _assert_bindable_method(
    cls: type[Any],
    method_name: str,
    sample_args: tuple[object, ...],
    *,
    expect_async: bool,
) -> None:
    """Assert `cls.method_name` has the expected async-ness and parameter binding."""
    member = getattr(cls, method_name, None)

    if not callable(member):
        _fail(f"{cls.__name__}.{method_name} must be callable")

    is_async = inspect.iscoroutinefunction(member)

    if expect_async and not is_async:
        _fail(f"{cls.__name__}.{method_name} must be an async def coroutine function")

    if not expect_async and is_async:
        _fail(f"{cls.__name__}.{method_name} must be synchronous, not async def")

    try:
        inspect.signature(
            member,
            annotation_format=annotationlib.Format.FORWARDREF,
        ).bind(object(), *sample_args)
    except TypeError as exc:
        msg = f"{cls.__name__}.{method_name} has incompatible signature: {exc}"
        raise AssertionError(msg) from exc


def assert_valid_field_schema[T: FieldSchema](
    schema_cls: type[T],
    *,
    instance: T | None = None,
    check_localizations: bool = True,
) -> T:
    """Verify a `@field_schema` class, localizations, and round-trip serialization.

    Args:
        schema_cls: Candidate `@field_schema` subclass of `FieldSchema`.
        instance: Optional pre-built instance to round-trip (required when the
            schema defines fields without defaults).
        check_localizations: When `True`, assert that all `LocalizationKey`
            labels on fields and static choices exist in `en-us`.

    Returns:
        The validated schema instance.

    Raises:
        AssertionError: If `schema_cls` is not a valid `@field_schema`, is
            missing localization keys, or fails serialization round-tripping.
    """
    if (
        not isinstance(schema_cls, type)
        or not issubclass(schema_cls, FieldSchema)
        or not is_field_schema(schema_cls)
    ):
        _fail(f"{schema_cls!r} must be a @field_schema subclass of FieldSchema")

    if check_localizations:
        registry = _require_localization_registry()
        _assert_schema_localizations(schema_cls, registry)

    if instance is not None:
        if not isinstance(instance, schema_cls):
            _fail(
                f"Expected instance of {schema_cls.__name__}, "
                f"got {type(instance).__name__}"
            )

        inst = instance
    else:
        try:
            inst = schema_cls()
        except TypeError as exc:
            msg = (
                f"{schema_cls.__name__} cannot be default-constructed ({exc}); "
                "pass instance=... explicitly"
            )
            raise AssertionError(msg) from exc

    try:
        serialized = serialize_schema_values(inst)
        deserialized = deserialize_schema_values(
            schema_cls,
            serialized,
            ignore_invalid=False,
        )
        rebuilt = build_schema_instance(schema_cls, deserialized, ignore_invalid=False)
        reserialized = serialize_schema_values(rebuilt)
    except (TypeError, ValueError) as exc:
        msg = f"{schema_cls.__name__} failed serialization round-trip: {exc}"
        raise AssertionError(msg) from exc

    if rebuilt != inst or reserialized != serialized:
        _fail(
            f"{schema_cls.__name__} serialization round-trip altered values: "
            f"{inst!r} != {rebuilt!r}"
        )

    return inst


def _assert_timer_signatures(
    timer_cls: type[Any],
    registered: RegisteredTimerSpec,
) -> None:
    """Verify required timer properties, async methods, and action signatures."""
    for prop_name in ("connection_status", "timer_settings", "nodes"):
        if not hasattr(timer_cls, prop_name):
            _fail(f"{timer_cls.__name__} must define property '{prop_name}'")

    _assert_bindable_method(timer_cls, "start", (), expect_async=True)
    _assert_bindable_method(timer_cls, "shutdown", (), expect_async=True)
    _assert_bindable_method(
        timer_cls,
        "apply_timer_settings",
        (object(), frozenset()),
        expect_async=True,
    )
    _assert_bindable_method(
        timer_cls,
        "apply_node_settings",
        (0, object(), frozenset()),
        expect_async=True,
    )

    for action in registered.timer_actions.values():
        _assert_bindable_method(timer_cls, action.attr_name, (), expect_async=True)

    for action in registered.node_actions.values():
        _assert_bindable_method(timer_cls, action.attr_name, (0,), expect_async=True)


def _assert_timer_localizations(
    timer_cls: type[Any],
    registered: RegisteredTimerSpec,
) -> None:
    """Verify `TimerMeta`, action, and schema localization keys exist in `en-us`."""
    l10n = _require_localization_registry()
    meta = registered.meta
    _assert_localization_key_present(
        l10n,
        meta.display_name_key,
        label=f"{timer_cls.__name__}.__meta__.display_name_key",
    )

    if meta.description_key is not None:
        _assert_localization_key_present(
            l10n,
            meta.description_key,
            label=f"{timer_cls.__name__}.__meta__.description_key",
        )

    for action in (
        *registered.timer_actions.values(),
        *registered.node_actions.values(),
    ):
        _assert_localization_key_present(
            l10n,
            action.display_name_key,
            label=f"{timer_cls.__name__}.{action.attr_name}.display_name_key",
        )

        if action.description_key is not None:
            _assert_localization_key_present(
                l10n,
                action.description_key,
                label=f"{timer_cls.__name__}.{action.attr_name}.description_key",
            )


async def _exercise_timer_lifecycle[
    TConfig: TimerConfig,
    TTimerSettings: TimerSettings,
    TNodeSettings: NodeSettings,
](
    timer_cls: type[TimerInterface[TConfig, TTimerSettings, TNodeSettings]],
    resolved_config: TConfig,
    registered: RegisteredTimerSpec,
    *,
    check_localizations: bool,
    shutdown_timeout: float,
) -> RecordingTimerEmitter:
    """Instantiate `timer_cls`, run start/settings/shutdown, and check task cleanup."""
    meta = registered.meta

    if check_localizations:
        l10n = _require_localization_registry()
        _assert_schema_localizations(meta.timer_settings, l10n)
        _assert_schema_localizations(meta.node_settings, l10n)

    emitter = RecordingTimerEmitter()
    timer = timer_cls(resolved_config, emitter)

    if not isinstance(timer.connection_status, ConnectionStatus):
        _fail(
            f"{timer_cls.__name__}.connection_status must return a "
            "ConnectionStatus member"
        )

    assert_valid_field_schema(
        meta.timer_settings,
        instance=timer.timer_settings,
        check_localizations=check_localizations,
    )

    if not isinstance(timer.nodes, Sequence):
        _fail(f"{timer_cls.__name__}.nodes must return a Sequence")

    for node in timer.nodes:
        assert_valid_field_schema(
            meta.node_settings,
            instance=node,
            check_localizations=check_localizations,
        )

    baseline_tasks = set(asyncio.all_tasks())

    try:
        await asyncio.wait_for(timer.start(), timeout=shutdown_timeout)
        await asyncio.wait_for(
            timer.apply_timer_settings(timer.timer_settings, frozenset()),
            timeout=shutdown_timeout,
        )

        if len(timer.nodes) > 0:
            await asyncio.wait_for(
                timer.apply_node_settings(0, timer.nodes[0], frozenset()),
                timeout=shutdown_timeout,
            )
    finally:
        await asyncio.wait_for(timer.shutdown(), timeout=shutdown_timeout)

    await asyncio.sleep(0)

    if timer.connection_status is not ConnectionStatus.DISCONNECTED:
        _fail(
            f"{timer_cls.__name__}.connection_status must be "
            f"ConnectionStatus.DISCONNECTED after shutdown(), got "
            f"{timer.connection_status!r}"
        )

    leaked_tasks = [
        task for task in asyncio.all_tasks() - baseline_tasks if not task.done()
    ]

    if leaked_tasks:
        for task in leaked_tasks:
            task.cancel()

        await asyncio.gather(*leaked_tasks, return_exceptions=True)
        _fail(
            f"{timer_cls.__name__} leaked {len(leaked_tasks)} pending task(s) "
            "after shutdown()"
        )

    return emitter


async def assert_valid_timer_interface[
    TConfig: TimerConfig,
    TTimerSettings: TimerSettings,
    TNodeSettings: NodeSettings,
](
    timer_cls: type[TimerInterface[TConfig, TTimerSettings, TNodeSettings]],
    *,
    config: TConfig | None = None,
    check_localizations: bool = True,
    exercise_lifecycle: bool = True,
    shutdown_timeout: float = 2.0,
) -> RecordingTimerEmitter:
    """Verify a `TimerInterface` class satisfies Pulsarity's plugin contract.

    Checks registration metadata, async signatures, `@timer_action` and
    `@node_action` signatures, schema round-tripping, localization keys, and
    optionally exercises `start()` -> settings -> `shutdown()` with clean task
    teardown.

    Args:
        timer_cls: Concrete `TimerInterface`-conforming class to validate.
        config: Optional startup config instance when `config_fields` requires
            arguments without defaults.
        check_localizations: When `True`, verify `TimerMeta`, action, and schema
            `LocalizationKey`s exist in `en-us`. Defaults to `True`.
        exercise_lifecycle: When `True`, instantiate `timer_cls` with a
            `RecordingTimerEmitter` and exercise `start()`,
            `apply_timer_settings()`, `apply_node_settings()`, and `shutdown()`.
            Defaults to `True`.
        shutdown_timeout: Timeout in seconds for lifecycle awaits. Defaults to
            `2.0`.

    Returns:
        The `RecordingTimerEmitter` used during lifecycle verification (or an
        empty emitter when `exercise_lifecycle=False`).

    Raises:
        AssertionError: If any part of the timer contract fails.
    """
    registry = TimerRegistry()

    try:
        registry.register(timer_cls)
    except (TypeError, ValueError, RuntimeError) as exc:
        msg = f"Timer registration contract failed for {timer_cls!r}: {exc}"
        raise AssertionError(msg) from exc

    registered = registry.get(timer_cls.__meta__.uid)
    meta = registered.meta
    _assert_timer_signatures(timer_cls, registered)

    if check_localizations:
        _assert_timer_localizations(timer_cls, registered)

    resolved_config = assert_valid_field_schema(
        meta.config_fields,
        instance=config,
        check_localizations=check_localizations,
    )

    if not exercise_lifecycle:
        assert_valid_field_schema(
            meta.timer_settings,
            check_localizations=check_localizations,
        )
        assert_valid_field_schema(
            meta.node_settings,
            check_localizations=check_localizations,
        )
        return RecordingTimerEmitter()

    return await _exercise_timer_lifecycle(
        timer_cls,
        resolved_config,
        registered,
        check_localizations=check_localizations,
        shutdown_timeout=shutdown_timeout,
    )


def _assert_ruleset_remove_lap(
    driver: RaceDriver[Any, Any],
    ruleset_cls: type[Any],
    key: int | None,
) -> None:
    """Verify `remove_lap_record()` removes `key` and raises `KeyError` once gone."""
    if key is None:
        return

    driver.remove_lap(0, key)

    try:
        driver.remove_lap(0, key)
    except KeyError:
        return

    _fail(
        f"{ruleset_cls.__name__}.remove_lap_record() must raise KeyError "
        "when removing a missing key"
    )


def _exercise_ruleset_lifecycle[T: RulesetCustomFields, U: Any](
    ruleset_cls: type[RaceRuleset[T, U]],
    resolved_fields: T,
) -> None:
    """Step `ruleset_cls` through a sample race and verify return contracts."""
    driver = RaceDriver(
        ruleset_cls,
        fields=resolved_fields,
        race_time_sec=60,
        overtime_sec=10,
    )

    if not isinstance(driver.all_slots_finished(), bool):
        _fail(f"{ruleset_cls.__name__}.all_slots_finished() must return a bool")

    if not isinstance(driver.results(), Sequence):
        _fail(f"{ruleset_cls.__name__}.get_race_results() must return a Sequence")

    if len(driver.laps()) != 0:
        _fail(f"{ruleset_cls.__name__}.get_laps_iterable() must be empty initially")

    driver.stage().start()
    key0 = driver.record_lap(0, 10_000)
    driver.record_lap(1, 12_000)

    if not isinstance(driver.is_slot_done(0), bool):
        _fail(f"{ruleset_cls.__name__}.is_slot_done() must return a bool")

    if not isinstance(driver.all_slots_finished(), bool):
        _fail(f"{ruleset_cls.__name__}.all_slots_finished() must return a bool")

    results = driver.finish()

    if not isinstance(results, Sequence) or not all(
        isinstance(item, SlotResult) for item in results
    ):
        _fail(
            f"{ruleset_cls.__name__}.get_race_results() must return a Sequence "
            "of SlotResult instances"
        )

    slot_res = driver.slot_result(0)

    if slot_res is not None and not isinstance(slot_res, SlotResult):
        _fail(
            f"{ruleset_cls.__name__}.get_slot_result() must return a SlotResult or None"
        )

    if not all(isinstance(lap, FullLapData) for lap in driver.laps()):
        _fail(
            f"{ruleset_cls.__name__}.get_laps_iterable() must yield FullLapData "
            "instances"
        )

    _assert_ruleset_remove_lap(driver, ruleset_cls, key0)


def assert_valid_ruleset[T: RulesetCustomFields, U: Any](
    ruleset_cls: type[RaceRuleset[T, U]],
    *,
    fields: T | None = None,
    check_localizations: bool = True,
    exercise_lifecycle: bool = True,
) -> None:
    """Verify a `RaceRuleset` class satisfies Pulsarity's plugin contract.

    Checks registration metadata, synchronous method signatures, schema
    round-tripping, localization keys, and optionally drives a sample race with
    `RaceDriver`.

    Args:
        ruleset_cls: Concrete `RaceRuleset`-conforming class to validate.
        fields: Optional custom fields instance when `RulesetMeta.fields`
            defines fields without defaults.
        check_localizations: When `True`, verify `RulesetMeta` and schema
            `LocalizationKey`s exist in `en-us`. Defaults to `True`.
        exercise_lifecycle: When `True`, step the ruleset through a sample race
            via `RaceDriver` and verify return types and `remove_lap_record()`.
            Defaults to `True`.

    Raises:
        AssertionError: If any part of the ruleset contract fails.
    """
    try:
        RulesetRegistry().register(ruleset_cls)
    except (TypeError, ValueError, RuntimeError) as exc:
        msg = f"Ruleset registration contract failed for {ruleset_cls!r}: {exc}"
        raise AssertionError(msg) from exc

    meta = ruleset_cls.__meta__

    for method_name, sample_args in _RULESET_METHOD_SIGNATURES:
        _assert_bindable_method(
            ruleset_cls,
            method_name,
            sample_args,
            expect_async=False,
        )

    if check_localizations:
        l10n = _require_localization_registry()
        _assert_localization_key_present(
            l10n,
            meta.display_name_key,
            label=f"{ruleset_cls.__name__}.__meta__.display_name_key",
        )

        if meta.description_key is not None:
            _assert_localization_key_present(
                l10n,
                meta.description_key,
                label=f"{ruleset_cls.__name__}.__meta__.description_key",
            )

    resolved_fields = assert_valid_field_schema(
        meta.fields,
        instance=fields,
        check_localizations=check_localizations,
    )

    if exercise_lifecycle:
        _exercise_ruleset_lifecycle(ruleset_cls, resolved_fields)


def assert_valid_plugin(plugin_cls: type[PulsarityPlugin]) -> None:
    """Verify a `PulsarityPlugin` class satisfies Pulsarity's plugin contract.

    Checks concrete subclassing, `PluginMeta` attribute presence, async
    `setup`/`teardown` signatures, and zero-argument instantiation.

    Args:
        plugin_cls: Concrete `PulsarityPlugin` subclass to validate.

    Raises:
        AssertionError: If any part of the plugin contract fails.
    """
    if (
        not isinstance(plugin_cls, type)
        or not issubclass(plugin_cls, PulsarityPlugin)
        or inspect.isabstract(plugin_cls)
    ):
        _fail(f"{plugin_cls!r} must be a concrete subclass of PulsarityPlugin")

    meta = getattr(plugin_cls, "__meta__", None)

    if not isinstance(meta, PluginMeta):
        _fail(
            f"{plugin_cls.__name__}.__meta__ must be a PluginMeta instance, "
            f"got {meta!r}"
        )

    dummy_ctx = object()
    _assert_bindable_method(plugin_cls, "setup", (dummy_ctx,), expect_async=True)
    _assert_bindable_method(plugin_cls, "teardown", (dummy_ctx,), expect_async=True)

    try:
        plugin_cls()
    except Exception as exc:
        msg = f"{plugin_cls.__name__}() must be instantiable with no arguments: {exc}"
        raise AssertionError(msg) from exc
