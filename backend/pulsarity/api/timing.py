"""Public timing interface building blocks for Pulsarity plugins."""

from pulsarity._core.timing_interface.timer_interface import (
    ConnectionStatus,
    EmptyConfig,
    EmptyNodeSettings,
    EmptyTimerSettings,
    NodeSettings,
    TimerConfig,
    TimerEmitter,
    TimerInterface,
    TimerMeta,
    TimerSettings,
    node_action,
    timer_action,
)
from pulsarity._core.timing_interface.timer_manager import register_timer

__all__ = (
    "ConnectionStatus",
    "EmptyConfig",
    "EmptyNodeSettings",
    "EmptyTimerSettings",
    "NodeSettings",
    "TimerConfig",
    "TimerEmitter",
    "TimerInterface",
    "TimerMeta",
    "TimerSettings",
    "node_action",
    "register_timer",
    "timer_action",
)
