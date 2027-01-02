"""Race management."""

import logging
import math
import secrets
from enum import Enum, auto, unique
from typing import TYPE_CHECKING, Final, NamedTuple, final

import pulsarity._core.events.server as server_evts
from pulsarity._core import ctx

if TYPE_CHECKING:
    from asyncio import TimerHandle

    from pulsarity._core.race.ruleset import RulesetCustomFields, SafeRaceFormat

logger = logging.getLogger(__name__)
rng = secrets.SystemRandom()

DEFAULT_START_WAKEUP_DRIFT_WARN_MS: Final[float] = 10.0


def calculate_wakeup_drift_ms(scheduled_start: float, actual_start: float) -> float:
    """Calculate race-start wakeup drift in milliseconds.

    Args:
        scheduled_start: Target monotonic loop timestamp passed to `call_at`.
        actual_start: Actual monotonic loop timestamp observed when `_start` ran.

    Returns:
        Signed wakeup drift in milliseconds
        (`(actual_start - scheduled_start) * 1000.0`).
    """
    return (actual_start - scheduled_start) * 1000.0


def _validate_wakeup_drift_warn_ms(threshold_ms: float) -> float:
    """Validate and normalize the race-start wakeup drift warning threshold.

    Args:
        threshold_ms: Threshold in milliseconds above which a warning is logged.

    Returns:
        Validated threshold as a non-negative finite `float`.

    Raises:
        TypeError: If `threshold_ms` is a `bool` or not an `int` or `float`.
        ValueError: If `threshold_ms` is negative or non-finite.
    """
    if isinstance(threshold_ms, bool) or not isinstance(threshold_ms, int | float):
        msg = "wakeup_drift_warn_ms must be a number"
        raise TypeError(msg)

    if not math.isfinite(threshold_ms) or threshold_ms < 0.0:
        msg = "wakeup_drift_warn_ms must be a finite non-negative number"
        raise ValueError(msg)

    return float(threshold_ms)


@unique
class RaceStatus(Enum):
    """Current status of system."""

    READY = auto()
    """Ready to start a new race, no race running"""
    SCHEDULED = auto()
    """The race is scheduled to occur"""
    STAGING = auto()
    """System is staging; Race begins imminently"""
    RACING = auto()
    """Racing is underway"""
    OVERTIME = auto()
    """The duration of the race has been exceeded; Racing is still underway"""
    PAUSED = auto()
    """Racing is paused"""
    STOPPED = auto()
    """System no longer listening for lap crossings"""

    @property
    def is_underway(self) -> bool:
        """Whether the race is actively underway (`RACING` or `OVERTIME`)."""
        return self is RaceStatus.RACING or self is RaceStatus.OVERTIME

    @property
    def is_finished(self) -> bool:
        """Whether the main race duration has finished (`OVERTIME` or `STOPPED`)."""
        return self is RaceStatus.OVERTIME or self is RaceStatus.STOPPED

    @property
    def is_prerace(self) -> bool:
        """Whether the race has not yet started (`READY`, `SCHEDULED`, or `STAGING`)."""
        return (
            self is RaceStatus.READY
            or self is RaceStatus.SCHEDULED
            or self is RaceStatus.STAGING
        )

    @property
    def is_preparation(self) -> bool:
        """Whether the race is in pre-start preparation (`SCHEDULED` or `STAGING`)."""
        return self is RaceStatus.SCHEDULED or self is RaceStatus.STAGING


class _RaceEventRecord(NamedTuple):
    status: RaceStatus
    timestamp: float


