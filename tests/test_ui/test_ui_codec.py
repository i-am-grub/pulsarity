"""Unit tests for the pure `FieldSpec` <-> protobuf codec (`_codec.py`)."""

import datetime as dt
import math
from enum import Enum, auto
from typing import Any

import pytest
from google.protobuf.timestamp_pb2 import Timestamp
from pulsarity._core._protobuf import ui_pb2
from pulsarity._core._protobuf.ui_pb2 import FieldType
from pulsarity._core.fields import (
    BoolFieldSpec,
    ChoiceFieldSpec,
    DateFieldSpec,
    DatetimeFieldSpec,
    EnumFieldSpec,
    FieldChoice,
    FieldSpec,
    FloatFieldSpec,
    IntFieldSpec,
    StrFieldSpec,
    TextFormat,
    TimeFieldSpec,
)
from pulsarity._core.user_interface._codec import (
    SelectOption,
    WireFieldMetadata,
    check_option_id,
    decode_protobuf_value,
    encode_value_field,
    find_selected_option_id,
    resolve_select_options,
    spec_to_field_type,
    validate_choice_options,
    values_equal,
)


class _Band(Enum):
    """Sample enum for select codec tests."""

    RACEBAND = auto()
    LOWBAND = auto()


class _UnsupportedSpec:
    """Minimal unsupported spec stub for error-path tests."""

    display_name = "Bad"


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        pytest.param(True, 1, False, id="bool-vs-int-true"),
        pytest.param(False, 0, False, id="bool-vs-int-false"),
        pytest.param(True, True, True, id="bool-vs-bool"),
        pytest.param(1, 1, True, id="int-vs-int"),
        pytest.param("a", "b", False, id="str-mismatch"),
    ],
)
def test_values_equal_distinguishes_bool_and_int(
    left: object, right: object, expected: bool
) -> None:
    """values_equal treats bool and int as distinct while comparing equal values."""
    assert values_equal(left, right) is expected


@pytest.mark.parametrize(
    ("option_id", "should_pass"),
    [
        pytest.param(0, True, id="zero"),
        pytest.param(7, True, id="positive-int"),
        pytest.param(True, False, id="bool-true"),
        pytest.param(False, False, id="bool-false"),
        pytest.param("0", False, id="string"),
        pytest.param(1.5, False, id="float"),
        pytest.param(None, False, id="none"),
    ],
)
def test_check_option_id_validation(option_id: object, should_pass: bool) -> None:
    """check_option_id accepts non-bool ints and rejects all other types."""
    if should_pass:
        assert check_option_id(option_id) == option_id
    else:
        with pytest.raises(TypeError, match="Option ID must be an int"):
            check_option_id(option_id)


def test_find_selected_option_id_handles_unset_match_and_bool_int() -> None:
    """find_selected_option_id matches by values_equal and returns None otherwise."""
    options = {0: SelectOption("One", 1), 1: SelectOption("Two", 2)}
    assert find_selected_option_id(options, None) is None
    assert find_selected_option_id(options, 2) == 1
    assert find_selected_option_id(options, True) is None
    assert find_selected_option_id(options, 99) is None


