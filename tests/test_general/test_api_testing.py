"""Tests for `pulsarity.api.testing` isolated contexts, fakes, and contracts."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar, override

import pytest
from pulsarity._core import ctx
from pulsarity._core.testing import ensure_registries_initialized
from pulsarity._native.rulesets.fastest_consec import FastestConsecRuleset
from pulsarity._native.rulesets.fastest_lap import FastestLapRuleset
from pulsarity._native.rulesets.first_to_lap import FirstToLapRuleset
from pulsarity._native.rulesets.most_laps import MostLapsRuleset
from pulsarity._native.rulesets.most_progress import MostProgressRuleset
from pulsarity._native.timers.sinusoidal_timer import SinusoidalMockTimer
from pulsarity.api.events import (
    CallbackPriority,
    EventID,
    register_event_callback,
)
from pulsarity.api.fields import (
    FieldChoice,
    choice_field,
    enum_field,
    field_schema,
    int_field,
    str_field,
)
from pulsarity.api.localization import (
    LocalizationKey,
    LocalizationPack,
    register_localizations,
)
from pulsarity.api.permissions import PermissionNamespace
from pulsarity.api.ruleset import (
    FullLapData,
    RulesetCustomFields,
    RulesetMeta,
    SafeRaceFormat,
    SlotResult,
    SoloLapsManager,
    SoloRuleset,
    SoloRulesetFields,
    register_ruleset,
)
from pulsarity.api.testing import (
    EventDispatcher,
    PluginTestContext,
    RaceDriver,
    RacePhase,
    RecordedLap,
    RecordedSignal,
    RecordingTimerEmitter,
    assert_valid_field_schema,
    assert_valid_ruleset,
    assert_valid_timer_interface,
    plugin_test_context,
)
from pulsarity.api.timing import (
    ConnectionStatus,
    EmptyConfig,
    EmptyNodeSettings,
    EmptyTimerSettings,
    NodeSettings,
    TimerConfig,
    TimerEmitter,
    TimerMeta,
    node_action,
    register_timer,
    timer_action,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path


class _SampleMode(StrEnum):
    """Sample enum for schema round-trip contract tests."""

    FAST = "fast"
    SAFE = "safe"


def test_plugin_test_context_isolates_and_restores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Isolate plugin registrations and restore previous ctx state on exit."""
    prev_timer_reg = ctx.timer_registry
    monkeypatch.delattr(ctx, "ui_registry", raising=False)

    with plugin_test_context() as test_ctx:
        assert ctx.timer_registry is not prev_timer_reg
        l10n = register_localizations(
            "isolated_plugin",
            en_us=LocalizationPack(
                messages={
                    "timer_name": "Isolated Timer",
                    "perm_read": "Read Isolated",
                    "ruleset_name": "Isolated Ruleset",
                }
            ),
        )
        perms = PermissionNamespace("isolated_plugin")
        read_perm = perms.register("read", label_key=l10n.key("perm_read"))

        @register_timer
        class _IsolatedTimer:
            __meta__: ClassVar[TimerMeta] = TimerMeta(
                uid="isolated_timer",
                display_name_key=l10n.key("timer_name"),
            )

            def __init__(self, config: EmptyConfig, emitter: TimerEmitter) -> None:
                _ = (config, emitter)

            @property
            def connection_status(self) -> ConnectionStatus:
                return ConnectionStatus.DISCONNECTED

            @property
            def timer_settings(self) -> EmptyTimerSettings:
                return EmptyTimerSettings()

            @property
            def nodes(self) -> Sequence[EmptyNodeSettings]:
                return ()

            async def start(self) -> None:
                return None

            async def shutdown(self) -> None:
                return None

            async def apply_timer_settings(
                self, settings: EmptyTimerSettings, changed: frozenset[str]
            ) -> None:
                _ = (settings, changed)

            async def apply_node_settings(
                self,
                node_index: int,
                settings: EmptyNodeSettings,
                changed: frozenset[str],
            ) -> None:
                _ = (node_index, settings, changed)

        @register_ruleset
        class _IsolatedRuleset(SoloRuleset[SoloRulesetFields, SoloLapsManager]):
            __meta__ = RulesetMeta(
                uid="isolated_ruleset",
                fields=SoloRulesetFields,
                display_name_key=l10n.key("ruleset_name"),
            )

            def __init__(self, race_format: SafeRaceFormat[SoloRulesetFields]) -> None:
                self._lap_data: dict[int, SoloLapsManager] = defaultdict(
                    lambda: _DummyLapsManager(race_format)
                )
                super().__init__(race_format)

        assert test_ctx.registered_timers == ("isolated_timer",)
        assert test_ctx.registered_rulesets == ("isolated_ruleset",)
        assert read_perm in test_ctx.registered_permissions
        assert test_ctx.has_localization_key(l10n.key("timer_name")) is True
        assert test_ctx.resolve_localization(l10n.key("timer_name")) == "Isolated Timer"
        assert (
            test_ctx.resolve_localization("missing:key", fallback="default")
            == "default"
        )

    assert ctx.timer_registry is prev_timer_reg
    assert not hasattr(ctx, "ui_registry")

    with pytest.raises(RuntimeError, match="not active"):
        _ = test_ctx.events


