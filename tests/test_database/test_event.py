"""Tests for the event database models."""

import pytest
from pulsarity._core._protobuf import database_pb2
from pulsarity._core.database import (
    Heat,
    Lap,
    Pilot,
    PilotTimerOverride,
    RaceClass,
    RaceEvent,
    RaceFormat,
    Round,
    SignalHistory,
    Slot,
    SlotTimerOverride,
)
from tortoise.exceptions import IntegrityError

pytestmark = pytest.mark.usefixtures("database_init")


async def test_race_event_create_and_delete(basic_event: RaceEvent) -> None:
    """Creating and deleting a race event updates persisted rows."""
    assert await RaceEvent.all().count() == 1
    assert basic_event.id == 1
    assert await basic_event.raceclasses.all().count() == 0
    assert await basic_event.attributes.all().count() == 0

    await RaceEvent.delete(basic_event)

    assert await RaceEvent.get_by_id(1) is None
    assert await RaceEvent.all().count() == 0


async def test_raceclass_create_tracks_max_num_and_delete(
    basic_event: RaceEvent, limited_schedule: RaceFormat
) -> None:
    """Creating and deleting raceclasses updates max_raceclass_num."""
    assert await basic_event.max_raceclass_num is None

    async with RaceClass.lock:
        next_num = await basic_event.get_next_raceclass_num()
        raceclass1 = await RaceClass.create(
            name_="Test RaceClass",
            event=basic_event,
            raceclass_num=next_num,
            raceformat=limited_schedule,
        )

    assert await basic_event.max_raceclass_num == 1

    async with RaceClass.lock:
        next_num = await basic_event.get_next_raceclass_num()
        raceclass2 = await RaceClass.create(
            name_="Test RaceClass",
            event=basic_event,
            raceclass_num=next_num,
            raceformat=limited_schedule,
        )

    assert await basic_event.max_raceclass_num == 2

    await raceclass1.delete()
    assert await basic_event.max_raceclass_num == 2

    await raceclass2.delete()
    assert await basic_event.max_raceclass_num is None


async def test_raceclass_rejects_duplicate_num_in_event(
    basic_event: RaceEvent,
    basic_raceclass: RaceClass,
    limited_schedule: RaceFormat,
) -> None:
    """Creating a raceclass with a duplicate raceclass_num in an event fails."""
    with pytest.raises(
        IntegrityError,
        match=(
            r"UNIQUE constraint failed: raceclass\.event_id, "
            r"raceclass\.raceclass_num"
        ),
    ):
        await RaceClass.create(
            name_="Duplicate RaceClass",
            event=basic_event,
            raceclass_num=basic_raceclass.raceclass_num,
            raceformat=limited_schedule,
        )


async def test_round_create_tracks_max_num_and_delete(
    basic_raceclass: RaceClass,
) -> None:
    """Creating and deleting rounds updates max_round_num."""
    assert await basic_raceclass.max_round_num is None

    async with Round.lock:
        next_num = await basic_raceclass.get_next_round_num()
        round1 = await Round.create(raceclass=basic_raceclass, round_num=next_num)

    assert await basic_raceclass.max_round_num == 1

    async with Round.lock:
        next_num = await basic_raceclass.get_next_round_num()
        round2 = await Round.create(raceclass=basic_raceclass, round_num=next_num)

    assert await basic_raceclass.max_round_num == 2

    await round1.delete()
    assert await basic_raceclass.max_round_num == 2

    await round2.delete()
    assert await basic_raceclass.max_round_num is None


async def test_round_rejects_duplicate_num_in_raceclass(
    basic_raceclass: RaceClass, basic_round: Round
) -> None:
    """Creating a round with a duplicate round_num in a raceclass fails."""
    with pytest.raises(
        IntegrityError,
        match=r"UNIQUE constraint failed: round\.raceclass_id, round\.round_num",
    ):
        await Round.create(raceclass=basic_raceclass, round_num=basic_round.round_num)