def test_validate_choice_options_and_resolve_select_options() -> None:
    """Select option helpers validate bounds, duplicates, and spec bindings."""

    async def _provider() -> tuple[FieldChoice[str], ...]:
        return ()

    dynamic_spec = ChoiceFieldSpec(
        display_name="Dynamic", choices=_provider, value_type=str
    )
    assert validate_choice_options(
        dynamic_spec,
        (FieldChoice("A", "a"), FieldChoice("B", "b")),
    ) == (SelectOption("A", "a"), SelectOption("B", "b"))

    bad_choices: Any = ("bad",)
    with pytest.raises(TypeError, match="FieldChoice"):
        validate_choice_options(dynamic_spec, bad_choices)

    with pytest.raises(ValueError, match="Duplicate choice value"):
        validate_choice_options(
            dynamic_spec,
            (FieldChoice("A", "same"), FieldChoice("B", "same")),
        )

    assert resolve_select_options(dynamic_spec) == ()
    assert resolve_select_options(dynamic_spec, (FieldChoice("Override", "x"),)) == (
        SelectOption("Override", "x"),
    )

    choice_spec = ChoiceFieldSpec(
        display_name="Port",
        choices=(FieldChoice("USB 0", "/dev/ttyUSB0"),),
        value_type=str,
    )
    assert resolve_select_options(choice_spec) == (
        SelectOption("USB 0", "/dev/ttyUSB0"),
    )

    with pytest.raises(TypeError, match="not bound to a schema"):
        resolve_select_options(ChoiceFieldSpec(display_name="Unbound", choices=()))

    enum_spec = EnumFieldSpec(display_name="Band", enum_type=_Band)
    assert resolve_select_options(enum_spec) == (
        SelectOption("RACEBAND", _Band.RACEBAND),
        SelectOption("LOWBAND", _Band.LOWBAND),
    )

    with pytest.raises(TypeError, match="ChoiceFieldSpec"):
        resolve_select_options(enum_spec, (FieldChoice("A", "a"),))

    with pytest.raises(TypeError, match="not bound to a schema"):
        resolve_select_options(EnumFieldSpec(display_name="UnboundEnum"))


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        pytest.param(
            BoolFieldSpec(display_name="Flag"), FieldType.FIELD_TYPE_CHECKBOX, id="bool"
        ),
        pytest.param(
            IntFieldSpec(display_name="Count"), FieldType.FIELD_TYPE_NUMBER, id="int"
        ),
        pytest.param(
            IntFieldSpec(display_name="Range", min=0, max=10, use_slider=True),
            FieldType.FIELD_TYPE_RANGE,
            id="int-slider",
        ),
        pytest.param(
            FloatFieldSpec(display_name="Gain"), FieldType.FIELD_TYPE_NUMBER, id="float"
        ),
        pytest.param(
            FloatFieldSpec(display_name="Slider", min=0.0, max=10.0, use_slider=True),
            FieldType.FIELD_TYPE_RANGE,
            id="float-slider",
        ),
        pytest.param(
            StrFieldSpec(display_name="Plain", text_format=TextFormat.PLAIN),
            FieldType.FIELD_TYPE_TEXT,
            id="text-plain",
        ),
        pytest.param(
            StrFieldSpec(display_name="Pw", text_format=TextFormat.PASSWORD),
            FieldType.FIELD_TYPE_PASSWORD,
            id="text-password",
        ),
        pytest.param(
            StrFieldSpec(display_name="Email", text_format=TextFormat.EMAIL),
            FieldType.FIELD_TYPE_EMAIL,
            id="text-email",
        ),
        pytest.param(
            StrFieldSpec(display_name="URL", text_format=TextFormat.URL),
            FieldType.FIELD_TYPE_URL,
            id="text-url",
        ),
        pytest.param(
            StrFieldSpec(display_name="Tel", text_format=TextFormat.TEL),
            FieldType.FIELD_TYPE_TEL,
            id="text-tel",
        ),
        pytest.param(
            DateFieldSpec(display_name="Date"), FieldType.FIELD_TYPE_DATE, id="date"
        ),
        pytest.param(
            TimeFieldSpec(display_name="Time"), FieldType.FIELD_TYPE_TIME, id="time"
        ),
        pytest.param(
            DatetimeFieldSpec(display_name="Datetime"),
            FieldType.FIELD_TYPE_DATETIME,
            id="datetime",
        ),
        pytest.param(
            EnumFieldSpec(display_name="Enum", enum_type=_Band),
            FieldType.FIELD_TYPE_SELECT,
            id="enum",
        ),
        pytest.param(
            ChoiceFieldSpec(display_name="Choice", choices=(), value_type=str),
            FieldType.FIELD_TYPE_SELECT,
            id="choice",
        ),
    ],
)
def test_spec_to_field_type_maps_all_specs(
    spec: FieldSpec, expected: FieldType
) -> None:
    """spec_to_field_type maps every concrete FieldSpec to its wire FieldType."""
    assert spec_to_field_type(spec) == expected