class _DummyLapsManager(SoloLapsManager):
    """Minimal concrete SoloLapsManager for isolated context tests."""

    @override
    def build_score(self) -> int:
        return self.get_num_laps(False)


def test_plugin_test_context_reentry_and_nesting() -> None:
    """Reject re-entering the same context, but allow nesting distinct ones."""
    outer = plugin_test_context()
    inner = plugin_test_context()

    with outer:
        with pytest.raises(RuntimeError, match="already active"):
            outer.__enter__()

        outer_broker = ctx.event_broker
        with inner:
            assert ctx.event_broker is not outer_broker

        assert ctx.event_broker is outer_broker

    # Calling __exit__ when inactive is a safe no-op.
    outer.__exit__(None, None, None)


def test_ensure_registries_initialized_preserves_existing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Initialize missing ctx registries without overwriting existing ones."""
    existing = ctx.timer_registry
    monkeypatch.delattr(ctx, "ui_registry", raising=False)

    ensure_registries_initialized()

    assert ctx.timer_registry is existing
    assert hasattr(ctx, "ui_registry")


async def test_pulsarity_context_fixture_and_async_context() -> None:
    """Use pulsarity_context fixture and async with plugin_test_context()."""
    ran: list[str] = []

    async with plugin_test_context() as test_ctx:

        async def _on_start(data: dict[str, Any]) -> None:
            _ = data
            ran.append("async_ctx")

        register_event_callback(_on_start, EventID.EVENT_RACE_START)
        test_ctx.events.dispatch_background(EventID.EVENT_RACE_START)

    assert ran == ["async_ctx"]


def test_pulsarity_context_fixture_sync(pulsarity_context: PluginTestContext) -> None:
    """Use the pytest11 pulsarity_context fixture in a synchronous test."""
    assert pulsarity_context.registered_timers == ()


async def test_recording_timer_emitter_sync_and_async_waits() -> None:
    """Record emissions, validate status types, and resolve async waits."""
    emitter = RecordingTimerEmitter(enforce_thread_affinity=True)
    assert emitter.last_status is None

    invalid_status: Any = "connected"
    with pytest.raises(TypeError, match="ConnectionStatus"):
        emitter.set_connection_status(invalid_status)

    emitter.notify_nodes_changed()
    emitter.notify_settings_changed()
    assert emitter.nodes_changed_count == 1
    assert emitter.settings_changed_count == 1

    async def _producer() -> None:
        emitter.set_connection_status(ConnectionStatus.CONNECTING)
        emitter.set_connection_status(ConnectionStatus.CONNECTED)
        emitter.emit_lap(millis=1234, node_index=0)
        emitter.emit_signal(millis=1250, node_index=0, value=99.5)

    task = asyncio.create_task(_producer())
    await emitter.wait_for_status(ConnectionStatus.CONNECTED, timeout=1.0)
    laps = await emitter.wait_for_laps(1, timeout=1.0)
    signals = await emitter.wait_for_signals(1, timeout=1.0)
    await task

    assert laps == (RecordedLap(millis=1234, node_index=0),)
    assert signals == (RecordedSignal(millis=1250, node_index=0, value=99.5),)
    assert emitter.connection_statuses == (
        ConnectionStatus.CONNECTING,
        ConnectionStatus.CONNECTED,
    )
    assert emitter.last_status is ConnectionStatus.CONNECTED

    with pytest.raises(RuntimeError, match="owning thread"):
        await asyncio.to_thread(emitter.emit_lap, millis=2000, node_index=0)

    emitter.clear()
    assert emitter.laps == ()
    assert emitter.signals == ()
    assert emitter.connection_statuses == ()
    assert emitter.last_status is None
    assert emitter.nodes_changed_count == 0
    assert emitter.settings_changed_count == 0

    with pytest.raises(TimeoutError):
        await emitter.wait_for_laps(1, timeout=0.01)

    with pytest.raises(TimeoutError):
        await emitter.wait_for_signals(1, timeout=0.01)

    with pytest.raises(TimeoutError):
        await emitter.wait_for_status(ConnectionStatus.ERROR, timeout=0.01)

    with pytest.raises(ValueError, match="count must be >= 1"):
        await emitter.wait_for_laps(0)

    with pytest.raises(TypeError, match="count must be an integer"):
        await emitter.wait_for_signals(True)

    with pytest.raises(ValueError, match="positive finite number"):
        await emitter.wait_for_status(ConnectionStatus.CONNECTED, timeout=0.0)

    invalid_timeout: Any = True
    with pytest.raises(TypeError, match="positive finite number"):
        await emitter.wait_for_status(
            ConnectionStatus.CONNECTED,
            timeout=invalid_timeout,
        )


def test_race_driver_lifecycle_and_errors() -> None:
    """Step rulesets through stage, laps, overtime, removal, and finish."""
    driver = RaceDriver(MostLapsRuleset, race_time_sec=20, overtime_sec=5)
    assert driver.phase is RacePhase.READY
    assert driver.elapsed_ms == 0
    assert driver.race_format.overtime_enabled is True

    with pytest.raises(RuntimeError, match="Cannot record lap"):
        driver.record_lap(0, 1000)

    with pytest.raises(RuntimeError, match="Cannot finish race"):
        driver.finish()

    with pytest.raises(RuntimeError, match="Cannot enter overtime"):
        driver.enter_overtime()

    driver.stage()
    assert driver.phase is RacePhase.STAGING

    with pytest.raises(RuntimeError, match="Cannot stage race"):
        driver.stage()

    driver.start()
    assert driver.phase is RacePhase.RACING

    with pytest.raises(RuntimeError, match="Cannot start race"):
        driver.start()

    with pytest.raises(ValueError, match="millis must be >= 0"):
        driver.record_lap(0, -1)

    with pytest.raises(TypeError, match="timer_index must be an integer"):
        driver.record_lap(0, 1000, timer_index=False)

    keys = driver.record_laps([(0, 10_000), (1, 12_000), (0, 21_000)])
    assert len(keys) == 3
    assert driver.phase is RacePhase.OVERTIME
    assert driver.elapsed_ms == 21_000
    assert driver.is_slot_done(0) is True
    assert driver.all_slots_finished() is False

    assert keys[0] is not None
    driver.remove_lap(0, keys[0])
    assert len(driver.laps()) == 2

    results = driver.finish()
    assert driver.phase is RacePhase.FINISHED
    assert results[0].slots == (0,)
    assert driver.slot_result(0) is not None

    with pytest.raises(RuntimeError, match="Cannot finish race"):
        driver.finish()

    no_ot_driver = RaceDriver(
        FirstToLapRuleset,
        race_format=SafeRaceFormat(
            stage_time_sec=1,
            random_stage_delay=0,
            unlimited_time=False,
            race_time_sec=30,
            overtime_sec=0,
            fields=FirstToLapRuleset.__meta__.fields(goal_lap_count=2),
        ),
    )
    no_ot_driver.start()
    with pytest.raises(RuntimeError, match="Overtime is not enabled"):
        no_ot_driver.enter_overtime()


async def test_event_dispatcher_sync_and_background(
    pulsarity_context: PluginTestContext,
) -> None:
    """Dispatch typed events in priority order and drain background callbacks."""
    order: list[str] = []

    async def _critical_cb(data: dict[str, Any]) -> None:
        order.append(f"critical:{data['pilot_id']}")

    async def _normal_cb(data: dict[str, Any]) -> None:
        order.append(f"normal:{data['pilot_id']}")

    register_event_callback(
        _critical_cb, EventID.EVENT_PILOT_ADD, priority=CallbackPriority.CRITICAL
    )
    register_event_callback(
        _normal_cb, EventID.EVENT_PILOT_ADD, priority=CallbackPriority.NORMAL
    )

    payload = await pulsarity_context.events.dispatch(
        EventID.EVENT_PILOT_ADD, pilot_id=42
    )
    assert payload["pilot_id"] == 42
    assert order == ["critical:42", "normal:42"]
    assert len(pulsarity_context.events.dispatched) == 1

    pulsarity_context.events.dispatch_background(EventID.EVENT_PILOT_ADD, pilot_id=99)
    await pulsarity_context.drain_background_tasks()
    assert order == ["critical:42", "normal:42", "critical:99", "normal:99"]

    pulsarity_context.events.clear()
    assert pulsarity_context.events.dispatched == ()

    with pytest.raises(TypeError):
        await pulsarity_context.events.dispatch(EventID.EVENT_PILOT_ADD)

    unknown_event: Any = 999_999
    with pytest.raises(ValueError, match="Unsupported server event"):
        await pulsarity_context.events.dispatch(unknown_event)

    standalone = EventDispatcher()
    with pytest.MonkeyPatch.context() as mp:
        mp.delattr(ctx, "event_broker", raising=False)
        with pytest.raises(RuntimeError, match="No active EventBroker"):
            await standalone.dispatch(EventID.EVENT_RACE_START)


async def test_contract_assertions_pass_for_native_plugins(
    pulsarity_context: PluginTestContext,
) -> None:
    """Pass built-in contracts on Pulsarity's native timer and rulesets."""
    _ = pulsarity_context
    emitter = await assert_valid_timer_interface(
        SinusoidalMockTimer,
        check_localizations=False,
    )
    assert emitter.last_status is ConnectionStatus.DISCONNECTED

    for ruleset_cls in (
        MostLapsRuleset,
        MostProgressRuleset,
        FastestLapRuleset,
        FastestConsecRuleset,
        FirstToLapRuleset,
    ):
        assert_valid_ruleset(ruleset_cls, check_localizations=False)


