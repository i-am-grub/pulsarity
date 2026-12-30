"""Tests for ProtobufField, ProtobufValueField, and AttributeValue codecs."""

import datetime as dt
from enum import Enum, Flag, IntEnum, IntFlag, StrEnum

import pytest
from pulsarity._core._protobuf import database_pb2
from pulsarity._core.database import (
    HeatAttribute,
    Pilot,
    PilotAttribute,
    RaceClassAttribute,
    RaceEventAttribute,
    RaceFormat,
    RoundAttribute,
    RulesetField,
    Slot,
    SlotAttribute,
)
from pulsarity._core.database._base import (
    ProtobufField,
    ProtobufValue,
    ProtobufValueField,
    decode_attribute_value,
    encode_attribute_value,
)
from pulsarity._core.database.lap import LapAttribute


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


@pytest.mark.parametrize(
    ("value", "expected", "expected_type"),
    [
        pytest.param(None, None, type(None), id="none"),
        pytest.param(True, True, bool, id="bool-true"),
        pytest.param(False, False, bool, id="bool-false"),
        pytest.param(0, 0, int, id="int-zero"),
        pytest.param(42, 42, int, id="int-positive"),
        pytest.param(-123456, -123456, int, id="int-negative"),
        pytest.param(2**62, 2**62, int, id="int-large-positive"),
        pytest.param(-(2**62), -(2**62), int, id="int-large-negative"),
        pytest.param(_SampleIntEnum.BETA, 2, int, id="int-enum"),
        pytest.param(_SampleIntFlag.READ | _SampleIntFlag.WRITE, 3, int, id="int-flag"),
        pytest.param(0.0, 0.0, float, id="float-zero"),
        pytest.param(-3.14159, -3.14159, float, id="float-negative"),
        pytest.param("", "", str, id="str-empty"),
        pytest.param("plain text", "plain text", str, id="str-plain"),
        pytest.param('{"json": true}', '{"json": true}', str, id="str-json-like"),
        pytest.param('"quoted"', '"quoted"', str, id="str-quoted"),
        pytest.param(_SampleStrEnum.FAST, "fast", str, id="str-enum"),
        pytest.param(b"", b"", bytes, id="bytes-empty"),
        pytest.param(b"\x08\x01\x00\xff", b"\x08\x01\x00\xff", bytes, id="bytes-raw"),
        pytest.param(
            dt.datetime(2026, 12, 29, 18, 30, 15, 123456, tzinfo=dt.UTC),
            dt.datetime(2026, 12, 29, 18, 30, 15, 123456, tzinfo=dt.UTC),
            dt.datetime,
            id="datetime-utc",
        ),
        pytest.param(
            dt.datetime(2026, 12, 29, 18, 30, 15, 654321),  # noqa: DTZ001
            dt.datetime(2026, 12, 29, 18, 30, 15, 654321, tzinfo=dt.UTC),
            dt.datetime,
            id="datetime-naive-normalized-utc",
        ),
        pytest.param(
            dt.date(2026, 12, 29),
            dt.date(2026, 12, 29),
            dt.date,
            id="date",
        ),
        pytest.param(
            dt.time(14, 30, 15, 123456),
            dt.time(14, 30, 15, 123456),
            dt.time,
            id="time",
        ),
    ],
)
def test_attribute_value_round_trip(
    value: object, expected: ProtobufValue, expected_type: type[object]
) -> None:
    """encode_attribute_value and decode_attribute_value preserve exact Python types."""
    encoded = encode_attribute_value(value)
    wire = encoded.SerializeToString()
    decoded = decode_attribute_value(database_pb2.AttributeValue.FromString(wire))

    assert decoded == expected
    assert type(decoded) is expected_type


@pytest.mark.parametrize(
    "unsupported",
    [
        pytest.param(_PlainEnum.CUSTOM, id="plain-enum"),
        pytest.param(_PlainFlag.ON, id="plain-flag"),
        pytest.param([1, 2, 3], id="list"),
        pytest.param({"a": 1}, id="dict"),
        pytest.param(object(), id="object"),
    ],
)
def test_encode_attribute_value_rejects_unsupported_types(
    unsupported: object,
) -> None:
    """encode_attribute_value raises TypeError for unsupported Python types."""
    with pytest.raises(TypeError, match="Unsupported protobuf attribute value type"):
        encode_attribute_value(unsupported)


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