@final
class RaceStateManager:
    """Manager for conducting races. Acts as a finite state machine."""

    __slots__ = (
        "_duration_cache",
        "_format",
        "_last_start_wakeup_drift_ms",
        "_program_handle",
        "_race_records",
        "_status",
        "_wakeup_drift_warn_ms",
    )

    def __init__(
        self,
        *,
        wakeup_drift_warn_ms: float = DEFAULT_START_WAKEUP_DRIFT_WARN_MS,
    ) -> None:
        self._duration_cache: float = 0.0
        """Cached race duration based on RaceStatus records"""
        self._race_records: list[_RaceEventRecord] = []
        """The sequence of the race"""
        self._program_handle: TimerHandle | None = None
        """The handle for managine the race sequence"""
        self._status: RaceStatus = RaceStatus.READY
        """Internal status of the race"""
        self._format: SafeRaceFormat[RulesetCustomFields] | None = None
        """The current race format"""
        self._wakeup_drift_warn_ms: float = _validate_wakeup_drift_warn_ms(
            wakeup_drift_warn_ms
        )
        """Warning threshold in milliseconds for race-start wakeup drift"""
        self._last_start_wakeup_drift_ms: float | None = None
        """Measured wakeup drift in milliseconds for the current/last race start"""

    @property
    def status(self) -> RaceStatus:
        """The current status of the race."""
        return self._status

    @property
    def wakeup_drift_warn_ms(self) -> float:
        """Warning threshold in milliseconds for race-start wakeup drift."""
        return self._wakeup_drift_warn_ms

    @property
    def last_start_wakeup_drift_ms(self) -> float | None:
        """Measured wakeup drift in milliseconds for the most recent race start."""
        return self._last_start_wakeup_drift_ms

    def _get_duration_cache(self) -> float:
        """Cache of the calculated race duration based on RaceStatus state changes."""
        if self._duration_cache:
            return self._duration_cache

        race_duration: float = 0.0
        race_period_start: float = 0.0
        last_status: RaceStatus | None = None

        timestamp: float = 0.0
        for status, timestamp in self._race_records:
            if status is RaceStatus.RACING:
                race_period_start = timestamp

            elif status is RaceStatus.OVERTIME:
                if last_status is not RaceStatus.RACING:
                    race_period_start = timestamp

            elif status is RaceStatus.PAUSED:
                race_duration += timestamp - race_period_start

            elif status is RaceStatus.STOPPED:
                if last_status is not None and last_status.is_underway:
                    race_duration += timestamp - race_period_start
                break

            last_status = status

        self._duration_cache = race_duration
        return self._duration_cache

    def get_race_time(self) -> float:
        """The current time of the race.

        Raises:
            RuntimeError: The mamanger did not have records while in a non PreRace state

        Returns:
            The race time
        """
        if self.status.is_prerace:
            return 0.0

        if not self._race_records:
            msg = "Unexpected empty records"
            raise RuntimeError(msg)

        duration = self._get_duration_cache()

        last_status, timestamp = self._race_records[-1]
        if last_status.is_underway:
            return duration + (ctx.evt_loop.time() - timestamp)

        return duration

    def get_race_start_time(self) -> float:
        """The start time of the race.

        Raises:
            RuntimeError: The race is not active

        Returns:
            The start timestamp
        """
        for record in self._race_records:
            if record.status is RaceStatus.RACING:
                return record.timestamp
        msg = "Race not underway"
        raise RuntimeError(msg)

    def get_race_finish_time(self) -> float:
        """The finish time of the race.

        Raises:
            RuntimeError: The race is not active

        Returns:
            The finish timestamp
        """
        for record in self._race_records:
            if record.status.is_finished:
                return record.timestamp
        msg = "Race not finished"
        raise RuntimeError(msg)

    def get_race_stop_time(self) -> float:
        """The stop time of the race.

        :raises RuntimeError: When race is not active
        :return: The stop timestamp
        """
        for record in self._race_records:
            if record.status is RaceStatus.STOPPED:
                return record.timestamp
        msg = "Race not stopped"
        raise RuntimeError(msg)

    def _set_status(self, status: RaceStatus) -> None:
        """Set the current status of the race and create a record of status change.

        Args:
            status: The status to set the the manager to
        """
        self._status = status
        self._race_records.append(_RaceEventRecord(status, ctx.evt_loop.time()))
        self._duration_cache = 0.0

    def schedule_race(
        self, format_: SafeRaceFormat[RulesetCustomFields], assigned_start: float
    ) -> None:
        """Schedule the sequence of events for the race.

        Args:
            format_: The race format to use
            assigned_start: The event loop monotonic start  time of the race.

        Raises:
            ValueError: Provided value is in the past
            RuntimeError: Manager is not in the READY state.
        """
        if assigned_start < ctx.evt_loop.time():
            msg = "Assigned start is in the past"
            raise ValueError(msg)

        _random_delay = format_.random_stage_delay * rng.random() * 0.001
        start_delay = format_.stage_time_sec + _random_delay
        start_time = assigned_start + start_delay

        if self.status is RaceStatus.READY:
            self._format = format_
            self._program_handle = ctx.evt_loop.call_at(
                assigned_start,
                self._stage,
                start_time,
            )
            self._set_status(RaceStatus.SCHEDULED)

        else:
            msg = f"Unable to schedule race when status is not {RaceStatus.READY}"
            raise RuntimeError(msg)

    def stop_race(self) -> None:
        """Stop the race."""
        if self._program_handle is not None:
            self._program_handle.cancel()
            self._program_handle = None

        if self.status.is_preparation:
            self._status = RaceStatus.READY
            self._race_records.clear()
            logger.info("Stopped race before start. Race manager reset")
            ctx.event_broker.trigger_background(server_evts.RaceStop())

        elif self.status is RaceStatus.RACING:
            self._set_status(RaceStatus.STOPPED)
            logger.info("Race stopped")
            ctx.event_broker.trigger_background(server_evts.RaceFinish())
            ctx.event_broker.trigger_background(server_evts.RaceStop())

        elif self.status is RaceStatus.OVERTIME:
            self._set_status(RaceStatus.STOPPED)
            logger.info("Race stopped")
            ctx.event_broker.trigger_background(server_evts.RaceStop())

        elif self.status is RaceStatus.PAUSED:
            for record in reversed(self._race_records):
                if record.status.is_underway:
                    break
            else:
                msg = "Underway status not found in paused race records"
                raise RuntimeError(msg)

            was_racing = record.status is RaceStatus.RACING
            self._set_status(RaceStatus.STOPPED)
            logger.info("Race stopped")

            if was_racing:
                ctx.event_broker.trigger_background(server_evts.RaceFinish())

            ctx.event_broker.trigger_background(server_evts.RaceStop())

    def pause_race(self) -> None:
        """Pause the race."""
        if self.status.is_underway:
            if self._program_handle is not None:
                self._program_handle.cancel()
                self._program_handle = None

            self._set_status(RaceStatus.PAUSED)
            logger.info("Race paused")
            ctx.event_broker.trigger_background(server_evts.RacePause())

    def resume_race(self) -> None:
        """Resme the race."""
        if self.status is not RaceStatus.PAUSED:
            msg = "Unable to resume a race state when race status is not paused"
            raise RuntimeError(msg)

        if self._format is None:
            msg = "Can not resume a race with an unset schedule"
            raise RuntimeError(msg)

        for record in reversed(self._race_records):
            if record.status.is_underway:
                break
        else:
            msg = "Underway status not found in paused race records"
            raise RuntimeError(msg)

        if self._format.unlimited_time:
            self._set_status(RaceStatus.RACING)

        elif (time_ := self.get_race_time()) < self._format.race_time_sec:
            remaining_duration = self._format.race_time_sec - time_
            self._program_handle = ctx.evt_loop.call_later(
                remaining_duration,
                self._finish,
            )
            self._set_status(RaceStatus.RACING)

        elif self._format.overtime_sec < 0:
            self._set_status(RaceStatus.OVERTIME)

        else:
            remaining_duration = (
                self._format.race_time_sec + self._format.overtime_sec - time_
            )
            self._program_handle = ctx.evt_loop.call_later(
                remaining_duration,
                self._stop,
            )
            self._set_status(RaceStatus.OVERTIME)

        ctx.event_broker.trigger_background(server_evts.RaceResume())
        logger.info("Race resumed")

    def _stage(self, start_time: float) -> None:
        """Put the system into staging mode and schedules the start state.

        Args:
            start_time: The time to start to schedule race start

        Raises:
            RuntimeError: The schedule is unset
        """
        if self._format is None:
            msg = "Can not stage a race with an unset schedule"
            raise RuntimeError(msg)

        self._set_status(RaceStatus.STAGING)
        stage_start_ms = self._race_records[-1].timestamp * 1000.0
        target_start_ms = start_time * 1000.0
        self._program_handle = ctx.evt_loop.call_at(
            start_time,
            self._start,
            start_time,
        )
        logger.info("Race scheduled for %d", start_time)
        ctx.event_broker.trigger_background(
            server_evts.RaceStage(
                stage_start_ms=stage_start_ms,
                target_start_ms=target_start_ms,
                stage_time_sec=max(0, self._format.stage_time_sec),
                random_stage_delay_ms=max(0, self._format.random_stage_delay),
            )
        )

    def _start(self, scheduled_start_time: float) -> None:
        """Put the system into race mode. Schedules the next state if applicable.

        Args:
            scheduled_start_time: Target monotonic loop timestamp passed to `call_at`.

        Raises:
            RuntimeError: The schedule is unset
        """
        if self._format is None:
            msg = "Can not start a race with an unset schedule"
            raise RuntimeError(msg)

        self._set_status(RaceStatus.RACING)
        actual_start = self._race_records[-1].timestamp
        wakeup_drift_ms = calculate_wakeup_drift_ms(scheduled_start_time, actual_start)
        self._last_start_wakeup_drift_ms = wakeup_drift_ms

        if not self._format.unlimited_time:
            self._program_handle = ctx.evt_loop.call_later(
                self._format.race_time_sec,
                self._finish,
            )

        else:
            self._program_handle = None

        logger.info("Race started (wakeup drift: %.3f ms)", wakeup_drift_ms)

        if wakeup_drift_ms > self._wakeup_drift_warn_ms:
            logger.warning(
                "Race start wakeup drift %.3f ms exceeded threshold %.3f ms; "
                "event loop may be blocked",
                wakeup_drift_ms,
                self._wakeup_drift_warn_ms,
            )

        ctx.event_broker.trigger_background(server_evts.RaceStart())

    def _finish(self) -> None:
        """Put the system into overtime mode.

        Schedules or runs the next state if applicable.

        Raises:
            RuntimeError: The schedule is unset
        """
        if self._format is None:
            msg = "Can not finish a race with an unset schedule"
            raise RuntimeError(msg)

        if self._format.overtime_sec > 0:
            self._program_handle = ctx.evt_loop.call_later(
                self._format.overtime_sec,
                self._stop,
            )
            self._set_status(RaceStatus.OVERTIME)
            logger.info("Entering race overtime")
            ctx.event_broker.trigger_background(server_evts.RaceFinish())

        elif self._format.overtime_sec == 0:
            self._set_status(RaceStatus.STOPPED)
            self._program_handle = None
            logger.info("Race stopped")
            ctx.event_broker.trigger_background(server_evts.RaceFinish())
            ctx.event_broker.trigger_background(server_evts.RaceStop())

        else:
            self._program_handle = None
            self._set_status(RaceStatus.OVERTIME)
            logger.info("Entering unlimited race overtime")
            ctx.event_broker.trigger_background(server_evts.RaceFinish())

    def _stop(self) -> None:
        """Put the system into race stop mode."""
        self._set_status(RaceStatus.STOPPED)
        self._program_handle = None
        logger.info("Race stopped")
        ctx.event_broker.trigger_background(server_evts.RaceStop())

    def reset(self) -> None:
        """Reset the manager for the next race."""
        if self.status is RaceStatus.STOPPED:
            self._format = None
            self._duration_cache = 0.0
            self._last_start_wakeup_drift_ms = None
            self._race_records.clear()
            self._status = RaceStatus.READY
            logger.info("Race manager reset")
        else:
            msg = "Unable to reset race state when race status is not stopped"
            raise RuntimeError(msg)
