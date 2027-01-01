"""Public timing interface building blocks for Pulsarity plugins."""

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
