"""Fakes, drivers, and dispatch helpers for testing Pulsarity plugins."""

from __future__ import annotations

import asyncio
import math
import threading
from dataclasses import dataclass
from enum import Enum, auto, unique
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Self, cast, final

from pulsarity._core import ctx
from pulsarity._core.events import server_evt_registry
from pulsarity._core.events.broker import EventBroker
from pulsarity._core.race.ruleset import RulesetCustomFields, SafeRaceFormat
from pulsarity._core.timing_interface.timer_interface import (
    ConnectionStatus,
    FullLapData,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from pulsarity._core._protobuf.websocket_pb2 import EventID
    from pulsarity._core.events._base import ServerEventData
    from pulsarity._core.race.ruleset import RaceRuleset, SlotResult


def _validate_positive_int(value: int, name: str) -> int:
    """Validate that `value` is an integer >= 1 (excluding booleans)."""
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{name} must be an integer"
        raise TypeError(msg)

    if value < 1:
        msg = f"{name} must be >= 1"
        raise ValueError(msg)

    return value


def _validate_non_negative_int(value: int, name: str) -> int:
    """Validate that `value` is an integer >= 0 (excluding booleans)."""
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{name} must be an integer"
        raise TypeError(msg)

    if value < 0:
        msg = f"{name} must be >= 0"
        raise ValueError(msg)

    return value


def _validate_positive_timeout(timeout: float) -> float:
    """Validate that `timeout` is a positive finite number."""
    if isinstance(timeout, bool) or not isinstance(timeout, int | float):
        msg = "timeout must be a positive finite number"
        raise TypeError(msg)

    if math.isnan(timeout) or math.isinf(timeout) or timeout <= 0:
        msg = "timeout must be a positive finite number"
        raise ValueError(msg)

    return float(timeout)


@dataclass(frozen=True, slots=True, kw_only=True)
class RecordedLap:
    """Lap crossing recorded by `RecordingTimerEmitter`."""

    millis: int
    """Race-relative timestamp in milliseconds."""
    node_index: int
    """Zero-based node index on the timer."""


@dataclass(frozen=True, slots=True, kw_only=True)
class RecordedSignal:
    """Signal sample recorded by `RecordingTimerEmitter`."""

    millis: int
    """Timestamp in milliseconds."""
    node_index: int
    """Zero-based node index on the timer."""
    value: float
    """Signal strength or sample value."""


@final
class RecordingTimerEmitter:
    """In-memory `TimerEmitter` fake that records all emissions and state updates."""

    __slots__ = (
        "_enforce_thread_affinity",
        "_lap_event",
        "_laps",
        "_nodes_changed_count",
        "_settings_changed_count",
        "_signal_event",
        "_signals",
        "_status_event",
        "_statuses",
        "_thread_id",
    )

    def __init__(self, *, enforce_thread_affinity: bool = False) -> None:
        """Initialize an empty recording timer emitter.

        Args:
            enforce_thread_affinity: When `True`, require all emitter methods to
                be called from the thread that constructed this emitter.
        """
        self._enforce_thread_affinity = enforce_thread_affinity
        """Whether calls from other threads raise `RuntimeError`."""
        self._thread_id = threading.get_ident()
        """Thread identifier of the owning thread."""
        self._laps: list[RecordedLap] = []
        """Recorded lap emissions."""
        self._signals: list[RecordedSignal] = []
        """Recorded signal emissions."""
        self._statuses: list[ConnectionStatus] = []
        """Recorded connection status transitions."""
        self._nodes_changed_count = 0
        """Number of `notify_nodes_changed()` calls."""
        self._settings_changed_count = 0
        """Number of `notify_settings_changed()` calls."""
        self._lap_event: asyncio.Event | None = None
        """Lazy event woken when a lap is emitted."""
        self._signal_event: asyncio.Event | None = None
        """Lazy event woken when a signal is emitted."""
        self._status_event: asyncio.Event | None = None
        """Lazy event woken when a connection status is recorded."""

    def _check_thread(self) -> None:
        """Verify caller thread matches owning thread when affinity is enforced."""
        if self._enforce_thread_affinity and threading.get_ident() != self._thread_id:
            msg = "TimerEmitter methods must be called from the owning thread"
            raise RuntimeError(msg)

    def emit_lap(self, *, millis: int, node_index: int) -> None:
        """Record a race-relative lap crossing timestamp for `node_index`.

        Args:
            millis: Race-relative timestamp in milliseconds.
            node_index: Zero-based node index on this timer.
        """
        self._check_thread()
        self._laps.append(RecordedLap(millis=millis, node_index=node_index))

        if self._lap_event is not None:
            self._lap_event.set()

    def emit_signal(self, *, millis: int, node_index: int, value: float) -> None:
        """Record a signal sample for `node_index`.

        Args:
            millis: Timestamp in milliseconds.
            node_index: Zero-based node index on this timer.
            value: Signal strength / sample value.
        """
        self._check_thread()
        self._signals.append(
            RecordedSignal(millis=millis, node_index=node_index, value=value)
        )

        if self._signal_event is not None:
            self._signal_event.set()

    def set_connection_status(self, status: ConnectionStatus) -> None:
        """Record a hardware connection status change.

        Args:
            status: Updated `ConnectionStatus`.

        Raises:
            TypeError: If `status` is not a `ConnectionStatus` member.
        """
        self._check_thread()

        if not isinstance(status, ConnectionStatus):
            msg = "status must be a ConnectionStatus member"
            raise TypeError(msg)

        self._statuses.append(status)

        if self._status_event is not None:
            self._status_event.set()

    def notify_nodes_changed(self) -> None:
        """Record a `notify_nodes_changed()` notification."""
        self._check_thread()
        self._nodes_changed_count += 1

    def notify_settings_changed(self) -> None:
        """Record a `notify_settings_changed()` notification."""
        self._check_thread()
        self._settings_changed_count += 1

    @property
    def laps(self) -> tuple[RecordedLap, ...]:
        """All recorded lap emissions in emission order."""
        return tuple(self._laps)

    @property
    def signals(self) -> tuple[RecordedSignal, ...]:
        """All recorded signal emissions in emission order."""
        return tuple(self._signals)

    @property
    def connection_statuses(self) -> tuple[ConnectionStatus, ...]:
        """All recorded connection status transitions in emission order."""
        return tuple(self._statuses)

    @property
    def last_status(self) -> ConnectionStatus | None:
        """Most recently reported `ConnectionStatus`, or `None` if unreported."""
        if not self._statuses:
            return None

        return self._statuses[-1]

    @property
    def nodes_changed_count(self) -> int:
        """Number of times `notify_nodes_changed()` was called."""
        return self._nodes_changed_count

    @property
    def settings_changed_count(self) -> int:
        """Number of times `notify_settings_changed()` was called."""
        return self._settings_changed_count

    async def wait_for_laps(
        self, count: int = 1, *, timeout: float = 1.0
    ) -> tuple[RecordedLap, ...]:
        """Wait until at least `count` laps have been recorded.

        Args:
            count: Minimum number of recorded laps to wait for.
            timeout: Maximum wait duration in seconds.

        Returns:
            Tuple of all recorded laps once `count` is reached.

        Raises:
            ValueError: If `count < 1` or `timeout` is not a positive finite number.
            TypeError: If `count` or `timeout` has an invalid type.
            TimeoutError: If `count` laps are not recorded before `timeout`.
        """
        target = _validate_positive_int(count, "count")
        limit = _validate_positive_timeout(timeout)

        if self._lap_event is None:
            self._lap_event = asyncio.Event()

        async with asyncio.timeout(limit):
            while len(self._laps) < target:
                self._lap_event.clear()

                if len(self._laps) >= target:
                    break

                await self._lap_event.wait()

        return self.laps

    async def wait_for_signals(
        self, count: int = 1, *, timeout: float = 1.0
    ) -> tuple[RecordedSignal, ...]:
        """Wait until at least `count` signal samples have been recorded.

        Args:
            count: Minimum number of recorded signals to wait for.
            timeout: Maximum wait duration in seconds.

        Returns:
            Tuple of all recorded signals once `count` is reached.

        Raises:
            ValueError: If `count < 1` or `timeout` is not a positive finite number.
            TypeError: If `count` or `timeout` has an invalid type.
            TimeoutError: If `count` signals are not recorded before `timeout`.
        """
        target = _validate_positive_int(count, "count")
        limit = _validate_positive_timeout(timeout)

        if self._signal_event is None:
            self._signal_event = asyncio.Event()

        async with asyncio.timeout(limit):
            while len(self._signals) < target:
                self._signal_event.clear()

                if len(self._signals) >= target:
                    break

                await self._signal_event.wait()

        return self.signals

    async def wait_for_status(
        self, status: ConnectionStatus, *, timeout: float = 1.0
    ) -> None:
        """Wait until `status` is recorded via `set_connection_status()`.

        Args:
            status: Target `ConnectionStatus` to wait for.
            timeout: Maximum wait duration in seconds.

        Raises:
            TypeError: If `status` is not a `ConnectionStatus` or `timeout` is
                not numeric.
            ValueError: If `timeout` is not a positive finite number.
            TimeoutError: If `status` is not recorded before `timeout`.
        """
        if not isinstance(status, ConnectionStatus):
            msg = "status must be a ConnectionStatus member"
            raise TypeError(msg)

        limit = _validate_positive_timeout(timeout)

        if self._status_event is None:
            self._status_event = asyncio.Event()

        async with asyncio.timeout(limit):
            while status not in self._statuses:
                self._status_event.clear()

                if status in self._statuses:
                    break

                await self._status_event.wait()

    def clear(self) -> None:
        """Clear all recorded laps, signals, statuses, and notification counts."""
        self._laps.clear()
        self._signals.clear()
        self._statuses.clear()
        self._nodes_changed_count = 0
        self._settings_changed_count = 0

        if self._lap_event is not None:
            self._lap_event.clear()

        if self._signal_event is not None:
            self._signal_event.clear()

        if self._status_event is not None:
            self._status_event.clear()


@unique
class RacePhase(Enum):
    """Lifecycle phase tracked by `RaceDriver`."""

    READY = auto()
    STAGING = auto()
    RACING = auto()
    OVERTIME = auto()
    FINISHED = auto()


@final
class RaceDriver[T: RulesetCustomFields = RulesetCustomFields, U: Any = Any]:
    """Deterministic harness for stepping a `RaceRuleset` through a race."""

    __slots__ = ("_elapsed_ms", "_format", "_phase", "_ruleset", "_timer_identifier")

    def __init__(  # noqa: PLR0913
        self,
        ruleset_cls: type[RaceRuleset[T, U]],
        *,
        race_format: SafeRaceFormat[T] | None = None,
        stage_time_sec: int = 3,
        random_stage_delay: int = 0,
        unlimited_time: bool = False,
        race_time_sec: int = 120,
        overtime_sec: int = 0,
        fields: T | None = None,
        timer_identifier: str = "test-timer",
    ) -> None:
        """Initialize a `RaceDriver` around `ruleset_cls`.

        Args:
            ruleset_cls: Concrete `RaceRuleset` class under test.
            race_format: Optional pre-built `SafeRaceFormat` overriding the
                individual format parameters.
            stage_time_sec: Staging duration in seconds. Defaults to `3`.
            random_stage_delay: Random staging delay in seconds. Defaults to `0`.
            unlimited_time: Whether race time is unlimited. Defaults to `False`.
            race_time_sec: Main race duration in seconds. Defaults to `120`.
            overtime_sec: Overtime duration in seconds (`0` disables overtime).
                Defaults to `0`.
            fields: Optional custom fields instance for `ruleset_cls`. Defaults
                to instantiating `ruleset_cls.__meta__.fields()`.
            timer_identifier: Default `FullLapData.timer_identifier` for recorded
                laps. Defaults to `"test-timer"`.
        """
        if race_format is not None:
            resolved_format = race_format
        else:
            resolved_fields = (
                fields
                if fields is not None
                else cast("T", ruleset_cls.__meta__.fields())
            )
            resolved_format = SafeRaceFormat(
                stage_time_sec=stage_time_sec,
                random_stage_delay=random_stage_delay,
                unlimited_time=unlimited_time,
                race_time_sec=race_time_sec,
                overtime_sec=overtime_sec,
                fields=resolved_fields,
            )

        self._format = resolved_format
        """Immutable race format passed to the ruleset."""
        self._ruleset: RaceRuleset[T, U] = ruleset_cls(resolved_format)
        """Instantiated ruleset under test."""
        self._phase = RacePhase.READY
        """Current race lifecycle phase."""
        self._elapsed_ms = 0
        """Highest recorded lap timestamp in milliseconds."""
        self._timer_identifier = timer_identifier
        """Default timer identifier attached to recorded `FullLapData`."""

    @property
    def phase(self) -> RacePhase:
        """Current lifecycle phase of the simulated race."""
        return self._phase

    @property
    def ruleset(self) -> RaceRuleset[T, U]:
        """Underlying `RaceRuleset` instance under test."""
        return self._ruleset

    @property
    def race_format(self) -> SafeRaceFormat[T]:
        """Active `SafeRaceFormat` passed to the ruleset."""
        return self._format

    @property
    def elapsed_ms(self) -> int:
        """Highest lap timestamp recorded so far in milliseconds."""
        return self._elapsed_ms

    def stage(self) -> Self:
        """Transition from `READY` to `STAGING`.

        Returns:
            This `RaceDriver` for fluent chaining.

        Raises:
            RuntimeError: If `phase` is not `RacePhase.READY`.
        """
        if self._phase is not RacePhase.READY:
            msg = f"Cannot stage race from phase {self._phase.name}"
            raise RuntimeError(msg)

        self._phase = RacePhase.STAGING
        return self

    def start(self) -> Self:
        """Transition from `READY` or `STAGING` to `RACING`.

        Returns:
            This `RaceDriver` for fluent chaining.

        Raises:
            RuntimeError: If `phase` is not `READY` or `STAGING`.
        """
        if self._phase not in (RacePhase.READY, RacePhase.STAGING):
            msg = f"Cannot start race from phase {self._phase.name}"
            raise RuntimeError(msg)

        self._phase = RacePhase.RACING
        return self

    def enter_overtime(self) -> Self:
        """Transition from `RACING` to `OVERTIME` when overtime is enabled.

        Returns:
            This `RaceDriver` for fluent chaining.

        Raises:
            RuntimeError: If `phase` is not `RACING` or overtime is disabled.
        """
        if self._phase is not RacePhase.RACING:
            msg = f"Cannot enter overtime from phase {self._phase.name}"
            raise RuntimeError(msg)

        if not self._format.overtime_enabled:
            msg = "Overtime is not enabled for this race format"
            raise RuntimeError(msg)

        self._phase = RacePhase.OVERTIME
        return self

    def record_lap(
        self,
        slot: int,
        millis: int,
        *,
        node_index: int | None = None,
        timer_index: int = 0,
        timer_identifier: str | None = None,
    ) -> int | None:
        """Record a lap crossing for `slot` at `millis`.

        Automatically transitions from `RACING` to `OVERTIME` when overtime is
        enabled and `millis > race_format.race_time_sec * 1000`.

        Args:
            slot: Target slot index.
            millis: Race-relative lap crossing timestamp in milliseconds.
            node_index: Hardware node index. Defaults to `slot`.
            timer_index: Timer index (`0` for primary, `> 0` for split).
                Defaults to `0`.
            timer_identifier: Optional override for `FullLapData.timer_identifier`.

        Returns:
            Lap key returned by `ruleset.add_lap_record(...)`, or `None`.

        Raises:
            RuntimeError: If `phase` is not `RACING` or `OVERTIME`.
            TypeError: If `millis` or `timer_index` is not an integer.
            ValueError: If `millis` or `timer_index` is negative.
        """
        if self._phase not in (RacePhase.RACING, RacePhase.OVERTIME):
            msg = f"Cannot record lap while in phase {self._phase.name}"
            raise RuntimeError(msg)

        validated_millis = _validate_non_negative_int(millis, "millis")
        validated_timer_index = _validate_non_negative_int(timer_index, "timer_index")

        if (
            self._phase is RacePhase.RACING
            and self._format.overtime_enabled
            and validated_millis > self._format.race_time_sec * 1000
        ):
            self._phase = RacePhase.OVERTIME

        lap = FullLapData(
            millis=validated_millis,
            node_index=slot if node_index is None else node_index,
            timer_identifier=(
                self._timer_identifier if timer_identifier is None else timer_identifier
            ),
            timer_index=validated_timer_index,
        )
        self._elapsed_ms = max(self._elapsed_ms, validated_millis)
        return self._ruleset.add_lap_record(slot, lap)

    def record_laps(
        self,
        laps: Iterable[tuple[int, int]],
        *,
        timer_index: int = 0,
    ) -> tuple[int | None, ...]:
        """Record a sequence of `(slot, millis)` lap crossings in order.

        Args:
            laps: Iterable of `(slot, millis)` pairs.
            timer_index: Timer index applied to all crossings. Defaults to `0`.

        Returns:
            Tuple of lap keys returned by `record_lap()`.
        """
        return tuple(
            self.record_lap(slot, millis, timer_index=timer_index)
            for slot, millis in laps
        )

    def remove_lap(self, slot: int, key: int) -> None:
        """Remove a previously recorded lap from `slot` by its key.

        Args:
            slot: Target slot index.
            key: Lap key returned by `record_lap()`.

        Raises:
            KeyError: If `key` is not stored for `slot`.
        """
        self._ruleset.remove_lap_record(slot, key)

    def finish(self) -> tuple[SlotResult[U], ...]:
        """Transition to `FINISHED` and return the final race results.

        Returns:
            Tuple of `SlotResult` entries from `ruleset.get_race_results()`.

        Raises:
            RuntimeError: If `phase` is `READY` or already `FINISHED`.
        """
        if self._phase in (RacePhase.READY, RacePhase.FINISHED):
            msg = f"Cannot finish race from phase {self._phase.name}"
            raise RuntimeError(msg)

        self._phase = RacePhase.FINISHED
        return tuple(self._ruleset.get_race_results())

    def is_slot_done(self, slot_num: int) -> bool:
        """Return whether `slot_num` has finished according to the ruleset."""
        return self._ruleset.is_slot_done(slot_num)

    def all_slots_finished(self) -> bool:
        """Return whether all slots have finished according to the ruleset."""
        return self._ruleset.all_slots_finished()

    def results(self) -> tuple[SlotResult[U], ...]:
        """Return current `SlotResult` sequence from `ruleset.get_race_results()`."""
        return tuple(self._ruleset.get_race_results())

    def slot_result(self, slot_num: int) -> SlotResult[U] | None:
        """Return the `SlotResult` for `slot_num`, or `None` if unavailable."""
        return self._ruleset.get_slot_result(slot_num)

    def laps(self) -> tuple[FullLapData, ...]:
        """Return all `FullLapData` records currently stored in the ruleset."""
        return tuple(self._ruleset.get_laps_iterable())


@dataclass(frozen=True, slots=True, kw_only=True)
class DispatchedEvent:
    """Record of an event dispatched through `EventDispatcher`."""

    event_id: EventID
    """Protocol buffer `EventID` that was dispatched."""
    payload: Mapping[str, Any]
    """Read-only callback payload dictionary passed to registered callbacks."""


@final
class EventDispatcher:
    """Helper for triggering typed Pulsarity events in plugin tests."""

    __slots__ = ("_broker", "_dispatched")

    def __init__(self, *, broker: EventBroker | None = None) -> None:
        """Initialize an event dispatcher.

        Args:
            broker: Optional explicit `EventBroker` to dispatch against. When
                omitted, uses `ctx.event_broker` at dispatch time.
        """
        self._broker = broker
        """Explicitly bound broker, or `None` to resolve from `ctx`."""
        self._dispatched: list[DispatchedEvent] = []
        """History of events dispatched through this helper."""

    def _resolve_broker(self) -> EventBroker:
        """Return the bound `EventBroker` or active `ctx.event_broker`."""
        if self._broker is not None:
            return self._broker

        broker = getattr(ctx, "event_broker", None)

        if broker is None:
            msg = "No active EventBroker; enter plugin_test_context() first"
            raise RuntimeError(msg)

        if not isinstance(broker, EventBroker):
            msg = "ctx.event_broker must be an EventBroker instance"
            raise TypeError(msg)

        return broker

    @staticmethod
    def _build_event(event_id: EventID, payload: dict[str, Any]) -> ServerEventData:
        """Instantiate the registered `ServerEventData` subclass for `event_id`."""
        event_cls = server_evt_registry.get(event_id)

        if event_cls is None:
            msg = f"Unsupported server event: {event_id!r}"
            raise ValueError(msg)

        return event_cls(**payload)

    async def dispatch(
        self,
        event_id: EventID,
        *,
        timeout: float | None = 5.0,
        **payload: Any,
    ) -> dict[str, Any]:
        """Trigger `event_id` synchronously to completion for all callbacks.

        Args:
            event_id: `EventID` enum member to dispatch.
            timeout: Per-callback timeout in seconds, or `None` for no timeout.
                Defaults to `5.0`.
            **payload: Keyword arguments forwarded to the server event dataclass.

        Returns:
            Callback payload dictionary produced by the event.

        Raises:
            RuntimeError: If no `EventBroker` is active.
            ValueError: If `event_id` has no registered server event class.
            TypeError: If `payload` does not match the event dataclass fields.
        """
        broker = self._resolve_broker()
        event = self._build_event(event_id, payload)
        await broker.trigger(event, timeout=timeout)
        cb_data = event.to_callback_data()
        self._dispatched.append(
            DispatchedEvent(event_id=event_id, payload=MappingProxyType(cb_data))
        )
        return dict(cb_data)

    def dispatch_background(
        self,
        event_id: EventID,
        **payload: Any,
    ) -> dict[str, Any]:
        """Schedule `event_id` callbacks in the background.

        Args:
            event_id: `EventID` enum member to dispatch.
            **payload: Keyword arguments forwarded to the server event dataclass.

        Returns:
            Callback payload dictionary produced by the event.

        Raises:
            RuntimeError: If no `EventBroker` is active.
            ValueError: If `event_id` has no registered server event class.
            TypeError: If `payload` does not match the event dataclass fields.
        """
        broker = self._resolve_broker()
        event = self._build_event(event_id, payload)
        broker.trigger_background(event)
        cb_data = event.to_callback_data()
        self._dispatched.append(
            DispatchedEvent(event_id=event_id, payload=MappingProxyType(cb_data))
        )
        return dict(cb_data)

    @property
    def dispatched(self) -> tuple[DispatchedEvent, ...]:
        """All events dispatched through this helper in order."""
        return tuple(self._dispatched)

    def clear(self) -> None:
        """Clear the recorded dispatch history."""
        self._dispatched.clear()