def test_spec_to_field_type_and_decode_reject_unsupported_spec() -> None:
    """Unsupported FieldSpec subclasses raise TypeError in encode and decode."""
    bad_spec: Any = _UnsupportedSpec()
    with pytest.raises(TypeError, match="Unsupported FieldSpec type"):
        spec_to_field_type(bad_spec)
    with pytest.raises(TypeError, match="Unsupported FieldSpec type"):
        encode_value_field(bad_spec, None)
    with pytest.raises(TypeError, match="Unsupported FieldSpec type"):
        decode_protobuf_value(bad_spec, "text", ui_pb2.UIFormValue(text="x"))


def test_encode_value_field_covers_all_variants() -> None:
    """encode_value_field populates metadata, constraints, options, and values."""
    bool_msg = encode_value_field(
        BoolFieldSpec(display_name="Enabled", description="Toggle"),
        True,
        metadata=WireFieldMetadata(element_id=4, visible=False, disabled=True),
    )
    assert bool_msg.element_id == 4
    assert bool_msg.visible is False
    assert bool_msg.disabled is True
    assert bool_msg.description.literal == "Toggle"
    assert bool_msg.boolean is True

    num_msg = encode_value_field(
        IntFieldSpec(display_name="Ch", min=1, max=8, step=1),
        True,  # bool should not be encoded as number value
    )
    assert num_msg.number.HasField("value") is False
    assert num_msg.number.integer_only is True
    assert num_msg.number.min == 1.0
    assert num_msg.number.max == 8.0
    assert num_msg.number.step == 1.0

    float_msg = encode_value_field(FloatFieldSpec(display_name="Gain"), 2.5)
    assert float_msg.number.value == 2.5
    assert float_msg.number.integer_only is False

    text_unset = encode_value_field(
        StrFieldSpec(display_name="Name", max_length=12), None
    )
    assert text_unset.text.HasField("value") is False
    assert text_unset.text.max_length == 12

    text_set = encode_value_field(StrFieldSpec(display_name="Name"), "RX1")
    assert text_set.text.value == "RX1"

    date_msg = encode_value_field(
        DateFieldSpec(display_name="Day"), dt.date(2026, 7, 4)
    )
    assert date_msg.HasField("datetime")
    assert date_msg.datetime.ToDatetime(tzinfo=dt.UTC).date() == dt.date(2026, 7, 4)

    time_msg = encode_value_field(
        TimeFieldSpec(display_name="Time"), dt.time(1, 2, 3, 456000)
    )
    assert time_msg.datetime.seconds == 3723
    assert time_msg.datetime.nanos == 456_000_000

    dt_val = dt.datetime(2026, 7, 4, 9, 30, tzinfo=dt.UTC)
    dt_msg = encode_value_field(DatetimeFieldSpec(display_name="At"), dt_val)
    assert dt_msg.datetime.ToDatetime(tzinfo=dt.UTC) == dt_val

    unset_dt_msg = encode_value_field(DatetimeFieldSpec(display_name="At"), None)
    assert unset_dt_msg.HasField("datetime") is False
    wrong_dt_msg = encode_value_field(DateFieldSpec(display_name="Day"), "not-a-date")
    assert wrong_dt_msg.HasField("datetime") is False

    choice_spec = ChoiceFieldSpec(
        display_name="Port", choices=(), value_type=str, allow_custom=True
    )
    opts = {0: SelectOption("USB 0", "/dev/ttyUSB0")}
    custom_msg = encode_value_field(choice_spec, "/dev/ttyACM0", options=opts)
    assert custom_msg.select.allow_custom is True
    assert custom_msg.select.HasField("selected") is False
    assert custom_msg.select.custom_value == "/dev/ttyACM0"
    assert dict(custom_msg.select.option_values) == {0: "/dev/ttyUSB0"}

    selected_msg = encode_value_field(
        EnumFieldSpec(display_name="Band", enum_type=_Band),
        _Band.LOWBAND,
        options={
            0: SelectOption("RACEBAND", _Band.RACEBAND),
            1: SelectOption("LOWBAND", _Band.LOWBAND),
        },
    )
    assert selected_msg.select.selected == 1
    assert selected_msg.select.allow_custom is False
    assert selected_msg.select.HasField("custom_value") is False
    assert dict(selected_msg.select.option_values) == {}


