"""Tests for TimerInterface registration, instantiation, and data ingestion."""

import asyncio
import time
import uuid
from typing import TYPE_CHECKING, Any, override

import pytest
from pulsarity._core import ctx
from pulsarity._core.timing_interface import BasicLapData, BasicSignalData
from pulsarity._core.timing_interface.timer_manager import (
    FullLapData,
    FullSignalData,
    TimerInterface,
    TimerMode,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from enum import Enum

    from pulsarity._core.timing_interface.timer_interface import (
        Action,
        NodeInterface,
        TimerSetting,
    )


class _BadTimerInterface(TimerInterface):
    """Abstract timer interface used to test registration rejection."""


class _FakeTimerInterface(TimerInterface):
    """Concrete in-memory TimerInterface fake for testing."""

    identifier = "test_interface"
    display_name = "Test Interface"

    def __init__(self) -> None:
        """Initialize fake timer queues and state."""
        self.nodes: Sequence[NodeInterface] = ()
        self.settings: Sequence[TimerSetting[int | str | Enum]] = ()
        self.actions: Sequence[Action] = ()
        self.num_nodes: int = 0
        self.connected: bool = True
        self.lap_queue: asyncio.Queue[BasicLapData] | None = None
        self.signal_queue: asyncio.Queue[BasicSignalData] | None = None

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

    def add_lap(
        self, timer_identifier: str, node_index: int = 0, millis: int | None = None
    ) -> None:
        """Push a synthetic lap onto the subscribed queue."""
        if self.lap_queue is not None:
            now_ms = time.monotonic_ns() // 1_000_000
            data = BasicLapData(
                millis=millis if millis is not None else now_ms,
                node_index=node_index,
                timer_identifier=timer_identifier,
            )
            self.lap_queue.put_nowait(data)

    def add_signal(
        self,
        timer_identifier: str,
        value: float,
        node_index: int = 0,
        millis: int | None = None,
    ) -> None:
        """Push a synthetic signal sample onto the subscribed queue."""
        if self.signal_queue is not None:
            now_ms = time.monotonic_ns() // 1_000_000
            data = BasicSignalData(
                millis=millis if millis is not None else now_ms,
                node_index=node_index,
                value=value,
                timer_identifier=timer_identifier,
            )
            self.signal_queue.put_nowait(data)


@pytest.fixture
def tracked_timer_cls() -> tuple[type[_FakeTimerInterface], list[_FakeTimerInterface]]:
    """Provide a per-test fake TimerInterface subclass that tracks instances locally."""
    instances: list[_FakeTimerInterface] = []

    class _TrackedFakeTimer(_FakeTimerInterface):
        def __init__(self) -> None:
            super().__init__()
            instances.append(self)

    return _TrackedFakeTimer, instances


def test_register_abstract_interface_raises() -> None:
    """Registering an abstract TimerInterface raises TypeError."""
    with pytest.raises(
        TypeError, match="Attempted to register an abstract timing interface type"
    ):
        ctx.timer_manager.register(_BadTimerInterface)


def test_register_non_subclass_raises() -> None:
    """Registering a non-TimerInterface subclass raises TypeError."""

    class _NotATimer:
        identifier = "not_a_timer"

    invalid_cls: Any = _NotATimer
    with pytest.raises(
        TypeError, match="Attempted to register an invalid timer interface type"
    ):
        ctx.timer_manager.register(invalid_cls)


def test_register_duplicate_interface_raises() -> None:
    """Registering a duplicate interface identifier raises RuntimeError."""
    ctx.timer_manager.register(_FakeTimerInterface)
    with pytest.raises(
        RuntimeError, match="Interface type with matching identifier already registered"
    ):
        ctx.timer_manager.register(_FakeTimerInterface)


def test_instantiate_rejects_duplicate_uuid() -> None:
    """Instantiating two interfaces with the same UUID raises RuntimeError."""
    ctx.timer_manager.register(_FakeTimerInterface)
    uuid_ = uuid.uuid4()
    ctx.timer_manager.instantiate_interface(_FakeTimerInterface.identifier, uuid_=uuid_)

    with pytest.raises(RuntimeError, match="already allocated uuid"):
        ctx.timer_manager.instantiate_interface(
            _FakeTimerInterface.identifier, uuid_=uuid_
        )


def test_decommission_removes_instance_and_rejects_missing_uuid() -> None:
    """Decommissioning an instance removes it and rejects a second decommission."""
    ctx.timer_manager.register(_FakeTimerInterface)
    uuid_ = uuid.uuid4()
    ctx.timer_manager.instantiate_interface(_FakeTimerInterface.identifier, uuid_=uuid_)

    ctx.timer_manager.decommission_interface(uuid_)

    with pytest.raises(RuntimeError, match="not instantiated"):
        ctx.timer_manager.decommission_interface(uuid_)


def test_instantiate_unregistered_interface_raises() -> None:
    """Instantiating an unregistered interface identifier raises RuntimeError."""
    with pytest.raises(RuntimeError, match="not registered"):
        ctx.timer_manager.instantiate_interface(_FakeTimerInterface.identifier)


async def test_manager_shutdown_before_start_raises() -> None:
    """Shutting down a TimerInterfaceManager before start raises RuntimeError."""
    with pytest.raises(RuntimeError, match="not started"):
        await ctx.timer_manager.shutdown()


async def test_manager_start_twice_raises() -> None:
    """Starting an already-started TimerInterfaceManager raises RuntimeError."""
    ctx.timer_manager.start()
    try:
        with pytest.raises(RuntimeError, match="already started"):
            ctx.timer_manager.start()
    finally:
        await ctx.timer_manager.shutdown()


def test_manager_register_decorator() -> None:
    """register works as a class decorator and allows instantiation."""
    instantiated: list[_FakeTimerInterface] = []

    @ctx.timer_manager.register
    class _DecoratedInterface(_FakeTimerInterface):
        identifier = "decorated_interface"

        def __init__(self) -> None:
            super().__init__()
            instantiated.append(self)

    ctx.timer_manager.instantiate_interface(_DecoratedInterface.identifier)
    assert len(instantiated) == 1


@pytest.mark.parametrize(
    ("timer_index", "expected_mode"),
    [
        pytest.param(0, TimerMode.PRIMARY, id="index-zero-primary"),
        pytest.param(1, TimerMode.SPLIT, id="index-one-split"),
    ],
)
def test_full_lap_and_signal_timer_mode(
    timer_index: int, expected_mode: TimerMode
) -> None:
    """FullLapData and FullSignalData derive TimerMode from timer_index."""
    lap = FullLapData(
        millis=1000, node_index=0, timer_identifier="t1", timer_index=timer_index
    )
    signal = FullSignalData(
        millis=1000,
        node_index=0,
        value=0.5,
        timer_identifier="t1",
        timer_index=timer_index,
    )

    assert lap.timer_mode is expected_mode
    assert signal.timer_mode is expected_mode


async def test_manager_ingests_laps_and_signals_into_race_manager(
    tracked_timer_cls: tuple[type[_FakeTimerInterface], list[_FakeTimerInterface]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TimerInterfaceManager enriches laps/signals and forwards to RaceManager."""
    timer_cls, instances = tracked_timer_cls
    instance_uuid = uuid.uuid4()
    ctx.timer_manager.register(timer_cls)
    ctx.timer_manager.instantiate_interface(timer_cls.identifier, uuid_=instance_uuid)
    timer = instances[-1]

    lap_received = asyncio.Event()
    signal_received = asyncio.Event()
    recorded_laps: list[tuple[int, FullLapData]] = []
    recorded_signals: list[FullSignalData] = []

    def _on_lap(slot: int, lap: FullLapData) -> None:
        recorded_laps.append((slot, lap))
        lap_received.set()

    def _on_signal(signal: FullSignalData) -> None:
        recorded_signals.append(signal)
        signal_received.set()

    monkeypatch.setattr(ctx.race_manager, "status_aware_lap_record", _on_lap)
    monkeypatch.setattr(ctx.race_manager, "status_aware_signal_record", _on_signal)

    ctx.timer_manager.start()
    try:
        timer.add_lap(timer_identifier=instance_uuid.hex, node_index=2, millis=1500)
        timer.add_signal(
            timer_identifier=instance_uuid.hex,
            value=0.75,
            node_index=2,
            millis=1500,
        )
        await asyncio.wait_for(lap_received.wait(), timeout=2.0)
        await asyncio.wait_for(signal_received.wait(), timeout=2.0)
    finally:
        await ctx.timer_manager.shutdown()

    assert recorded_laps == [
        (
            2,
            FullLapData(
                millis=1500,
                node_index=2,
                timer_identifier=instance_uuid.hex,
                timer_index=0,
            ),
        )
    ]
    assert recorded_signals == [
        FullSignalData(
            millis=1500,
            node_index=2,
            value=0.75,
            timer_identifier=instance_uuid.hex,
            timer_index=0,
        )
    ]
    assert timer.lap_queue is None
    assert timer.signal_queue is None
