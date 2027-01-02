"""Database objects and access."""

from pulsarity._core.database.event import (
    Heat,
    HeatAttribute,
    Lap,
    LapAttribute,
    Pilot,
    PilotAttribute,
    PilotTimerOverride,
    RaceClass,
    RaceClassAttribute,
    RaceEvent,
    RaceEventAttribute,
    RaceFormat,
    Round,
    RoundAttribute,
    RulesetField,
    SignalHistory,
    Slot,
    SlotAttribute,
    SlotTimerOverride,
)
from pulsarity._core.database.system import (
    Permission,
    PluginState,
    Role,
    SystemSetting,
    TimerField,
    TimerFieldScope,
    TimerInstance,
    User,
)

__all__ = [
    "Heat",
    "HeatAttribute",
    "Lap",
    "LapAttribute",
    "Permission",
    "Pilot",
    "PilotAttribute",
    "PilotTimerOverride",
    "PluginState",
    "RaceClass",
    "RaceClassAttribute",
    "RaceEvent",
    "RaceEventAttribute",
    "RaceFormat",
    "Role",
    "Round",
    "RoundAttribute",
    "RulesetField",
    "SignalHistory",
    "Slot",
    "SlotAttribute",
    "SlotTimerOverride",
    "SystemSetting",
    "TimerField",
    "TimerFieldScope",
    "TimerInstance",
    "User",
]


async def sync_permissions() -> None:
    """Persist registered permissions and ensure default role assignments."""
    await Permission.verify_persistent()
    await Role.verify_persistent()


async def setup_default_objects() -> None:
    """Setup the default objects in the system database."""
    await sync_permissions()
    await User.verify_persistent()
