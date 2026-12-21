"""Manage timer interfaces."""

import asyncio
import inspect
import logging
import uuid
from dataclasses import dataclass
from enum import Enum, auto, unique
from typing import TYPE_CHECKING, ClassVar, NamedTuple, final

from pulsarity._core import ctx
from pulsarity._core.timing_interface.timer_interface import (
    BasicLapData,
    BasicSignalData,
    TimerInterface,
)
from pulsarity._core.utils import background
from pulsarity._core.utils.asyncio import wait_task_cancellation

if TYPE_CHECKING:
    from collections.abc import Awaitable

logger = logging.getLogger(__name__)


@unique
class TimerMode(Enum):
    """The different modes a timer can registered as."""

    PRIMARY = auto()
    """The primary timer for scoring"""
    SPLIT = auto()
    """Timer to support split laps"""


class FullSignalData(NamedTuple):
    """Tuple for passing timer signal data to other parts of the system."""

    millis: int
    """The time of processing the value"""
    node_index: int
    """Index of the node"""
    value: float
    """The data value"""
    timer_identifier: str
    """Identifier of the origin interface"""
    timer_index: int
    """The index of the interface"""

    @property
    def timer_mode(self) -> TimerMode:
        """Mode of the timer."""
        if self.timer_index:
            return TimerMode.SPLIT
        return TimerMode.PRIMARY


class FullLapData(NamedTuple):
    """Tuple for passing timer lap data to other parts of the system.

    Note:
        Ordering of instance variables matter due to sorting with other
        instances.
    """

    millis: int
    """The time of processing the value"""
    node_index: int
    """Index of the node"""
    timer_identifier: str
    """Identifier of the origin interface"""
    timer_index: int
    """The index of the interface"""

    @property
    def timer_mode(self) -> TimerMode:
        """Mode of the timer."""
        if self.timer_index:
            return TimerMode.SPLIT
        return TimerMode.PRIMARY


@dataclass(slots=True)
class _ActiveTimer:
    """Timer interfaces with an active connection."""

    interface: TimerInterface
    """The timer's interface"""
    index: int
    """The index of the timer. Used for ordering timers. 0 is the PRIMARY timer"""


@final
class TimerInterfaceManager:
    """Manages the abstract and active timer interfaces."""

    __slots__ = (
        "_active_interfaces",
        "_lap_queue",
        "_shutdown_evt",
        "_signal_queue",
        "_tasks",
    )

    _interfaces: ClassVar[dict[str, type[TimerInterface]]] = {}

    def __init__(self) -> None:
        self._active_interfaces: dict[str, _ActiveTimer] = {}
        self._shutdown_evt = asyncio.Event()

        self._lap_queue: asyncio.Queue[BasicLapData] = asyncio.Queue()
        self._signal_queue: asyncio.Queue[BasicSignalData] = asyncio.Queue()

        self._tasks: (
            tuple[asyncio.Task[Awaitable[None]], asyncio.Task[Awaitable[None]]] | None
        ) = None

    def start(self) -> None:
        """Start the interface processing tasks."""
        if self._tasks is not None:
            msg = "Timer instance manager already started"
            raise RuntimeError(msg)

        self._shutdown_evt.clear()

        self._tasks = (
            background.add_background_task(self._process_lap_data),
            background.add_background_task(self._process_signal_data),
        )

        for interface in self._active_interfaces.values():
            interface.interface.subscribe(self._lap_queue, self._signal_queue)

    async def _process_lap_data(self) -> None:
        """Adds interface data to the timer data and passes it to the next stage."""
        while not self._shutdown_evt.is_set():
            recieved = await self._lap_queue.get()
            interface = self._active_interfaces[recieved.timer_identifier]
            outgoing = FullLapData(
                *recieved,
                interface.index,
            )

            ctx.race_manager.status_aware_lap_record(recieved.node_index, outgoing)

    async def _process_signal_data(self) -> None:
        """Adds interface data to the signal data and passes it to the next stage."""
        while not self._shutdown_evt.is_set():
            recieved = await self._signal_queue.get()
            interface = self._active_interfaces[recieved.timer_identifier]
            outgoing = FullSignalData(
                *recieved,
                interface.index,
            )

            ctx.race_manager.status_aware_signal_record(outgoing)

    @classmethod
    def register(cls, interface: type[TimerInterface]) -> type[TimerInterface]:
        """Registers an interface type to be used by the system.

        Can be used as a decorator.

        Args:
            interface: The interface type to register

        Raises:
            TypeError: The timing interface was not an abstract class
            RuntimeError: Interface with matching identifier has already registered
            TypeError: The provided object was not a proper subclass of `TimerInterface`

        Returns:
            The provided interface type
        """
        if issubclass(interface, TimerInterface):
            if inspect.isabstract(interface):
                msg = "Attempted to register an abstract timing interface type"
                raise TypeError(msg)

            if interface.identifier in cls._interfaces:
                msg = "Interface type with matching identifier already registered"
                raise RuntimeError(msg)

            cls._interfaces[interface.identifier] = interface

            return interface

        msg = "Attempted to register an invalid timer interface type"
        raise TypeError(msg)

    @classmethod
    def _clear_registered(cls) -> None:
        """UNIT TESTING ONLY: Clears all registered interfaces."""
        cls._interfaces.clear()

    def instantiate_interface(
        self,
        identifier: str,
        *,
        uuid_: uuid.UUID | None = None,
    ):
        """Creates an interface instance from a registered interface type.

        Args:
            identifier: The identifer of the abstract interface
            uuid_: Internal identifer of the instance. Defaults to None.

        Raises:
            RuntimeError: Instance uuid already used by another interface
            RuntimeError: Interface class not registered
        """
        interface = self._interfaces.get(identifier)
        if interface is not None:
            if uuid_ is None:
                uuid_ = uuid.uuid7()

            if uuid_.hex in self._active_interfaces:
                msg = "Attempted to register with an already allocated uuid"
                raise RuntimeError(msg)

            instance = interface()

            if self._tasks is not None:
                instance.subscribe(self._lap_queue, self._signal_queue)

            index = len(self._active_interfaces)
            self._active_interfaces[uuid_.hex] = _ActiveTimer(
                interface=instance,
                index=index,
            )
        else:
            msg = "Interface class with provided identifier not registered"
            raise RuntimeError(msg)

    def decommission_interface(self, uuid_: uuid.UUID):
        """Decommission an interface instance.

        Args:
            uuid_: The internal identifer for the interface instance

        Raises:
            RuntimeError: Instance with uuid does not exist
        """
        interface = self._active_interfaces.get(uuid_.hex)
        if interface is not None:
            interface.interface.shutdown()
            self._active_interfaces.pop(uuid_.hex)
        else:
            msg = "Interface with identifer not instantiated"
            raise RuntimeError(msg)

    async def shutdown(self) -> None:
        """Shutdown all interfaces."""
        if self._tasks is None:
            msg = "Timer instance manager not started"
            raise RuntimeError(msg)

        for interface in self._active_interfaces.values():
            interface.interface.shutdown()

        self._active_interfaces.clear()
        self._shutdown_evt.set()

        msg = "Error encountered in timer background task"
        await wait_task_cancellation(self._tasks, msg, timeout=0.0)
        self._tasks = None


def register_interface(interface_class: type[TimerInterface]) -> type[TimerInterface]:
    """Decorator used for registering TimerInterface classes.

    Args:
        interface_class: The timer interface class to register

    Returns:
        The registered timer interface
    """
    TimerInterfaceManager.register(interface_class)
    return interface_class
