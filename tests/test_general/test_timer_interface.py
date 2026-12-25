"""Tests for TimerInterface registration, instantiation, and data ingestion."""

import asyncio
import time
import uuid
from typing import TYPE_CHECKING, ClassVar, override

import pytest
from pulsarity._core.timing_interface import BasicLapData, BasicSignalData
from pulsarity._core.timing_interface.timer_manager import (
    TimerInterface,
    TimerInterfaceManager,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from enum import Enum

    from pulsarity._core.timing_interface.timer_interface import (
        Action,
        NodeInterface,
        TimerSetting,
    )


@pytest.fixture(name="interface_manager")
def _interface_manager() -> TimerInterfaceManager:
    """Provide a fresh TimerInterfaceManager instance."""
    return TimerInterfaceManager()


class _BadTimerInterface(TimerInterface):
    """Abstract timer interface used to test registration rejection."""


class _FakeTimerInterface(TimerInterface):
    """Concrete in-memory TimerInterface fake for testing."""

    identifier = "test_interface"
    display_name = "Test Interface"
    created: ClassVar[list[_FakeTimerInterface]] = []

    def __init__(self) -> None:
        """Initialize fake timer queues and state."""
        self.nodes: Sequence[NodeInterface] = ()
        self.settings: Sequence[TimerSetting[int | str | Enum]] = ()
        self.actions: Sequence[Action] = ()
        self.num_nodes: int = 0
        self.connected: bool = True
        self.lap_queue: asyncio.Queue[BasicLapData] | None = None
        self.signal_queue: asyncio.Queue[BasicSignalData] | None = None
        self.__class__.created.append(self)

    @override
    def subscribe(
        self,
        lap_queue: asyncio.Queue[BasicLapData],
        signal_queue: asyncio.Queue[BasicSignalData],
    ) -> None:
        """Store manager queues for test lap/signal injection."""
        self.lap_queue = lap_queue
        self.signal_queue = signal_queue

    @override
    def shutdown(self) -> None:
        """Detach manager queues on shutdown."""
        self.lap_queue = None
        self.signal_queue = None

    def add_lap(self, node_index: int = 0, millis: int | None = None) -> None:
        """Push a synthetic lap onto the subscribed queue."""
        if self.lap_queue is not None:
            now_ms = time.monotonic_ns() // 1_000_000
            data = BasicLapData(
                millis=millis if millis is not None else now_ms,
                node_index=node_index,
                timer_identifier=self.identifier,
            )
            self.lap_queue.put_nowait(data)

    def add_signal(
        self, value: float, node_index: int = 0, millis: int | None = None
    ) -> None:
        """Push a synthetic signal sample onto the subscribed queue."""
        if self.signal_queue is not None:
            now_ms = time.monotonic_ns() // 1_000_000
            data = BasicSignalData(
                millis=millis if millis is not None else now_ms,
                node_index=node_index,
                value=value,
                timer_identifier=self.identifier,
            )
            self.signal_queue.put_nowait(data)


def test_register_abstract_interface_raises(
    interface_manager: TimerInterfaceManager,
) -> None:
    """Verify registering an abstract TimerInterface raises TypeError."""
    with pytest.raises(
        TypeError, match="Attempted to register an abstract timing interface type"
    ):
        interface_manager.register(_BadTimerInterface)


def test_register_duplicate_interface_raises(
    interface_manager: TimerInterfaceManager,
) -> None:
    """Verify registering a duplicate interface identifier raises RuntimeError."""
    interface_manager.register(_FakeTimerInterface)
    with pytest.raises(
        RuntimeError, match="Interface type with matching identifier already registered"
    ):
        interface_manager.register(_FakeTimerInterface)


def test_instantiate_and_decommission_interface(
    interface_manager: TimerInterfaceManager,
) -> None:
    """Verify instantiation, duplicate UUID rejection, and decommissioning."""
    interface_manager.register(_FakeTimerInterface)
    uuid_ = uuid.uuid4()
    interface_manager.instantiate_interface(_FakeTimerInterface.identifier, uuid_=uuid_)

    with pytest.raises(RuntimeError, match="already"):
        interface_manager.instantiate_interface(
            _FakeTimerInterface.identifier, uuid_=uuid_
        )

    interface_manager.decommission_interface(uuid_)
    with pytest.raises(RuntimeError, match="not instantiated"):
        interface_manager.decommission_interface(uuid_)


def test_instantiate_unregistered_interface_raises(
    interface_manager: TimerInterfaceManager,
) -> None:
    """Verify instantiating an unregistered interface identifier raises RuntimeError."""
    with pytest.raises(RuntimeError, match="not registered"):
        interface_manager.instantiate_interface(_FakeTimerInterface.identifier)


async def test_manager_lifespan(interface_manager: TimerInterfaceManager) -> None:
    """Verify TimerInterfaceManager starts and shuts down cleanly."""
    with pytest.raises(RuntimeError, match="not started"):
        await interface_manager.shutdown()

    interface_manager.start()
    await interface_manager.shutdown()


async def test_manager_register_decorator(
    interface_manager: TimerInterfaceManager,
) -> None:
    """Verify register works as a class decorator and allows instantiation."""
    instantiated: list[_FakeTimerInterface] = []

    @interface_manager.register
    class _DecoratedInterface(_FakeTimerInterface):
        identifier = "decorated_interface"

        def __init__(self) -> None:
            super().__init__()
            instantiated.append(self)

    interface_manager.instantiate_interface(_DecoratedInterface.identifier)
    assert len(instantiated) == 1


async def test_manager_ingests_laps_and_signals(
    interface_manager: TimerInterfaceManager,
) -> None:
    """Verify TimerInterfaceManager processes queued laps and signals cleanly."""
    _FakeTimerInterface.created.clear()
    interface_manager.register(_FakeTimerInterface)
    interface_manager.instantiate_interface(_FakeTimerInterface.identifier)
    timer = _FakeTimerInterface.created[-1]

    interface_manager.start()
    try:
        timer.add_lap(node_index=0, millis=1000)
        timer.add_signal(value=0.75, node_index=0, millis=1000)
        await asyncio.sleep(0.05)
    finally:
        await interface_manager.shutdown()

    assert timer.lap_queue is None
    assert timer.signal_queue is None