@field_schema
class _CustomConfig(TimerConfig):
    port: str = str_field(
        display_name_key=LocalizationKey("cfg_port", "contract_plugin"),
    )
    mode: _SampleMode = enum_field(
        default=_SampleMode.FAST,
        display_name_key=LocalizationKey("cfg_mode", "contract_plugin"),
    )
    choice: str = choice_field(
        default="a",
        display_name_key=LocalizationKey("cfg_choice", "contract_plugin"),
        choices=(FieldChoice(LocalizationKey("choice_a", "contract_plugin"), "a"),),
    )


@field_schema
class _CustomNode(NodeSettings):
    threshold: int = int_field(
        default=100,
        display_name_key=LocalizationKey("node_thresh", "contract_plugin"),
    )


class _CustomTimer:
    __meta__: ClassVar[TimerMeta] = TimerMeta(
        uid="contract_custom_timer",
        display_name_key=LocalizationKey("timer_name", "contract_plugin"),
        description_key=LocalizationKey("timer_desc", "contract_plugin"),
        config_fields=_CustomConfig,
        node_settings=_CustomNode,
    )

    def __init__(self, config: _CustomConfig, emitter: TimerEmitter) -> None:
        _ = config
        self._emitter = emitter
        self._status = ConnectionStatus.DISCONNECTED
        self._nodes = [_CustomNode()]

    @property
    def connection_status(self) -> ConnectionStatus:
        return self._status

    @property
    def timer_settings(self) -> EmptyTimerSettings:
        return EmptyTimerSettings()

    @property
    def nodes(self) -> Sequence[_CustomNode]:
        return tuple(self._nodes)

    async def start(self) -> None:
        self._status = ConnectionStatus.CONNECTED
        self._emitter.set_connection_status(self._status)

    async def shutdown(self) -> None:
        self._status = ConnectionStatus.DISCONNECTED
        self._emitter.set_connection_status(self._status)

    async def apply_timer_settings(
        self, settings: EmptyTimerSettings, changed: frozenset[str]
    ) -> None:
        _ = (settings, changed)

    async def apply_node_settings(
        self, node_index: int, settings: _CustomNode, changed: frozenset[str]
    ) -> None:
        _ = changed
        self._nodes[node_index] = settings

    @timer_action(
        uid="ping",
        display_name_key=LocalizationKey("act_ping", "contract_plugin"),
        description_key=LocalizationKey("act_ping_desc", "contract_plugin"),
    )
    async def ping(self) -> None:
        return None

    @node_action(
        uid="calibrate",
        display_name_key=LocalizationKey("act_cal", "contract_plugin"),
        description_key=LocalizationKey("act_cal_desc", "contract_plugin"),
    )
    async def calibrate(self, node_index: int) -> None:
        _ = node_index


