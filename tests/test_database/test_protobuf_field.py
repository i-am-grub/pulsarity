"""Tests for ProtobufField and TypedValueModel-backed attribute tables."""

import datetime as dt
from enum import Enum, Flag, IntEnum, IntFlag, StrEnum

import pytest
from pulsarity._core._protobuf import database_pb2
from pulsarity._core.database import (
    HeatAttribute,
    LapAttribute,
    Pilot,
    PilotAttribute,
    RaceClassAttribute,
    RaceEventAttribute,
    RaceFormat,
    RoundAttribute,
    RulesetField,
    Slot,
    SlotAttribute,
    SystemAttribute,
)
from pulsarity._core.database._base import AttributeScalar, ProtobufField


class _SampleIntEnum(IntEnum):
    ALPHA = 1
    BETA = 2


class _SampleIntFlag(IntFlag):
    READ = 1
    WRITE = 2


class _SampleStrEnum(StrEnum):
    FAST = "fast"


class _PlainEnum(Enum):
    CUSTOM = ("a", 1)


class _PlainFlag(Flag):
    ON = 1


def test_protobuf_field_conversions_and_validation() -> None:
    """ProtobufField handles messages, binary buffers, nulls, and type mismatches."""
    field = ProtobufField(database_pb2.SignalHistory, null=True)
    msg = database_pb2.SignalHistory(millis=[10, 20], value=[1.5, 2.5])
    raw = msg.SerializeToString()

    assert field.to_db_value(None, Pilot) is None
    assert field.to_db_value(msg, Pilot) == raw
    assert field.to_db_value(raw, Pilot) == raw
    assert field.to_db_value(bytearray(raw), Pilot) == raw
    assert field.to_db_value(memoryview(raw), Pilot) == raw

    assert field.to_python_value(None) is None
    assert field.to_python_value(msg) is msg
    assert field.to_python_value(raw) == msg
    assert field.to_python_value(bytearray(raw)) == msg
    assert field.to_python_value(memoryview(raw)) == msg

    wrong_msg = database_pb2.Attribute(name="wrong")

    with pytest.raises(TypeError, match="Expected SignalHistory or bytes"):
        field.to_db_value(wrong_msg, Pilot)  # ty: ignore[invalid-argument-type]

    with pytest.raises(TypeError, match="Expected SignalHistory or bytes"):
        field.to_python_value(wrong_msg)  # ty: ignore[invalid-argument-type]

    with pytest.raises(TypeError, match="Expected SignalHistory or bytes"):
        field.to_python_value(123)  # ty: ignore[invalid-argument-type]


def test_typed_value_model_rejects_unsupported_and_non_finite() -> None:
    """encode_value_columns rejects unsupported Python types and non-finite floats."""
    for unsupported in (_PlainEnum.CUSTOM, b"raw", [1, 2], {"a": 1}, object()):
        with pytest.raises(TypeError, match="Unsupported attribute value type"):
            PilotAttribute.encode_value_columns(unsupported)

    for bad_float in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="finite"):
            PilotAttribute.encode_value_columns(bad_float)


@pytest.mark.usefixtures("database_init")
async def test_pilot_attribute_persists_all_scalar_and_temporal_types() -> None:
    """PilotAttribute persists and restores all supported TypedValueModel types."""
    pilot = await Pilot.create(callsign="Ace")
    samples: dict[str, tuple[object, AttributeScalar, type[object]]] = {
        "unset": (None, None, type(None)),
        "flag": (True, True, bool),
        "count": (-7, -7, int),
        "big": (2**62, 2**62, int),
        "int_enum": (_SampleIntEnum.ALPHA, 1, int),
        "int_flag": (_SampleIntFlag.READ | _SampleIntFlag.WRITE, 3, int),
        "ratio": (0.75, 0.75, float),
        "note": ('{"raw": "string"}', '{"raw": "string"}', str),
        "str_enum": (_SampleStrEnum.FAST, "fast", str),
        "when": (
            dt.datetime(2026, 12, 29, 12, 0, 0, tzinfo=dt.UTC),
            dt.datetime(2026, 12, 29, 12, 0, 0, tzinfo=dt.UTC),
            dt.datetime,
        ),
        "day": (dt.date(2026, 12, 29), dt.date(2026, 12, 29), dt.date),
        "clock": (dt.time(9, 15, 30, 123456), dt.time(9, 15, 30, 123456), dt.time),
    }

    for name, (input_val, _, _) in samples.items():
        await PilotAttribute.create(
            pilot=pilot,
            namespace="test",
            name=name,
            **PilotAttribute.encode_value_columns(input_val),
        )

    rows = {
        row.name: row.get_value()
        for row in await PilotAttribute.filter(pilot=pilot, namespace="test")
    }

    for name, (_, expected, expected_type) in samples.items():
        assert rows[name] == expected
        assert type(rows[name]) is expected_type


async def test_all_attribute_tables_and_ruleset_field_round_trip(
    basic_slot: Slot,
    limited_schedule: RaceFormat,
) -> None:
    """Every event attribute table, SystemAttribute, and RulesetField round-trips."""
    heat = await basic_slot.heat
    round_ = await heat.round
    raceclass = await round_.raceclass
    event = await raceclass.event

    event_attr = await RaceEventAttribute.create(
        event=event,
        namespace="ext",
        name="venue",
        **RaceEventAttribute.encode_value_columns("Main Arena"),
    )
    class_attr = await RaceClassAttribute.create(
        raceclass=raceclass,
        namespace="ext",
        name="seeded",
        **RaceClassAttribute.encode_value_columns(True),
    )
    round_attr = await RoundAttribute.create(
        round=round_,
        namespace="ext",
        name="weight",
        **RoundAttribute.encode_value_columns(1.5),
    )
    heat_attr = await HeatAttribute.create(
        heat=heat,
        namespace="ext",
        name="started_on",
        **HeatAttribute.encode_value_columns(dt.date(2026, 12, 29)),
    )
    slot_attr = await SlotAttribute.create(
        slot=basic_slot,
        namespace="ext",
        name="seed",
        **SlotAttribute.encode_value_columns(4),
    )
    lap = await basic_slot.laps.all().first()
    assert lap is None
    ruleset_field = await RulesetField.create(
        raceformat=limited_schedule,
        name="cutoff",
        **RulesetField.encode_value_columns(dt.time(16, 45, 0)),
    )
    sys_attr = await SystemAttribute.create(
        namespace="ext",
        name="api_url",
        **SystemAttribute.encode_value_columns("https://example.invalid"),
    )

    assert (await RaceEventAttribute.get(id=event_attr.id)).get_value() == "Main Arena"
    assert (await RaceClassAttribute.get(id=class_attr.id)).get_value() is True
    assert (await RoundAttribute.get(id=round_attr.id)).get_value() == 1.5
    assert (await HeatAttribute.get(id=heat_attr.id)).get_value() == dt.date(
        2026, 12, 29
    )
    assert (await SlotAttribute.get(id=slot_attr.id)).get_value() == 4
    assert (await RulesetField.get(id=ruleset_field.id)).get_value() == dt.time(
        16, 45, 0
    )
    assert (
        await SystemAttribute.get(id=sys_attr.id)
    ).get_value() == "https://example.invalid"
    assert LapAttribute._meta.db_table == "lap_attr"