async def test_heat_create_tracks_max_num_and_delete(basic_round: Round) -> None:
    """Creating and deleting heats updates max_heat_num."""
    assert await basic_round.max_heat_num is None

    async with Heat.lock:
        next_num = await basic_round.get_next_heat_num()
        heat1 = await Heat.create(round=basic_round, heat_num=next_num)

    assert await basic_round.max_heat_num == 1

    async with Heat.lock:
        next_num = await basic_round.get_next_heat_num()
        heat2 = await Heat.create(round=basic_round, heat_num=next_num)

    assert await basic_round.max_heat_num == 2

    await heat1.delete()
    assert await basic_round.max_heat_num == 2

    await heat2.delete()
    assert await basic_round.max_heat_num is None


async def test_heat_rejects_duplicate_num_in_round(
    basic_round: Round, basic_heat: Heat
) -> None:
    """Creating a heat with a duplicate heat_num in a round fails."""
    with pytest.raises(
        IntegrityError,
        match=r"UNIQUE constraint failed: heat\.round_id, heat\.heat_num",
    ):
        await Heat.create(round=basic_round, heat_num=basic_heat.heat_num)


async def test_slot_create_and_delete(basic_heat: Heat) -> None:
    """Creating and deleting slots updates the heat's slot count."""
    pilot1 = await Pilot.create(callsign="foo")
    pilot2 = await Pilot.create(callsign="bar")

    slot1 = await Slot.create(heat=basic_heat, index=0, pilot=pilot1)
    assert await basic_heat.slots.all().count() == 1

    slot2 = await Slot.create(heat=basic_heat, index=1, pilot=pilot2)
    assert await basic_heat.slots.all().count() == 2

    await slot1.delete()
    assert await basic_heat.slots.all().count() == 1

    await slot2.delete()
    assert await basic_heat.slots.all().count() == 0


async def test_slot_rejects_duplicate_index_in_heat(
    basic_heat: Heat, basic_slot: Slot
) -> None:
    """Creating a slot with an already-used index in the same heat fails."""
    other_pilot = await Pilot.create(callsign="bar")

    with pytest.raises(
        IntegrityError,
        match=r"UNIQUE constraint failed: slot\.heat_id, slot\.index",
    ):
        await Slot.create(heat=basic_heat, index=basic_slot.index, pilot=other_pilot)


async def test_slot_rejects_duplicate_pilot_in_heat(
    basic_heat: Heat, basic_slot: Slot
) -> None:
    """Assigning the same pilot to two slots in the same heat fails."""
    pilot = await basic_slot.pilot

    with pytest.raises(
        IntegrityError,
        match=r"UNIQUE constraint failed: slot\.heat_id, slot\.pilot_id",
    ):
        await Slot.create(heat=basic_heat, index=basic_slot.index + 1, pilot=pilot)


async def test_lap_create_and_delete(basic_slot: Slot) -> None:
    """Creating and deleting laps updates the slot's lap count."""
    millis = 1000

    lap1 = await Lap.create(
        slot=basic_slot, millis=millis, timer_index=0, timer_identifier="foo"
    )
    assert await basic_slot.laps.all().count() == 1

    lap2 = await Lap.create(
        slot=basic_slot, millis=millis, timer_index=1, timer_identifier="foo"
    )
    assert await basic_slot.laps.all().count() == 2

    await lap1.delete()
    assert await basic_slot.laps.all().count() == 1

    await lap2.delete()
    assert await basic_slot.laps.all().count() == 0


async def test_lap_rejects_duplicate_slot_timestamp_and_timer(
    basic_slot: Slot,
) -> None:
    """Creating a duplicate lap for the same slot, timestamp, and timer fails."""
    millis = 1000
    await Lap.create(
        slot=basic_slot, millis=millis, timer_index=0, timer_identifier="foo"
    )

    with pytest.raises(
        IntegrityError,
        match=r"UNIQUE constraint failed: lap\.slot_id, lap\.millis, lap\.timer_index",
    ):
        await Lap.create(
            slot=basic_slot, millis=millis, timer_index=0, timer_identifier="foo"
        )