def _build_custom_timer_plugin() -> tuple[type[_CustomTimer], _CustomConfig]:
    """Register localized strings and return custom timer class and config."""
    register_localizations(
        "contract_plugin",
        en_us=LocalizationPack(
            messages={
                "timer_name": "Contract Timer",
                "timer_desc": "Contract Timer Description",
                "cfg_port": "Port",
                "cfg_mode": "Mode",
                "cfg_choice": "Choice",
                "choice_a": "Choice A",
                "node_thresh": "Threshold",
                "act_ping": "Ping",
                "act_ping_desc": "Ping timer",
                "act_cal": "Calibrate",
                "act_cal_desc": "Calibrate node",
            }
        ),
    )
    return _CustomTimer, _CustomConfig(port="/dev/ttyUSB0")


async def test_contract_assertions_pass_for_custom_plugin(
    pulsarity_context: PluginTestContext,
) -> None:
    """Pass built-in contracts on a custom timer with actions and l10n."""
    _ = pulsarity_context
    timer_cls, config = _build_custom_timer_plugin()
    await assert_valid_timer_interface(timer_cls, config=config)


def test_assert_valid_field_schema_failures(
    pulsarity_context: PluginTestContext,
) -> None:
    """Reject non-schemas, missing localizations, and missing defaults."""
    _ = pulsarity_context

    class _NotASchema:
        pass

    not_a_schema: Any = _NotASchema
    with pytest.raises(AssertionError, match="@field_schema subclass"):
        assert_valid_field_schema(not_a_schema)

    @field_schema
    class _MissingL10n(RulesetCustomFields):
        value: int = int_field(
            display_name_key=LocalizationKey("missing_key", "missing_ns"),
        )

    with pytest.raises(AssertionError, match="Missing en-us localization"):
        assert_valid_field_schema(_MissingL10n)

    @field_schema
    class _RequiredField(RulesetCustomFields):
        value: int = int_field(
            display_name_key=LocalizationKey("ignored", "missing_ns"),
        )

    with pytest.raises(AssertionError, match=r"pass instance=\.\.\. explicitly"):
        assert_valid_field_schema(_RequiredField, check_localizations=False)

    rebuilt = assert_valid_field_schema(
        _RequiredField,
        instance=_RequiredField(value=5),
        check_localizations=False,
    )
    assert rebuilt == _RequiredField(value=5)


