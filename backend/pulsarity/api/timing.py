"""Hardware timing interface building blocks for Pulsarity plugins.

Implement ``TimerInterface`` subclasses decorated with ``@register_timer``,
expose actions with ``@timer_action`` / ``@node_action``, and emit laps or
signal readings through ``TimerEmitter``.

Lifecycle & Threading Invariants:
    - Exact lifecycle call order: ``__init__(config, emitter)`` ->
      ``await start()`` -> ``await apply_timer_settings(...)`` /
      ``await apply_node_settings(...)`` / ``@timer_action`` /
      ``@node_action`` -> ``await shutdown()``.
    - All ``TimerEmitter`` methods (``emit_lap``, ``emit_signal``,
      ``set_connection_status``, ``notify_nodes_changed``,
      ``notify_settings_changed``) have event-loop thread affinity and must be
      called on the ``asyncio`` event-loop thread. Marshal calls from driver
      threads using ``loop.call_soon_threadsafe(...)`` or
      ``pulsarity.api.utils.run_coroutine_from_thread(...)``.

Example:
    ```python
    from pulsarity.api.localization import LocalizationNamespace
    from pulsarity.api.timing import (
        ConnectionStatus,
        EmptyConfig,
        EmptyNodeSettings,
        EmptyTimerSettings,
        TimerInterface,
        TimerMeta,
        register_timer,
    )

    l10n = LocalizationNamespace("my_timer")


    @register_timer
    class MyTimer(TimerInterface[EmptyConfig, EmptyTimerSettings, EmptyNodeSettings]):
        __meta__ = TimerMeta(
            uid="my_timer",
            display_name_key=l10n.key("timer_name"),
        )

        async def start(self) -> None:
            self._emitter.set_connection_status(ConnectionStatus.CONNECTED)

        async def shutdown(self) -> None:
            self._emitter.set_connection_status(ConnectionStatus.DISCONNECTED)
    ```

Documentation:
    Run ``pulsarity docs timing`` for the full guide.
"""

from pulsarity._core.timing_interface.registry import register_timer
from pulsarity._core.timing_interface.timer_interface import (
    ConnectionStatus,
    EmptyConfig,
    EmptyNodeSettings,
    EmptyTimerSettings,
    NodeFieldOptions,
    NodeSettings,
    OverlayScope,
    TimerConfig,
    TimerEmitter,
    TimerInterface,
    TimerMeta,
    TimerSettings,
    node_action,
    timer_action,
)

__all__ = (
    "ConnectionStatus",
    "EmptyConfig",
    "EmptyNodeSettings",
    "EmptyTimerSettings",
    "NodeFieldOptions",
    "NodeSettings",
    "OverlayScope",
    "TimerConfig",
    "TimerEmitter",
    "TimerInterface",
    "TimerMeta",
    "TimerSettings",
    "node_action",
    "register_timer",
    "timer_action",
)
