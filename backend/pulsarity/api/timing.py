"""Public timing interface building blocks for Pulsarity plugins."""

from pulsarity._core.timing_interface.timer_interface import (
    ActionSpec,
    ConnectionStatus,
    EmptyConfig,
    EmptyNodeSettings,
    EmptyTimerSettings,
    FullLapData,
    FullSignalData,
    NodeSettings,
    TimerConfig,
    TimerEmitter,
    TimerInterface,
    TimerMeta,
    TimerMode,
    TimerSettings,
    node_action,
    timer_action,
)
from pulsarity._core.timing_interface.timer_manager import register_timer

__all__ = (
    "ActionSpec",
    "ConnectionStatus",
    "EmptyConfig",
    "EmptyNodeSettings",
    "EmptyTimerSettings",
    "FullLapData",
    "FullSignalData",
    "NodeSettings",
    "TimerConfig",
    "TimerEmitter",
    "TimerInterface",
    "TimerMeta",
    "TimerMode",
    "TimerSettings",
    "node_action",
    "register_timer",
    "timer_action",
)
