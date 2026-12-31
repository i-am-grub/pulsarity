"""Timing interface protocol, data records, and metadata definitions."""

from dataclasses import dataclass
from enum import Enum, auto, unique
from typing import TYPE_CHECKING, Any, ClassVar, Protocol

from pulsarity._core.fields import FieldSchema, field_schema

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    from pulsarity._core.localization import LocalizationKey

_TIMER_ACTION_ATTR = "_pulsarity_timer_action"
_NODE_ACTION_ATTR = "_pulsarity_node_action"


@unique
class TimerMode(Enum):
    """The different modes a timer can be assigned."""

    PRIMARY = auto()
    """The primary timer for scoring (`timer_index == 0`)"""
    SPLIT = auto()
    """Timer to support split laps (`timer_index > 0`)"""


@unique
class ConnectionStatus(Enum):
    """Connection lifecycle states reported by a timer interface."""

    DISCONNECTED = auto()
    CONNECTING = auto()
    CONNECTED = auto()
    RECONNECTING = auto()
    ERROR = auto()


@dataclass(frozen=True, slots=True, order=True, kw_only=True)
class FullSignalData:
    """Enriched signal reading emitted by an active timer interface.

    Note:
        Field declaration order matters for `order=True` comparisons; `millis`
        must remain first so records sort chronologically.
    """

    millis: int
    """Timestamp in milliseconds"""
    node_index: int
    """Index of the node"""
    value: float
    """The signal reading value"""
    timer_identifier: str
    """Identifier of the origin timer instance"""
    timer_index: int
    """Track index of the timer (`0` is `PRIMARY`)"""

    @property
    def timer_mode(self) -> TimerMode:
        """Mode of the timer derived from `timer_index`."""
        if self.timer_index:
            return TimerMode.SPLIT
        return TimerMode.PRIMARY


@dataclass(frozen=True, slots=True, order=True, kw_only=True)
class FullLapData:
    """Enriched lap crossing record emitted by an active timer interface.

    Note:
        Field declaration order matters for `order=True` comparisons; `millis`
        must remain first so records sort chronologically in `ValueSortedDict`.
    """

    millis: int
    """Time of crossing after race start (milliseconds)"""
    node_index: int
    """Index of the node"""
    timer_identifier: str
    """Identifier of the origin timer instance"""
    timer_index: int
    """Track index of the timer (`0` is `PRIMARY`)"""

    @property
    def timer_mode(self) -> TimerMode:
        """Mode of the timer derived from `timer_index`."""
        if self.timer_index:
            return TimerMode.SPLIT
        return TimerMode.PRIMARY


class TimerConfig(FieldSchema):
    """Base marker class for timer creation/connection configuration schemas."""

    __slots__ = ()


class TimerSettings(FieldSchema):
    """Base marker class for timer-level runtime settings schemas."""

    __slots__ = ()


class NodeSettings(FieldSchema):
    """Base marker class for per-node runtime settings schemas."""

    __slots__ = ()


@field_schema
class EmptyConfig(TimerConfig):
    """Default empty configuration schema for timers with no startup parameters."""


@field_schema
class EmptyTimerSettings(TimerSettings):
    """Default empty settings schema for timers with no timer-level settings."""


@field_schema
class EmptyNodeSettings(NodeSettings):
    """Default empty settings schema for timers with no per-node settings."""


@dataclass(frozen=True, slots=True, kw_only=True)
class TimerMeta:
    """Static metadata describing a registered `TimerInterface` class."""

    uid: str
    """Unique stable identifier for this timer interface type"""
    display_name_key: LocalizationKey
    """Localization key for the timer display name shown in the frontend"""
    description_key: LocalizationKey | None = None
    """Optional localization key for the timer description shown in the frontend"""
    config_fields: type[TimerConfig] = EmptyConfig
    """Creation/connection configuration schema"""
    timer_settings: type[TimerSettings] = EmptyTimerSettings
    """Timer-level adjustable settings schema"""
    node_settings: type[NodeSettings] = EmptyNodeSettings
    """Per-node adjustable settings schema"""


@dataclass(frozen=True, slots=True, kw_only=True)
class ActionSpec:
    """Metadata describing a timer-level or per-node UI action."""

    uid: str
    """Action identifier unique within its scope"""
    display_name: str
    """Human-readable button label shown in the frontend"""
    attr_name: str
    """Method attribute name on the `TimerInterface` class"""
    description: str | None = None
    """Optional help text for the action"""


def _validate_action_args(uid: str, display_name: str) -> None:
    if not isinstance(uid, str) or not uid.strip():
        msg = "Action uid must be a non-empty string"
        raise ValueError(msg)
    if not isinstance(display_name, str) or not display_name.strip():
        msg = "Action display_name must be a non-empty string"
        raise ValueError(msg)