async def test_event_delete_cascades_to_descendants(basic_slot: Slot) -> None:
    """Deleting a race event cascades to raceclasses, rounds, heats, slots, and laps."""
    lap = await Lap.create(
        slot=basic_slot, millis=1000, timer_index=0, timer_identifier="foo"
    )
    heat = await basic_slot.heat
    round_ = await heat.round
    raceclass = await round_.raceclass
    event = await raceclass.event

    await event.delete()

    assert await RaceEvent.get_by_id(event.id) is None
    assert await RaceClass.get_by_id(raceclass.id) is None
    assert await Round.get_by_id(round_.id) is None
    assert await Heat.get_by_id(heat.id) is None
    assert await Slot.get_by_id(basic_slot.id) is None
    assert await Lap.get_by_id(lap.id) is None


async def test_signal_history_persists_protobuf_payload(basic_slot: Slot) -> None:
    """Creating a SignalHistory row persists and decodes its protobuf series."""
    millis = [0, 100, 200, 300, 400]
    values = [0.0, 0.1, 0.2, 0.3, 0.4]

    created = await SignalHistory.create(
        slot=basic_slot,
        history=database_pb2.SignalHistory(millis=millis, value=values),
        timer_uid="foo",
        timer_index=1,
    )
    persisted = await SignalHistory.get_by_id(created.id)

    assert persisted is not None
    assert persisted.id == created.id
    assert persisted.timer_uid == "foo"
    assert persisted.timer_index == 1
    assert list(persisted.history.millis) == millis
    assert list(persisted.history.value) == pytest.approx(values)


async def test_pilot_timer_override_uniqueness_and_cascade(basic_slot: Slot) -> None:
    """PilotTimerOverride enforces sentinel uniqueness and cascades on Pilot delete."""
    pilot = await basic_slot.pilot
    row = await PilotTimerOverride.create(
        pilot=pilot,
        timer_uid="mock_sinusoidal",
        name="amplitude",
        **PilotTimerOverride.encode_value_columns(120.0),
    )
    assert row.timer_uuid == ""
    assert row.node_index == -1
    assert row.get_value() == 120.0

    with pytest.raises(IntegrityError):
        await PilotTimerOverride.create(
            pilot=pilot,
            timer_uid="mock_sinusoidal",
            name="amplitude",
            **PilotTimerOverride.encode_value_columns(200.0),
        )

    per_node = await PilotTimerOverride.create(
        pilot=pilot,
        timer_uid="mock_sinusoidal",
        timer_uuid="a" * 32,
        node_index=2,
        name="amplitude",
        **PilotTimerOverride.encode_value_columns(180.0),
    )
    assert per_node.get_value() == 180.0

    await pilot.delete()
    assert await PilotTimerOverride.all().count() == 0


async def test_slot_timer_override_uniqueness_and_cascade(basic_slot: Slot) -> None:
    """SlotTimerOverride enforces sentinel uniqueness and cascades on Slot delete."""
    row = await SlotTimerOverride.create(
        slot=basic_slot,
        timer_uid="mock_sinusoidal",
        name="phase_deg",
        **SlotTimerOverride.encode_value_columns(45.0),
    )
    assert row.timer_uuid == ""
    assert row.get_value() == 45.0

    with pytest.raises(IntegrityError):
        await SlotTimerOverride.create(
            slot=basic_slot,
            timer_uid="mock_sinusoidal",
            name="phase_deg",
            **SlotTimerOverride.encode_value_columns(90.0),
        )

    per_timer = await SlotTimerOverride.create(
        slot=basic_slot,
        timer_uid="mock_sinusoidal",
        timer_uuid="b" * 32,
        name="phase_deg",
        **SlotTimerOverride.encode_value_columns(135.0),
    )
    assert per_timer.get_value() == 135.0

    await basic_slot.delete()
    assert await SlotTimerOverride.all().count() == 0
