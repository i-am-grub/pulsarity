"""Hardware timing interface abstractions and management."""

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
from pulsarity._core.timing_interface.timer_manager import (
    ActiveTimerInfo,
    RegisteredTimerSpec,
    TimerInterfaceManager,
    register_timer,
)

__all__ = (
    "ActionSpec",
    "ActiveTimerInfo",
    "ConnectionStatus",
    "EmptyConfig",
    "EmptyNodeSettings",
    "EmptyTimerSettings",
    "FullLapData",
    "FullSignalData",
    "NodeSettings",
    "RegisteredTimerSpec",
    "TimerConfig",
    "TimerEmitter",
    "TimerInterface",
    "TimerInterfaceManager",
    "TimerMeta",
    "TimerMode",
    "TimerSettings",
    "node_action",
    "register_timer",
    "timer_action",
)
