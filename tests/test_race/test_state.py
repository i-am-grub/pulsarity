"""
Test the race manager
"""

import asyncio
import time
from typing import TYPE_CHECKING

import pytest
from pulsarity._core.race._state import RaceStateManager, RaceStatus
from pulsarity._core.race.ruleset import RulesetCustomFields, SafeRaceFormat
from pulsarity._core.utils import background

if TYPE_CHECKING:
    from pulsarity._core.database import RaceFormat


@pytest.fixture(name="race_manager")
def _race_manager() -> RaceStateManager:
    """Provide a fresh RaceStateManager instance."""
    return RaceStateManager()


def schedule_to_safe(schedule: RaceFormat) -> SafeRaceFormat[RulesetCustomFields]:
    """Convert a database RaceFormat into an immutable SafeRaceFormat."""
    return SafeRaceFormat(
        stage_time_sec=schedule.stage_time_sec,
        random_stage_delay=schedule.random_stage_delay,
        unlimited_time=schedule.unlimited_time,
        race_time_sec=schedule.race_time_sec,
        overtime_sec=schedule.overtime_sec,
        fields=RulesetCustomFields(),
    )


def future_schedule(limited_schedule: RaceFormat, race_manager: RaceStateManager):
    """
    Schedules a race 1 second into the future
    """

    schedule_offset = 1
    schedule_time = time.monotonic() + schedule_offset

    safe_format = schedule_to_safe(limited_schedule)
    race_manager.schedule_race(safe_format, assigned_start=schedule_time)
    return schedule_offset


@pytest.mark.parametrize(
    ("status", "underway", "finished", "prerace", "preparation"),
    [
        pytest.param(RaceStatus.READY, False, False, True, False, id="ready"),
        pytest.param(RaceStatus.SCHEDULED, False, False, True, True, id="scheduled"),
        pytest.param(RaceStatus.STAGING, False, False, True, True, id="staging"),
        pytest.param(RaceStatus.RACING, True, False, False, False, id="racing"),
        pytest.param(RaceStatus.OVERTIME, True, True, False, False, id="overtime"),
        pytest.param(RaceStatus.PAUSED, False, False, False, False, id="paused"),
        pytest.param(RaceStatus.STOPPED, False, True, False, False, id="stopped"),
    ],
)
def test_race_status_group_properties(
    status: RaceStatus,
    underway: bool,
    finished: bool,
    prerace: bool,
    preparation: bool,
) -> None:
    """Verify RaceStatus boolean grouping properties for every state."""
    assert status.is_underway is underway
    assert status.is_finished is finished
    assert status.is_prerace is prerace
    assert status.is_preparation is preparation


async def test_default_status(race_manager: RaceStateManager):
    """
    Test stopping a race when a race isn't running
    """
    assert race_manager.status is RaceStatus.READY
    race_manager.stop_race()
    assert race_manager.status is RaceStatus.READY


async def test_unlimited_overtime_enters_overtime_until_stopped(
    race_manager: RaceStateManager,
) -> None:
    """Verify overtime_sec < 0 enters unlimited OVERTIME until stop_race is called."""
    safe_format = SafeRaceFormat(
        stage_time_sec=0,
        random_stage_delay=0,
        unlimited_time=False,
        race_time_sec=0,
        overtime_sec=-1,
        fields=RulesetCustomFields(),
    )
    race_manager.schedule_race(safe_format, assigned_start=time.monotonic() + 0.02)
    await asyncio.sleep(0.06)

    assert race_manager.status is RaceStatus.OVERTIME
    race_manager.stop_race()
    assert race_manager.status is RaceStatus.STOPPED


async def test_past_schedule(
    race_manager: RaceStateManager, limited_schedule: RaceFormat
):
    """
    Test scheduling a race that was set to start in the past
    """
    assert race_manager.status is RaceStatus.READY

    now = time.monotonic() - 0.1

    safe_format = schedule_to_safe(limited_schedule)

    with pytest.raises(ValueError, match="past"):
        race_manager.schedule_race(safe_format, assigned_start=now)

    assert race_manager.status is RaceStatus.READY


