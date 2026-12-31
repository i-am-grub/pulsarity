"""Database objects and access."""

from pulsarity._core.database.heat import Heat, HeatAttribute
from pulsarity._core.database.lap import Lap, LapAttribute
from pulsarity._core.database.permission import (
    Permission,
    PermissionRegistry,
    PermissionSpec,
    SystemPerms,
)
from pulsarity._core.database.pilot import Pilot, PilotAttribute
from pulsarity._core.database.raceclass import RaceClass, RaceClassAttribute
from pulsarity._core.database.raceevent import RaceEvent, RaceEventAttribute
from pulsarity._core.database.raceformat import RaceFormat, RulesetField
from pulsarity._core.database.role import Role
from pulsarity._core.database.round import Round, RoundAttribute
from pulsarity._core.database.signal import SignalHistory
from pulsarity._core.database.slot import Slot, SlotAttribute
from pulsarity._core.database.system_attr import SystemAttribute
from pulsarity._core.database.user import User

__all__ = [
    "Heat",
    "HeatAttribute",
    "Lap",
    "LapAttribute",
    "Permission",
    "PermissionRegistry",
    "PermissionSpec",
    "Pilot",
    "PilotAttribute",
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
    "SystemAttribute",
    "SystemPerms",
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