def test_decode_protobuf_value_covers_all_variants_and_errors() -> None:
    """decode_protobuf_value decodes valid payloads and rejects invalid ones."""
    assert (
        decode_protobuf_value(
            BoolFieldSpec(display_name="Flag"),
            "boolean",
            ui_pb2.UIFormValue(boolean=True),
        )
        is True
    )
    with pytest.raises(TypeError, match="expects a boolean update"):
        decode_protobuf_value(
            BoolFieldSpec(display_name="Flag"), "text", ui_pb2.UIFormValue(text="x")
        )

    assert (
        decode_protobuf_value(
            IntFieldSpec(display_name="Ch"),
            "number",
            ui_pb2.UIValueUpdateRequest(number=3.0),
        )
        == 3
    )
    assert (
        decode_protobuf_value(
            FloatFieldSpec(display_name="Gain"),
            "number",
            ui_pb2.UIFormValue(number=1.25),
        )
        == 1.25
    )
    with pytest.raises(TypeError, match="expects a numeric update"):
        decode_protobuf_value(
            IntFieldSpec(display_name="Ch"), "boolean", ui_pb2.UIFormValue(boolean=True)
        )
    with pytest.raises(ValueError, match="must be finite"):
        decode_protobuf_value(
            FloatFieldSpec(display_name="Gain"),
            "number",
            ui_pb2.UIFormValue(number=math.nan),
        )
    with pytest.raises(ValueError, match="must be an integer"):
        decode_protobuf_value(
            IntFieldSpec(display_name="Ch"),
            "number",
            ui_pb2.UIFormValue(number=1.5),
        )

    assert (
        decode_protobuf_value(
            StrFieldSpec(display_name="Name"), "text", ui_pb2.UIFormValue(text="hi")
        )
        == "hi"
    )
    with pytest.raises(TypeError, match="expects a text update"):
        decode_protobuf_value(
            StrFieldSpec(display_name="Name"),
            "number",
            ui_pb2.UIFormValue(number=1.0),
        )


def test_decode_protobuf_value_temporal_validation() -> None:
    """Temporal decoding converts Date/Time/Datetime and rejects bad Timestamps."""
    dt_val = dt.datetime(2026, 7, 4, 9, 30, tzinfo=dt.UTC)
    ts = Timestamp()
    ts.FromDatetime(dt_val)

    assert decode_protobuf_value(
        DateFieldSpec(display_name="Day"),
        "datetime",
        ui_pb2.UIFormValue(datetime=ts),
    ) == dt.date(2026, 7, 4)
    assert (
        decode_protobuf_value(
            DatetimeFieldSpec(display_name="At"),
            "datetime",
            ui_pb2.UIFormValue(datetime=ts),
        )
        == dt_val
    )
    assert decode_protobuf_value(
        TimeFieldSpec(display_name="Time"),
        "datetime",
        ui_pb2.UIFormValue(datetime=Timestamp(seconds=3661, nanos=500_000_000)),
    ) == dt.time(1, 1, 1, 500_000)

    with pytest.raises(TypeError, match="expects a datetime update"):
        decode_protobuf_value(
            DateFieldSpec(display_name="Day"), "text", ui_pb2.UIFormValue(text="2026")
        )
    with pytest.raises(ValueError, match="Invalid timestamp nanoseconds"):
        decode_protobuf_value(
            DateFieldSpec(display_name="Day"),
            "datetime",
            ui_pb2.UIFormValue(datetime=Timestamp(seconds=0, nanos=1_000_000_000)),
        )
    with pytest.raises(ValueError, match="Time timestamp out of range"):
        decode_protobuf_value(
            TimeFieldSpec(display_name="Time"),
            "datetime",
            ui_pb2.UIFormValue(datetime=Timestamp(seconds=86_400, nanos=0)),
        )
    with pytest.raises(ValueError, match="Invalid timestamp"):
        decode_protobuf_value(
            DatetimeFieldSpec(display_name="At"),
            "datetime",
            ui_pb2.UIFormValue(datetime=Timestamp(seconds=999_999_999_999, nanos=0)),
        )