async def test_assert_valid_timer_interface_failures(
    pulsarity_context: PluginTestContext,
) -> None:
    """Fail contract checks when timer violates lifecycle, status, or task rules."""
    _ = pulsarity_context

    class _NoMetaTimer:
        pass

    no_meta_timer: Any = _NoMetaTimer
    with pytest.raises(AssertionError, match="registration contract failed"):
        await assert_valid_timer_interface(no_meta_timer)

    class _LeakyTimer:
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="leaky_timer",
            display_name_key=LocalizationKey("missing_timer", "missing_ns"),
        )

        def __init__(self, config: EmptyConfig, emitter: TimerEmitter) -> None:
            _ = (config, emitter)
            self._status = ConnectionStatus.DISCONNECTED
            self._task: asyncio.Task[None] | None = None

        @property
        def connection_status(self) -> ConnectionStatus:
            return self._status

        @property
        def timer_settings(self) -> EmptyTimerSettings:
            return EmptyTimerSettings()

        @property
        def nodes(self) -> Sequence[EmptyNodeSettings]:
            return ()

        async def start(self) -> None:
            self._status = ConnectionStatus.CONNECTED
            self._task = asyncio.create_task(asyncio.sleep(60))

        async def shutdown(self) -> None:
            self._status = ConnectionStatus.DISCONNECTED

        async def apply_timer_settings(
            self, settings: EmptyTimerSettings, changed: frozenset[str]
        ) -> None:
            _ = (settings, changed)

        async def apply_node_settings(
            self,
            node_index: int,
            settings: EmptyNodeSettings,
            changed: frozenset[str],
        ) -> None:
            _ = (node_index, settings, changed)

    with pytest.raises(AssertionError, match="Missing en-us localization"):
        await assert_valid_timer_interface(_LeakyTimer, exercise_lifecycle=False)

    with pytest.raises(AssertionError, match="leaked 1 pending task"):
        await assert_valid_timer_interface(_LeakyTimer, check_localizations=False)


