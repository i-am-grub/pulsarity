"""Race state/timing management."""

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple, final

from pulsarity._core import ctx
from pulsarity._core._protobuf import database_pb2
from pulsarity._core.database.event.lap import Lap
from pulsarity._core.database.event.signal import SignalHistory
from pulsarity._core.race._state import RaceStateManager, RaceStatus
from pulsarity._core.race.ruleset import (
    RaceRuleset,
    SafeRaceFormat,
)
from pulsarity._core.timing_interface._overlays import (
    HeatOverlaySnapshot,
    delete_pilot_overrides,
    delete_slot_overrides,
    load_heat_overlay_snapshot,
    set_pilot_overrides,
    set_slot_overrides,
)
from pulsarity._core.utils import config

if TYPE_CHECKING:
    import uuid
    from collections.abc import Generator, Iterable, Mapping

    from pulsarity._core.database.event.raceformat import RaceFormat
    from pulsarity._core.timing_interface.timer_interface import (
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


class _SignalKey(NamedTuple):
    node_index: int
    timer_index: int
    timer_uid: str


def _sort_history(history: _SignalHistory) -> _SignalHistoryTuple:
    """Sort the history based on the millis."""
    return _SignalHistoryTuple(
        *zip(*sorted(zip(history.millis, history.value, strict=True)), strict=True)
    )


SlotData = dict[tuple[int, str], _SignalHistory]


@final
class RaceManager:
    """Links race state/timing and race data."""

    def __init__(self) -> None:
        self._state = RaceStateManager(
            wakeup_drift_warn_ms=config.config_manager.general.race_start_drift_warn_ms
        )
        """The underlying race state manager"""
        self._save_lock = asyncio.Lock()
        """Save in progress lock"""
        self._signal_data: dict[_SignalKey, _SignalHistory] = defaultdict(
            _SignalHistory
        )
        """Race signal data storage. Key = (node_index, timer_index, timer_uid)"""
        self._ruleset: RaceRuleset[Any, Any] | None = None
        """The ruleset used for processing race data"""
        self._heat_snapshot: HeatOverlaySnapshot | None = None
        """Loaded heat slot bindings and timer overrides, or `None` when unloaded."""

    @property
    def loaded_heat_id(self) -> int | None:
        """Primary key of the currently loaded heat, or `None` when unloaded."""
        if self._heat_snapshot is None:
            return None

        return self._heat_snapshot.heat_id

    async def load_heat(self, heat_id: int) -> None:
        """Load `heat_id`, retrieving and applying its timer `NodeSettings` overlays.

        Args:
            heat_id: Primary key of the `Heat` to load.

        Raises:
            RuntimeError: If `status` is not `RaceStatus.READY`.
            LookupError: If no `Heat` exists with `heat_id`.
        """
        if self.status is not RaceStatus.READY:
            msg = f"Unable to load heat when status is not {RaceStatus.READY}"
            raise RuntimeError(msg)

        snapshot = await load_heat_overlay_snapshot(heat_id)
        self._heat_snapshot = snapshot
        await ctx.timer_manager.apply_overlays(snapshot)

    async def unload_heat(self) -> None:
        """Unload the current heat and revert active timer overlays to baseline.

        Raises:
            RuntimeError: If `status` is not `RaceStatus.READY`.
        """
        if self.status is not RaceStatus.READY:
            msg = f"Unable to unload heat when status is not {RaceStatus.READY}"
            raise RuntimeError(msg)

        if self._heat_snapshot is None:
            return

        self._heat_snapshot = None
        await ctx.timer_manager.clear_overlays()

    async def _refresh_loaded_heat_overlays(
        self,
        timer_uid: str,
        timer_uuid: uuid.UUID | None,
    ) -> None:
        """Reload the active heat's overrides and push updates to matching timers."""
        if self._heat_snapshot is None:
            return

        snapshot = await load_heat_overlay_snapshot(self._heat_snapshot.heat_id)
        self._heat_snapshot = snapshot
        await ctx.timer_manager.apply_overlays(
            snapshot,
            timer_uid=timer_uid,
            timer_uuid=timer_uuid,
        )

    async def set_pilot_node_overrides(
        self,
        pilot_id: int,
        timer_uid: str,
        updates: Mapping[str, object],
        *,
        timer_uuid: uuid.UUID | None = None,
        node_index: int | None = None,
    ) -> None:
        """Persist pilot overrides to `event.db` and live-push if pilot is loaded."""
        await set_pilot_overrides(
            pilot_id,
            timer_uid,
            updates,
            timer_uuid=timer_uuid,
            node_index=node_index,
        )

        if self._heat_snapshot is not None and any(
            b.pilot_id == pilot_id for b in self._heat_snapshot.slots_by_node.values()
        ):
            await self._refresh_loaded_heat_overlays(timer_uid, timer_uuid)

    async def delete_pilot_node_overrides(
        self,
        pilot_id: int,
        timer_uid: str,
        field_names: Iterable[str] | None = None,
        *,
        timer_uuid: uuid.UUID | None = None,
        node_index: int | None = None,
    ) -> int:
        """Delete pilot overrides from `event.db` and live-push if pilot is loaded."""
        deleted = await delete_pilot_overrides(
            pilot_id,
            timer_uid,
            field_names,
            timer_uuid=timer_uuid,
            node_index=node_index,
        )

        if (
            deleted
            and self._heat_snapshot is not None
            and any(
                b.pilot_id == pilot_id
                for b in self._heat_snapshot.slots_by_node.values()
            )
        ):
            await self._refresh_loaded_heat_overlays(timer_uid, timer_uuid)

        return deleted

    async def set_slot_node_overrides(
        self,
        slot_id: int,
        timer_uid: str,
        updates: Mapping[str, object],
        *,
        timer_uuid: uuid.UUID | None = None,
    ) -> None:
        """Persist slot overrides to `event.db` and live-push if slot is loaded."""
        await set_slot_overrides(
            slot_id,
            timer_uid,
            updates,
            timer_uuid=timer_uuid,
        )

        if self._heat_snapshot is not None and any(
            b.slot_id == slot_id for b in self._heat_snapshot.slots_by_node.values()
        ):
            await self._refresh_loaded_heat_overlays(timer_uid, timer_uuid)

    async def delete_slot_node_overrides(
        self,
        slot_id: int,
        timer_uid: str,
        field_names: Iterable[str] | None = None,
        *,
        timer_uuid: uuid.UUID | None = None,
    ) -> int:
        """Delete slot overrides from `event.db` and live-push if slot is loaded."""
        deleted = await delete_slot_overrides(
            slot_id,
            timer_uid,
            field_names,
            timer_uuid=timer_uuid,
        )

        if (
            deleted
            and self._heat_snapshot is not None
            and any(
                b.slot_id == slot_id for b in self._heat_snapshot.slots_by_node.values()
            )
        ):
            await self._refresh_loaded_heat_overlays(timer_uid, timer_uuid)

        return deleted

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

        ruleset = ctx.ruleset_registry.get(format_.ruleset_id)
        safe_format = SafeRaceFormat.from_format(format_)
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
        if self.status.is_underway:
            self.add_lap_record(slot, record)

    def add_signal_record(self, record: FullSignalData) -> None:
        """Add a signal record to the race manager.

        Args:
            record: The signal record to store
        """
        key = _SignalKey(record.node_index, record.timer_index, record.timer_uid)
        a = self._signal_data[key]
        a.millis.append(record.millis)
        a.value.append(record.value)

    def status_aware_signal_record(self, record: FullSignalData) -> None:
        """Add a signal record to the race manager if the race status is underway.

        Args:
            record: The signal record to store
        """
        if self.status.is_underway:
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
        if self._ruleset is not None and self._heat_snapshot is not None:
            slots_by_node = self._heat_snapshot.slots_by_node
            laps = [
                Lap(
                    slot_id=binding.slot_id,
                    millis=lap.millis,
                    timer_index=lap.timer_index,
                )
                for lap in self._ruleset.get_laps_iterable()
                if (binding := slots_by_node.get(lap.node_index)) is not None
            ]

            if laps:
                await Lap.bulk_create(laps, batch_size=25)
        else:
            msg = "Unable to save laps when process is not set"
            raise RuntimeError(msg)

    async def _save_signal_data(self) -> None:
        """Saves the signal history to the database.

        Each history is lazily processed before it is written to the database.
        """
        if self._heat_snapshot is None:
            return

        slots_by_node = self._heat_snapshot.slots_by_node

        def generate_slot_history() -> Generator[SignalHistory]:
            for (node_index, idx, timer_uid), history in self._signal_data.items():
                binding = slots_by_node.get(node_index)

                if binding is None:
                    continue

                sorted_history = _sort_history(history)
                yield SignalHistory(
                    slot_id=binding.slot_id,
                    timer_index=idx,
                    timer_uid=timer_uid,
                    history=database_pb2.SignalHistory(
                        millis=sorted_history.millis, value=sorted_history.value
                    ),
                )

        histories = list(generate_slot_history())

        if histories:
            await SignalHistory.bulk_create(histories, batch_size=5)

    async def save_race_data(self) -> None:
        """Saves the race data to the database.

        Raises:
            RuntimeError: If `status` is `RaceStatus.STOPPED` and no heat is loaded.
        """
        if self._state.status is RaceStatus.STOPPED:
            if self._heat_snapshot is None:
                msg = "Cannot save race data without a loaded heat"
                raise RuntimeError(msg)

            async with self._save_lock, asyncio.TaskGroup() as tg:
                tg.create_task(self._save_lap_data())
                tg.create_task(self._save_signal_data())
