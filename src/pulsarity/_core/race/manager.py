"""Race state/timing management."""

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple, final

from pulsarity._core._protobuf import database_pb2
from pulsarity._core.database.lap import Lap
from pulsarity._core.database.signal import SignalHistory
from pulsarity._core.race._state import RaceStateManager, RaceStatus
from pulsarity._core.race.ruleset import (
    RaceRuleset,
    RaceRulesetManager,
    RulesetCustomFields,
    SafeRaceFormat,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from pulsarity._core.database.raceformat import RaceFormat
    from pulsarity._core.timing_interface.timer_manager import (
        FullLapData,
        FullSignalData,
    )


@dataclass(frozen=True, slots=True)
class _SignalHistory:
    millis: list[int] = field(default_factory=list)
    value: list[float] = field(default_factory=list)


class _SignalHistoryTuple(NamedTuple):
    millis: tuple[int, ...]
    value: tuple[float, ...]


def _sort_history(history: _SignalHistory) -> _SignalHistoryTuple:
    """Sort the history based on the millis."""
    return _SignalHistoryTuple(
        *zip(*sorted(zip(history.millis, history.value, strict=True)), strict=True)
    )


SlotData = dict[tuple[int, str], _SignalHistory]


@final
class RaceManager:
    """Links race state/timing and race data."""

    ___slots__ = ("_state", "_save_lock", "_signal_data", "_ruleset")

    def __init__(self) -> None:
        self._state = RaceStateManager()
        """The underlying race state manager"""
        self._save_lock = asyncio.Lock()
        """Save in progress lock"""
        self._signal_data: dict[int, dict[tuple[int, str], _SignalHistory]] = (
            defaultdict(lambda: defaultdict(_SignalHistory))
        )
        """Race signal data storage"""
        self._ruleset: RaceRuleset[RulesetCustomFields, Any] | None = None
        """The ruleset used for processing race data"""

    @property
    def status(self) -> RaceStatus:
        """The current status of the race."""
        return self._state.status

    def get_race_time(self) -> float:
        """The current time of the race."""
        return self._state.get_race_time()

    def get_race_start_time(self) -> float:
        """The start time of the race.

        Returns:
            The start timestamp
        """
        return self._state.get_race_start_time()

    def get_race_finish_time(self) -> float:
        """The finish time of the race.

        Returns:
            The finish timestamp
        """
        return self._state.get_race_finish_time()

    def get_race_stop_time(self) -> float:
        """The stop time of the race.

        Returns:
            The stop timestamp
        """
        return self._state.get_race_stop_time()

    def schedule_race(self, format_: RaceFormat, assigned_start: float) -> None:
        """Schedule the sequence of events for the race.

        Args:
            format_: The race format to use
            assigned_start: The event loop monotonic start time of the race.

        Raises:
            RuntimeError: Race status is not READY
        """
        if self.status is not RaceStatus.READY:
            msg = f"Unable to schedule race when status is not {RaceStatus.READY}"
            raise RuntimeError(msg)

        ruleset = RaceRulesetManager.get_ruleset(format_.ruleset_id)
        safe_format: SafeRaceFormat[RulesetCustomFields] = SafeRaceFormat.from_format(
            format_
        )
        self._ruleset = ruleset(safe_format)
        self._state.schedule_race(safe_format, assigned_start)

    def stop_race(self) -> None:
        """Stop the race."""
        self._state.stop_race()

    def pause_race(self) -> None:
        """Pause the race."""
        self._state.pause_race()

    async def reset(self) -> None:
        """Reset the manager for the next race.

        The reset can only occur when the race has been stopped.

        `WARNING`: This will clear all unsaved data
        """
        if self._state.status is RaceStatus.STOPPED:
            async with self._save_lock:
                self._state.reset()
                self._ruleset = None
                self._signal_data.clear()

    def add_lap_record(self, slot: int, record: FullLapData) -> None:
        """Add lap record to the ruleset instance.

        Args:
            slot: Slot to assign the lap record
            record: The lap data

        Raises:
            RuntimeError: Ruleset is not set
        """
        if self._ruleset is not None:
            self._ruleset.add_lap_record(slot, record)
        else:
            msg = "Unable to add record when ruleset is not set"
            raise RuntimeError(msg)

    def status_aware_lap_record(self, slot: int, record: FullLapData) -> None:
        """Add a lap record to the ruleset instance if the race status is underway.

        Args:
            slot: The slot to add the lap record to
            record: The lap record to add
        """
        if self.status in RaceStatus.UNDERWAY:
            self.add_lap_record(slot, record)

    def add_signal_record(self, record: FullSignalData) -> None:
        """Add a signal record to the race manager.

        Args:
            record: The signal record to store
        """
        key = (record.timer_index, record.timer_identifier)
        a = self._signal_data[record.node_index][key]
        a.millis.append(record.millis)
        a.value.append(record.value)

    def status_aware_signal_record(self, record: FullSignalData) -> None:
        """Add a signal record to the race manager if the race status is underway.

        Args:
            record: The signal record to store
        """
        if self.status in RaceStatus.UNDERWAY:
            self.add_signal_record(record)

    def remove_lap_record(self, slot: int, key: int) -> None:
        """Add remove record from the ruleset instance.

        Args:
            slot: Slot to assign the lap record
            key: The key to use for removing the record

        Raises:
            ValueError: Invalid value for lap key
            RuntimeError: Ruleset not set
        """
        if self._ruleset is not None:
            try:
                self._ruleset.remove_lap_record(slot, key)
            except KeyError as ex:
                msg = "Invalid value for lap key"
                raise ValueError(msg) from ex
        else:
            msg = "Unable to remove record when ruleset is not set"
            raise RuntimeError(msg)

    async def _save_lap_data(self) -> None:
        """Saves the lap data to the database."""
        if self._ruleset is not None:
            laps = (
                Lap(
                    slot_id=lap.node_index,
                    millis=lap.millis,
                    timer_index=lap.timer_index,
                    timer_identifier=lap.timer_identifier,
                )
                for lap in self._ruleset.get_laps_iterable()
            )
            await Lap.bulk_create(laps, batch_size=25)
        else:
            msg = "Unable to save laps when process is not set"
            raise RuntimeError(msg)

    async def _save_signal_data(self) -> None:
        """Saves the signal history to the database.

        Each history is lazily processed before it is written to the database.
        """

        def generate_slot_history(
            slot: int, slot_data: SlotData
        ) -> Generator[SignalHistory]:
            for (idx, ident), history in slot_data.items():
                sorted_history = _sort_history(history)
                yield SignalHistory(
                    slot_id=slot,
                    timer_index=idx,
                    timer_identifier=ident,
                    history=database_pb2.SignalHistory(
                        millis=sorted_history.millis, value=sorted_history.value
                    ),
                )

        def generate_slot_data() -> Generator[SignalHistory]:
            for slot, slot_data in self._signal_data.items():
                yield from generate_slot_history(slot, slot_data)

        await SignalHistory.bulk_create(generate_slot_data(), batch_size=5)

    async def save_race_data(self) -> None:
        """Saves the race data to the database."""
        if self._state.status is RaceStatus.STOPPED:
            async with self._save_lock, asyncio.TaskGroup() as tg:
                tg.create_task(self._save_lap_data())
                tg.create_task(self._save_signal_data())