async def test_assert_valid_timer_interface_requires_disconnected_on_shutdown(
    pulsarity_context: PluginTestContext,
) -> None:
    """Fail when timer remains connected after shutdown() completes."""
    _ = pulsarity_context

    class _StillConnectedTimer:
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="still_connected_timer",
            display_name_key=LocalizationKey("missing_timer", "missing_ns"),
        )

        def __init__(self, config: EmptyConfig, emitter: TimerEmitter) -> None:
            _ = (config, emitter)

        @property
        def connection_status(self) -> ConnectionStatus:
            return ConnectionStatus.CONNECTED

        @property
        def timer_settings(self) -> EmptyTimerSettings:
            return EmptyTimerSettings()

        @property
        def nodes(self) -> Sequence[EmptyNodeSettings]:
            return ()

        async def start(self) -> None:
            return None

        async def shutdown(self) -> None:
            return None

        async def apply_timer_settings(
            self, settings: EmptyTimerSettings, changed: frozenset[str]
        ) -> None:
            _ = (settings, changed)

        async def apply_node_settings(
            self,
            node_index: int,
            settings: EmptyNodeSettings,
            changed: frozenset[str],
        ) -> None:
            _ = (node_index, settings, changed)

    with pytest.raises(AssertionError, match="DISCONNECTED after shutdown"):
        await assert_valid_timer_interface(
            _StillConnectedTimer, check_localizations=False
        )