def test_decode_protobuf_value_select_and_custom_coercion() -> None:
    """Select decoding resolves option IDs and coerces custom_value strings."""
    opts = {0: SelectOption("USB 0", "/dev/ttyUSB0")}
    str_choice = ChoiceFieldSpec(
        display_name="Port", choices=(), value_type=str, allow_custom=True
    )
    int_choice = ChoiceFieldSpec(
        display_name="Channel", choices=(), value_type=int, allow_custom=True
    )
    float_choice = ChoiceFieldSpec(
        display_name="Freq", choices=(), value_type=float, allow_custom=True
    )
    strict_enum = EnumFieldSpec(display_name="Band", enum_type=_Band)
    unsupported_choice: ChoiceFieldSpec[Any] = ChoiceFieldSpec(
        display_name="Bool", choices=(), value_type=bool, allow_custom=True
    )

    assert (
        decode_protobuf_value(
            str_choice, "option_id", ui_pb2.UIFormValue(option_id=0), options=opts
        )
        == "/dev/ttyUSB0"
    )
    assert (
        decode_protobuf_value(
            str_choice, "custom_value", ui_pb2.UIFormValue(custom_value="/dev/ttyACM0")
        )
        == "/dev/ttyACM0"
    )
    assert (
        decode_protobuf_value(
            int_choice, "custom_value", ui_pb2.UIFormValue(custom_value=" 42 ")
        )
        == 42
    )
    assert (
        decode_protobuf_value(
            float_choice, "custom_value", ui_pb2.UIFormValue(custom_value=" 5.8 ")
        )
        == 5.8
    )

    with pytest.raises(ValueError, match="Option ID 9 is not valid"):
        decode_protobuf_value(
            str_choice, "option_id", ui_pb2.UIFormValue(option_id=9), options=opts
        )
    with pytest.raises(ValueError, match="does not allow custom values"):
        decode_protobuf_value(
            strict_enum, "custom_value", ui_pb2.UIFormValue(custom_value="RACEBAND")
        )
    with pytest.raises(ValueError, match="must be an integer"):
        decode_protobuf_value(
            int_choice, "custom_value", ui_pb2.UIFormValue(custom_value="abc")
        )
    with pytest.raises(ValueError, match="must be a finite number"):
        decode_protobuf_value(
            float_choice, "custom_value", ui_pb2.UIFormValue(custom_value="nan")
        )
    with pytest.raises(ValueError, match="must be a finite number"):
        decode_protobuf_value(
            float_choice, "custom_value", ui_pb2.UIFormValue(custom_value="abc")
        )
    with pytest.raises(TypeError, match="Unsupported custom value type"):
        decode_protobuf_value(
            unsupported_choice, "custom_value", ui_pb2.UIFormValue(custom_value="true")
        )
    with pytest.raises(TypeError, match="expects a selection update"):
        decode_protobuf_value(str_choice, "text", ui_pb2.UIFormValue(text="bad"))