async def test_limited_sequence(
    race_manager: RaceStateManager, limited_schedule: RaceFormat
):
    """
    Test a full race sequenece with limited time schedule
    """
    assert race_manager.status is RaceStatus.READY

    offset = future_schedule(limited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    await asyncio.sleep(offset)

    assert race_manager.status is RaceStatus.STAGING

    await asyncio.sleep(limited_schedule.stage_time_sec)

    assert race_manager.status is RaceStatus.RACING

    await asyncio.sleep(limited_schedule.race_time_sec)

    assert race_manager.status is RaceStatus.OVERTIME

    await asyncio.sleep(limited_schedule.overtime_sec)

    assert race_manager.status is RaceStatus.STOPPED
    assert race_manager._program_handle is None

    race_manager.reset()
    assert race_manager.status is RaceStatus.READY


async def test_scheduled_stopped(
    race_manager: RaceStateManager, limited_schedule: RaceFormat
):
    """
    Test scheduling a race and stopping it before it started
    """
    future_schedule(limited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    race_manager.stop_race()

    assert race_manager.status is RaceStatus.READY
    assert race_manager._program_handle is None

    await background.shutdown(1)


async def test_staging_stopped(
    race_manager: RaceStateManager, limited_schedule: RaceFormat
):
    """
    Test stopping a staging race
    """
    offset = future_schedule(limited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    await asyncio.sleep(offset + 0.1)

    assert race_manager.status is RaceStatus.STAGING

    race_manager.stop_race()

    assert race_manager.status is RaceStatus.READY
    assert race_manager._program_handle is None


async def test_racing_stopped(
    race_manager: RaceStateManager, limited_schedule: RaceFormat
):
    """
    Test stopping running race
    """
    offset = future_schedule(limited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    await asyncio.sleep(offset + 0.1)

    await asyncio.sleep(limited_schedule.stage_time_sec)

    assert race_manager.status is RaceStatus.RACING

    race_manager.stop_race()

    assert race_manager.status is RaceStatus.STOPPED
    assert race_manager._program_handle is None


async def test_overtime_stopped(
    race_manager: RaceStateManager, limited_schedule: RaceFormat
):
    """
    Test stopping running race in overtime
    """
    offset = future_schedule(limited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    await asyncio.sleep(offset + 0.1)

    await asyncio.sleep(limited_schedule.stage_time_sec)

    await asyncio.sleep(limited_schedule.race_time_sec)

    assert race_manager.status is RaceStatus.OVERTIME

    race_manager.stop_race()

    assert race_manager.status is RaceStatus.STOPPED
    assert race_manager._program_handle is None


async def test_no_overtime(
    race_manager: RaceStateManager, limited_no_ot_schedule: RaceFormat
):
    """
    Test running a race schedule that doesn't have overtime
    """
    offset = future_schedule(limited_no_ot_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    await asyncio.sleep(offset + 0.1)

    await asyncio.sleep(limited_no_ot_schedule.stage_time_sec)

    assert race_manager.status is RaceStatus.RACING

    await asyncio.sleep(limited_no_ot_schedule.race_time_sec)

    assert race_manager.status is RaceStatus.STOPPED
    assert race_manager._program_handle is None


async def test_unlimited_sequence(
    race_manager: RaceStateManager, unlimited_schedule: RaceFormat
):
    """
    Test running a race schedule that doesn't stop the race automatically
    after the race completes
    """
    offset = future_schedule(unlimited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    await asyncio.sleep(offset + 0.1)

    assert race_manager.status is RaceStatus.STAGING

    await asyncio.sleep(unlimited_schedule.stage_time_sec)

    assert race_manager.status is RaceStatus.RACING

    await asyncio.sleep(unlimited_schedule.race_time_sec)

    assert race_manager.status is RaceStatus.RACING
    assert race_manager._program_handle is None


async def test_racing_paused(
    race_manager: RaceStateManager, limited_schedule: RaceFormat
):
    """
    Tests pausing the race while the race is running
    """
    offset = future_schedule(limited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    await asyncio.sleep(offset + 0.1)

    await asyncio.sleep(limited_schedule.stage_time_sec)

    assert race_manager.status is RaceStatus.RACING

    race_manager.pause_race()

    assert race_manager.status is RaceStatus.PAUSED
    assert race_manager._program_handle is None

    time_ = race_manager.get_race_time()
    assert time_ > 0.0
    await asyncio.sleep(0.1)
    new_time = race_manager.get_race_time()
    assert time_ == new_time

    race_manager.resume_race()
    await asyncio.sleep(0.1)
    newest_time = race_manager.get_race_time()
    assert race_manager.status is RaceStatus.RACING
    assert newest_time > time_


async def test_overtime_paused(
    race_manager: RaceStateManager, limited_schedule: RaceFormat
):
    """
    Tests pausing the race when it has entered overtime
    """
    offset = future_schedule(limited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    await asyncio.sleep(offset + 0.1)

    await asyncio.sleep(limited_schedule.stage_time_sec)

    await asyncio.sleep(limited_schedule.race_time_sec)

    assert race_manager.status is RaceStatus.OVERTIME

    race_manager.pause_race()

    assert race_manager.status is RaceStatus.PAUSED
    assert race_manager._program_handle is None

    time_ = race_manager.get_race_time()
    assert time_ > 0.0
    await asyncio.sleep(0.1)
    new_time = race_manager.get_race_time()
    assert time_ == new_time

    race_manager.resume_race()
    await asyncio.sleep(0.1)
    newest_time = race_manager.get_race_time()
    assert race_manager.status is RaceStatus.OVERTIME
    assert newest_time > time_


async def test_unlimited_sequence_resume(
    race_manager: RaceStateManager, unlimited_schedule: RaceFormat
):
    """
    Tests resuming a race after it has been paused while racing
    """
    offset = future_schedule(unlimited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    await asyncio.sleep(offset + 0.1)

    assert race_manager.status is RaceStatus.STAGING

    await asyncio.sleep(unlimited_schedule.stage_time_sec)

    assert race_manager.status is RaceStatus.RACING

    race_manager.pause_race()

    assert race_manager.status is RaceStatus.PAUSED
    assert race_manager._program_handle is None

    time_ = race_manager.get_race_time()
    assert time_ > 0
    await asyncio.sleep(0.1)
    new_time = race_manager.get_race_time()
    assert time_ == new_time

    race_manager.resume_race()
    await asyncio.sleep(0.1)
    newest_time = race_manager.get_race_time()
    assert race_manager.status is RaceStatus.RACING
    assert newest_time > time_


async def test_racing_paused_stopped(
    race_manager: RaceStateManager, limited_schedule: RaceFormat
):
    """
    Tests stopping a race after it has been paused
    """
    offset = future_schedule(limited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    await asyncio.sleep(offset + 0.1)

    await asyncio.sleep(limited_schedule.stage_time_sec)

    assert race_manager.status is RaceStatus.RACING

    race_manager.pause_race()

    assert race_manager.status is RaceStatus.PAUSED
    assert race_manager._program_handle is None

    time_ = race_manager.get_race_time()
    assert time_ > 0
    await asyncio.sleep(0.1)
    new_time = race_manager.get_race_time()
    assert time_ == new_time

    race_manager.stop_race()
    assert race_manager.status is RaceStatus.STOPPED
    assert race_manager._program_handle is None


async def test_overtime_paused_stopped(
    race_manager: RaceStateManager, limited_schedule: RaceFormat
):
    """
    Stopping a race after it was paused in overtime
    """

    offset = future_schedule(limited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    await asyncio.sleep(offset + 0.1)

    await asyncio.sleep(limited_schedule.stage_time_sec)

    await asyncio.sleep(limited_schedule.race_time_sec)

    assert race_manager.status is RaceStatus.OVERTIME

    race_manager.pause_race()

    assert race_manager.status is RaceStatus.PAUSED
    assert race_manager._program_handle is None

    time_ = race_manager.get_race_time()
    assert time_ > 0.0
    await asyncio.sleep(0.1)
    new_time = race_manager.get_race_time()
    assert time_ == new_time

    race_manager.stop_race()
    assert race_manager.status is RaceStatus.STOPPED
    assert race_manager._program_handle is None


async def test_limited_sequence_pause_resume_fail(
    race_manager: RaceStateManager, limited_schedule: RaceFormat
):
    """
    Tests pausing a race after the race has been stopped
    """
    offset = future_schedule(limited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED

    race_manager.pause_race()
    assert race_manager.status is RaceStatus.SCHEDULED

    with pytest.raises(RuntimeError):
        race_manager.resume_race()

    assert race_manager.status is RaceStatus.SCHEDULED

    await asyncio.sleep(offset)

    assert race_manager.status is RaceStatus.STAGING

    race_manager.pause_race()
    assert race_manager.status is RaceStatus.STAGING
    with pytest.raises(RuntimeError):
        race_manager.resume_race()
    assert race_manager.status is RaceStatus.STAGING

    await asyncio.sleep(limited_schedule.stage_time_sec)

    assert race_manager.status is RaceStatus.RACING
    with pytest.raises(RuntimeError):
        race_manager.resume_race()
    assert race_manager.status is RaceStatus.RACING

    await asyncio.sleep(limited_schedule.race_time_sec)

    assert race_manager.status is RaceStatus.OVERTIME
    with pytest.raises(RuntimeError):
        race_manager.resume_race()
    assert race_manager.status is RaceStatus.OVERTIME

    await asyncio.sleep(limited_schedule.overtime_sec)

    assert race_manager.status is RaceStatus.STOPPED
    assert race_manager._program_handle is None

    race_manager.pause_race()
    assert race_manager.status is RaceStatus.STOPPED
    with pytest.raises(RuntimeError):
        race_manager.resume_race()
    assert race_manager.status is RaceStatus.STOPPED


async def test_get_race_start(
    race_manager: RaceStateManager, unlimited_schedule: RaceFormat
):
    """
    Tests the race time increments at race start
    """
    offset = future_schedule(unlimited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED
    with pytest.raises(RuntimeError):
        race_manager.get_race_start_time()

    await asyncio.sleep(offset + 0.1)

    assert race_manager.status is RaceStatus.STAGING
    with pytest.raises(RuntimeError):
        race_manager.get_race_start_time()

    await asyncio.sleep(unlimited_schedule.stage_time_sec)

    assert race_manager.status is RaceStatus.RACING
    assert race_manager.get_race_time() > 0.0


async def test_get_race_time(
    race_manager: RaceStateManager, unlimited_schedule: RaceFormat
):
    """
    Tests the race time increments with state
    """

    offset = future_schedule(unlimited_schedule, race_manager)

    assert race_manager.status is RaceStatus.SCHEDULED
    assert race_manager.get_race_time() == 0.0

    await asyncio.sleep(offset + 0.1)

    assert race_manager.status is RaceStatus.STAGING
    assert race_manager.get_race_time() == 0.0

    await asyncio.sleep(unlimited_schedule.stage_time_sec)

    assert race_manager.status is RaceStatus.RACING
    assert race_manager.get_race_time() > 0.0

    race_manager.pause_race()
    pause_time = race_manager.get_race_time()
    assert race_manager.status is RaceStatus.PAUSED
    assert race_manager.get_race_time() > 0.0
    await asyncio.sleep(1)
    assert race_manager.get_race_time() == pause_time

    race_manager.stop_race()
    assert race_manager.status is RaceStatus.STOPPED
    await asyncio.sleep(1)
    assert race_manager.get_race_time() > 0.0
    assert race_manager.get_race_time() == pause_time