def test_assert_valid_ruleset_failures(
    pulsarity_context: PluginTestContext,
) -> None:
    """Fail contract checks when ruleset methods or return types are invalid."""
    _ = pulsarity_context

    class _NotARuleset:
        pass

    not_a_ruleset: Any = _NotARuleset
    with pytest.raises(AssertionError, match="registration contract failed"):
        assert_valid_ruleset(not_a_ruleset)

    class _BadRemoveRuleset:
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="bad_remove",
            display_name_key=LocalizationKey("missing", "ns"),
        )

        def __init__(self, race_format: SafeRaceFormat[RulesetCustomFields]) -> None:
            _ = race_format
            self._laps: list[FullLapData] = []

        def add_lap_record(self, slot: int, record: FullLapData) -> int | None:
            _ = slot
            self._laps.append(record)
            return len(self._laps) - 1

        def remove_lap_record(self, slot: int, key: int) -> None:
            _ = (slot, key)

        def is_slot_done(self, slot_num: int) -> bool:
            _ = slot_num
            return False

        def all_slots_finished(self) -> bool:
            return False

        def get_race_results(self) -> Sequence[SlotResult[Any]]:
            return (SlotResult(1, (0,), None),)

        def get_slot_result(self, slot_num: int) -> SlotResult[Any] | None:
            _ = slot_num
            return None

        def get_laps_iterable(self) -> Iterable[FullLapData]:
            return tuple(self._laps)

    with pytest.raises(AssertionError, match="must raise KeyError"):
        assert_valid_ruleset(_BadRemoveRuleset, check_localizations=False)


async def test_assert_valid_plugin_and_load_plugin(
    pulsarity_context: PluginTestContext,
    tmp_path: Path,
) -> None:
    """Validate PulsarityPlugin contract checks and load_plugin lifecycle."""
    from pulsarity.api.plugin import (  # noqa: PLC0415
        PluginContext,
        PluginMeta,
        PulsarityPlugin,
    )
    from pulsarity.api.testing import assert_valid_plugin  # noqa: PLC0415

    lifecycle: list[str] = []

    class _ValidPlugin(PulsarityPlugin):
        __meta__ = PluginMeta(namespace="valid_test_plugin", display_name="Valid Test")

        @override
        async def setup(self, ctx: PluginContext) -> None:
            lifecycle.append(f"setup:{ctx.namespace}:{ctx.version}")
            (ctx.data_dir / "state.txt").write_text("ready", encoding="utf-8")

        @override
        async def teardown(self, ctx: PluginContext) -> None:
            lifecycle.append(f"teardown:{ctx.namespace}")

    assert_valid_plugin(_ValidPlugin)

    async with pulsarity_context.load_plugin(
        _ValidPlugin,
        data_dir=tmp_path,
        version="1.2.3",
    ) as (plugin, plugin_ctx):
        assert isinstance(plugin, _ValidPlugin)
        assert (plugin_ctx.data_dir / "state.txt").read_text(
            encoding="utf-8"
        ) == "ready"

    assert lifecycle == ["setup:valid_test_plugin:1.2.3", "teardown:valid_test_plugin"]

    # Default temporary data_dir is also created and cleaned up
    async with pulsarity_context.load_plugin(_ValidPlugin) as (_, temp_ctx):
        temp_dir = temp_ctx.data_dir
        assert temp_dir.is_dir()

    assert not temp_dir.exists()


def test_assert_valid_plugin_rejects_invalid_classes() -> None:
    """assert_valid_plugin rejects non-subclasses, missing meta, and bad init."""
    from pulsarity.api.plugin import PluginContext, PluginMeta, PulsarityPlugin  # noqa: PLC0415
    from pulsarity.api.testing import assert_valid_plugin  # noqa: PLC0415

    class _NotAPlugin:
        pass

    not_a_plugin: Any = _NotAPlugin
    with pytest.raises(AssertionError, match="concrete subclass of PulsarityPlugin"):
        assert_valid_plugin(not_a_plugin)

    class _MissingMetaPlugin(PulsarityPlugin):
        @override
        async def setup(self, ctx: PluginContext) -> None:
            _ = ctx

    with pytest.raises(AssertionError, match="must be a PluginMeta instance"):
        assert_valid_plugin(_MissingMetaPlugin)

    class _BadInitPlugin(PulsarityPlugin):
        __meta__ = PluginMeta(namespace="bad_init_plugin", display_name="Bad Init")

        def __init__(self, required_arg: int) -> None:
            self._arg = required_arg

        @override
        async def setup(self, ctx: PluginContext) -> None:
            _ = ctx

    with pytest.raises(AssertionError, match="instantiable with no arguments"):
        assert_valid_plugin(_BadInitPlugin)