def timer_action[F: Callable[[Any], Awaitable[None]]](
    *,
    uid: str,
    display_name: str,
    description: str | None = None,
) -> Callable[[F], F]:
    """Decorate an async method on a timer interface as a timer-level action.

    Args:
        uid: Action identifier unique among timer-level actions on the class.
        display_name: Human-readable button label shown in the frontend.
        description: Optional help text describing what the action does.

    Returns:
        Decorator attaching action metadata to the async method.
    """
    _validate_action_args(uid, display_name)

    def decorator(func: F) -> F:
        spec = ActionSpec(
            uid=uid,
            display_name=display_name,
            attr_name=getattr(func, "__name__", ""),
            description=description,
        )
        setattr(func, _TIMER_ACTION_ATTR, spec)
        return func

    return decorator


def node_action[F: Callable[[Any, int], Awaitable[None]]](
    *,
    uid: str,
    display_name: str,
    description: str | None = None,
) -> Callable[[F], F]:
    """Decorate an async method on a timer interface as a per-node action.

    Args:
        uid: Action identifier unique among per-node actions on the class.
        display_name: Human-readable button label shown in the frontend.
        description: Optional help text describing what the action does.

    Returns:
        Decorator attaching action metadata to the async method.
    """
    _validate_action_args(uid, display_name)

    def decorator(func: F) -> F:
        spec = ActionSpec(
            uid=uid,
            display_name=display_name,
            attr_name=getattr(func, "__name__", ""),
            description=description,
        )
        setattr(func, _NODE_ACTION_ATTR, spec)
        return func

    return decorator


class TimerEmitter(Protocol):
    """Sink passed to each timer instance for pushing readings and state updates."""

    def emit_lap(self, *, millis: int, node_index: int) -> None:
        """Emit a race-relative lap crossing timestamp for `node_index`.

        Args:
            millis: Race-relative timestamp in milliseconds.
            node_index: Zero-based node index on this timer.
        """
        ...

    def emit_signal(self, *, millis: int, node_index: int, value: float) -> None:
        """Emit a signal sample for `node_index`.

        Args:
            millis: Timestamp in milliseconds.
            node_index: Zero-based node index on this timer.
            value: Signal strength / sample value.
        """
        ...

    def set_connection_status(self, status: ConnectionStatus) -> None:
        """Report a hardware connection status change.

        Args:
            status: Updated `ConnectionStatus`.
        """
        ...

    def notify_nodes_changed(self) -> None:
        """Notify the manager that `timer.nodes` was updated by hardware."""
        ...

    def notify_settings_changed(self) -> None:
        """Notify the manager that `timer.timer_settings` changed on hardware."""
        ...


class TimerInterface[
    TConfig: TimerConfig = EmptyConfig,
    TTimerSettings: TimerSettings = EmptyTimerSettings,
    TNodeSettings: NodeSettings = EmptyNodeSettings,
](Protocol):
    """Structural protocol for asyncio-native hardware timer interfaces."""

    __meta__: ClassVar[TimerMeta]
    """Static class metadata for this timer interface."""

    def __init__(self, config: TConfig, emitter: TimerEmitter) -> None:
        """Initialize the timer instance with validated config and bound emitter.

        Args:
            config: Validated creation/connection configuration.
            emitter: Manager-bound `TimerEmitter` for this instance.
        """
        ...

    @property
    def connection_status(self) -> ConnectionStatus:
        """Current hardware connection status."""
        ...

    @property
    def timer_settings(self) -> TTimerSettings:
        """Current timer-level runtime settings."""
        ...

    @property
    def nodes(self) -> Sequence[TNodeSettings]:
        """Current per-node runtime settings (length equals live node count)."""
        ...

    async def start(self) -> None:
        """Open the hardware connection and begin emitting readings."""
        ...

    async def shutdown(self) -> None:
        """Close the hardware connection and stop emitting readings."""
        ...

    async def apply_timer_settings(
        self, settings: TTimerSettings, changed: frozenset[str]
    ) -> None:
        """Apply updated timer-level settings to the hardware.

        Args:
            settings: New validated timer-level settings instance.
            changed: Names of fields that changed from the previous settings.
        """
        ...

    async def apply_node_settings(
        self, node_index: int, settings: TNodeSettings, changed: frozenset[str]
    ) -> None:
        """Apply updated per-node settings to a specific hardware node.

        Args:
            node_index: Zero-based node index to update.
            settings: New validated node settings instance.
            changed: Names of fields that changed from the previous settings.
        """
        ...
