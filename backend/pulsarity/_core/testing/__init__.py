"""Internal plugin testing context, fakes, and contract assertions."""

from pulsarity._core.testing._context import (
    PluginTestContext,
    ensure_registries_initialized,
    plugin_test_context,
)
from pulsarity._core.testing._contracts import (
    assert_valid_field_schema,
    assert_valid_plugin,
    assert_valid_ruleset,
    assert_valid_timer_interface,
)
from pulsarity._core.testing._fakes import (
    DispatchedEvent,
    EventDispatcher,
    RaceDriver,
    RacePhase,
    RecordedLap,
    RecordedSignal,
    RecordingTimerEmitter,
)

__all__ = (
    "DispatchedEvent",
    "EventDispatcher",
    "PluginTestContext",
    "RaceDriver",
    "RacePhase",
    "RecordedLap",
    "RecordedSignal",
    "RecordingTimerEmitter",
    "assert_valid_field_schema",
    "assert_valid_plugin",
    "assert_valid_ruleset",
    "assert_valid_timer_interface",
    "ensure_registries_initialized",
    "plugin_test_context",
)