def test_protobuf_value_field_unit_conversions() -> None:
    """ProtobufValueField distinguishes user-input bytes from DB binary buffers."""
    field: ProtobufValueField[ProtobufValue] = ProtobufValueField(null=True)
    raw_user_bytes = b"\x08\x01"

    assert field.to_python_value_for_input(raw_user_bytes) == raw_user_bytes
    assert field.to_db_value(None, Pilot) is None
    assert field.to_python_value(None) is None
    assert field.to_python_value("already-decoded") == "already-decoded"

    encoded = field.to_db_value(raw_user_bytes, Pilot)
    assert isinstance(encoded, bytes)
    assert field.to_python_value(encoded) == raw_user_bytes
    assert field.to_python_value(bytearray(encoded)) == raw_user_bytes
    assert field.to_python_value(memoryview(encoded)) == raw_user_bytes

    with pytest.raises(TypeError, match="Unsupported protobuf attribute value type"):
        field.to_python_value_for_input([1, 2])  # ty: ignore[invalid-argument-type]


@pytest.mark.usefixtures("database_init")
async def test_pilot_attribute_persists_all_protobuf_value_types() -> None:
    """PilotAttribute persists and restores all supported ProtobufValue types."""
    pilot = await Pilot.create(callsign="Ace")
    samples: dict[str, tuple[ProtobufValue, ProtobufValue, type[object]]] = {
        "flag": (True, True, bool),
        "count": (-7, -7, int),
        "int_enum": (_SampleIntEnum.ALPHA, 1, int),
        "int_flag": (_SampleIntFlag.READ | _SampleIntFlag.WRITE, 3, int),
        "ratio": (0.75, 0.75, float),
        "note": ('{"raw": "string"}', '{"raw": "string"}', str),
        "str_enum": (_SampleStrEnum.FAST, "fast", str),
        "blob": (b"\x08\x01\x10\x02", b"\x08\x01\x10\x02", bytes),
        "when": (
            dt.datetime(2026, 12, 29, 12, 0, 0, tzinfo=dt.UTC),
            dt.datetime(2026, 12, 29, 12, 0, 0, tzinfo=dt.UTC),
            dt.datetime,
        ),
        "day": (dt.date(2026, 12, 29), dt.date(2026, 12, 29), dt.date),
        "clock": (dt.time(9, 15, 30), dt.time(9, 15, 30), dt.time),
    }

    for name, (input_val, _, _) in samples.items():
        await PilotAttribute.create(pilot=pilot, name=name, value=input_val)

    rows = {row.name: row.value for row in await PilotAttribute.filter(pilot=pilot)}

    for name, (_, expected, expected_type) in samples.items():
        assert rows[name] == expected
        assert type(rows[name]) is expected_type


async def test_all_event_attribute_and_ruleset_tables_use_protobuf_value_field(
    basic_slot: Slot,
    limited_schedule: RaceFormat,
) -> None:
    """Every migrated event attribute table and RulesetField round-trips cleanly."""
    heat = await basic_slot.heat
    round_ = await heat.round
    raceclass = await round_.raceclass
    event = await raceclass.event

    event_attr = await RaceEventAttribute.create(
        event=event, name="venue", value="Main Arena"
    )
    class_attr = await RaceClassAttribute.create(
        raceclass=raceclass, name="seeded", value=True
    )
    round_attr = await RoundAttribute.create(round=round_, name="weight", value=1.5)
    heat_attr = await HeatAttribute.create(
        heat=heat, name="started_on", value=dt.date(2026, 12, 29)
    )
    slot_attr = await SlotAttribute.create(
        slot=basic_slot, name="raw_id", value=b"\x08\x01"
    )
    ruleset_field = await RulesetField.create(
        raceformat=limited_schedule, name="cutoff", value=dt.time(16, 45, 0)
    )

    assert (await RaceEventAttribute.get(id=event_attr.id)).value == "Main Arena"
    assert (await RaceClassAttribute.get(id=class_attr.id)).value is True
    assert (await RoundAttribute.get(id=round_attr.id)).value == 1.5
    assert (await HeatAttribute.get(id=heat_attr.id)).value == dt.date(2026, 12, 29)
    assert (await SlotAttribute.get(id=slot_attr.id)).value == b"\x08\x01"
    assert (await RulesetField.get(id=ruleset_field.id)).value == dt.time(16, 45, 0)
    assert isinstance(LapAttribute._meta.fields_map["value"], ProtobufValueField)
