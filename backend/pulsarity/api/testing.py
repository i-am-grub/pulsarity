"""Isolated testing harnesses, fakes, and contract assertions for plugins.

Test external plugins without booting the full server using
``plugin_test_context`` (or the auto-registered ``pulsarity_context`` pytest
fixture), ``EventDispatcher``, ``RecordingTimerEmitter``, and
``assert_valid_*`` contract helpers.

Invariants:
    - Wrap each test in ``pulsarity_context`` (pytest) or
      ``with plugin_test_context() as ctx:`` so registries and event state stay
      isolated across tests.
    - Pass ``RecordingTimerEmitter(enforce_thread_affinity=True)`` to verify
      timer drivers marshal ``TimerEmitter`` calls onto the event-loop thread.
    - Validate schemas, rulesets, and timer drivers with
      ``assert_valid_field_schema``, ``assert_valid_ruleset``, and
      ``assert_valid_timer_interface``.

Example:
    ```python
    from pulsarity.api.testing import (
        PluginTestContext,
        assert_valid_field_schema,
    )


    def test_settings_contract(pulsarity_context: PluginTestContext) -> None:
        assert_valid_field_schema(MySettings)
    ```

Documentation:
    Run ``pulsarity docs testing`` for the full guide.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pulsarity._core.testing import (
    DispatchedEvent,
    EventDispatcher,
    PluginTestContext,
    RaceDriver,
    RacePhase,
    RecordedLap,
    RecordedSignal,
    RecordingTimerEmitter,
    assert_valid_field_schema,
    assert_valid_plugin,
    assert_valid_ruleset,
    assert_valid_timer_interface,
    ensure_registries_initialized,
    plugin_test_context,
)

if TYPE_CHECKING:
    from collections.abc import Generator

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
    "plugin_test_context",
)

try:
    import pytest
except ImportError:  # pragma: no cover - pytest is an optional runtime dependency
    pass
else:

    def pytest_configure(config: pytest.Config) -> None:
        """Initialize missing `ctx` registries before external plugin collection."""
        _ = config
        ensure_registries_initialized()

    @pytest.fixture(name="pulsarity_context")
    def pulsarity_context() -> Generator[PluginTestContext]:
        """Provide an isolated `PluginTestContext` for a single test function."""
        with plugin_test_context() as test_ctx:
            yield test_ctx
