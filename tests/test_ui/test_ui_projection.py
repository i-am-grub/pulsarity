"""Tests for `@field_schema` and action projection to `UIElements`."""

import asyncio
import datetime as dt
from enum import Enum, auto

import pytest
from google.protobuf.timestamp_pb2 import Timestamp
from pulsarity._core import ctx
from pulsarity._core._protobuf import ui_pb2
from pulsarity._core._protobuf.ui_pb2 import FieldType
from pulsarity._core.database.permission import SystemPerms
from pulsarity._core.events import server as server_evts
from pulsarity._core.fields import (
    ChoiceFieldSpec,
    EnumFieldSpec,
    FieldChoice,
    FieldSchema,
    TextFormat,
    bool_field,
    choice_field,
    date_field,
    datetime_field,
    enum_field,
    field_schema,
    float_field,
    get_field_specs,
    int_field,
    resolve_schema_choices,
    str_field,
    time_field,
)
from pulsarity._core.localization import LocalizationKey
from pulsarity._core.timing_interface.timer_interface import ActionSpec
from pulsarity._core.user_interface.elements import (
    UIButtonField,
    UIElement,
    UIElementTree,
    UIMarkdownField,
)
from pulsarity._core.user_interface.projection import (
    BoundAction,
    FormFieldState,
    LiveSchemaBinding,
    SchemaFormProjection,
    UIProjectionOptions,
    project_action,
    project_field_spec,
)
from pulsarity._core.user_interface.value_field import (
    UIBoolField,
    UINumberField,
    UISelectField,
    UITemporalField,
    UITextField,
)


class _RadioBand(Enum):
    """Sample enum for testing EnumFieldSpec projection."""

    RACEBAND = auto()
    FATSHARK = auto()


def _make_schema_with_provider(
    ports: list[FieldChoice[str]],
    *,
    allow_custom: bool = False,
    fail_provider: bool = False,
):
    async def list_ports() -> tuple[FieldChoice[str], ...]:
        if fail_provider:
            msg = "serial scan failed"
            raise RuntimeError(msg)
        return tuple(ports)

    @field_schema
    class _DeviceSettings(FieldSchema):
        enabled: bool = bool_field(
            default=True,
            display_name_key=LocalizationKey("enabled"),
            description_key=LocalizationKey("enable_receiver"),
        )
        channel: int = int_field(
            default=1, display_name_key=LocalizationKey("channel"), min=1, max=8, step=1
        )
        gain: float = float_field(
            default=1.5,
            display_name_key=LocalizationKey("gain"),
            min=0.0,
            max=10.0,
            step=0.5,
            use_slider=True,
        )
        label: str = str_field(
            default="Node A", display_name_key=LocalizationKey("label"), max_length=16
        )
        contact: str = str_field(
            default="ops@example.com",
            display_name_key=LocalizationKey("contact"),
            text_format=TextFormat.EMAIL,
        )
        race_day: dt.date = date_field(
            default=dt.date(2026, 7, 4), display_name_key=LocalizationKey("race_day")
        )
        start_time: dt.time = time_field(
            default=dt.time(9, 0, 0), display_name_key=LocalizationKey("start_time")
        )
        scheduled_at: dt.datetime = datetime_field(
            default=dt.datetime(2026, 7, 4, 9, 0, tzinfo=dt.UTC),
            display_name_key=LocalizationKey("scheduled_at"),
        )
        band: _RadioBand = enum_field(
            default=_RadioBand.RACEBAND, display_name_key=LocalizationKey("band")
        )
        port: str = choice_field(
            display_name_key=LocalizationKey("serial_port"),
            description_key=LocalizationKey("hardware_device_path"),
            choices=list_ports,
            allow_custom=allow_custom,
        )

    return _DeviceSettings


async def _collect_events(
    count: int,
) -> tuple[list[server_evts.ServerEventData], asyncio.Task[None]]:
    collected: list[server_evts.ServerEventData] = []

    async def _run() -> None:
        async with ctx.event_broker.subscribe() as stream:
            async for evt in stream:
                collected.append(evt)
                if len(collected) == count:
                    break

    task = asyncio.create_task(_run(), eager_start=True)
    return collected, task


async def test_project_field_spec_maps_all_spec_variants() -> None:
    """project_field_spec builds schema-backed UIValueFields for all FieldSpecs."""
    ports = [FieldChoice("USB 0", "/dev/ttyUSB0"), FieldChoice("USB 1", "/dev/ttyUSB1")]
    schema_cls = _make_schema_with_provider(ports, allow_custom=True)
    instance = schema_cls(port="/dev/ttyUSB0")
    specs = get_field_specs(instance)
    resolved = await resolve_schema_choices(schema_cls)

    bool_ui = project_field_spec(specs["enabled"], default=True)
    int_ui = project_field_spec(specs["channel"], default=4)
    slider_ui = project_field_spec(specs["gain"], default=2.5)
    str_ui = project_field_spec(specs["label"], default="RX1")
    email_ui = project_field_spec(specs["contact"], default="a@b.c")
    date_ui = project_field_spec(specs["race_day"], default=dt.date(2026, 7, 4))
    time_ui = project_field_spec(specs["start_time"], default=dt.time(9, 0, 0))
    dt_ui = project_field_spec(
        specs["scheduled_at"],
        default=dt.datetime(2026, 7, 4, 9, 0, tzinfo=dt.UTC),
    )
    enum_ui = project_field_spec(specs["band"], default=_RadioBand.FATSHARK)
    choice_ui = project_field_spec(
        specs["port"], default="/dev/ttyACM9", choices=resolved["port"]
    )

    assert isinstance(bool_ui, UIBoolField)
    assert bool_ui.field_type == FieldType.FIELD_TYPE_CHECKBOX
    assert bool_ui.label == LocalizationKey("enabled")
    assert bool_ui.description == LocalizationKey("enable_receiver")
    assert bool_ui.value is True

    assert isinstance(int_ui, UINumberField)
    assert int_ui.field_type == FieldType.FIELD_TYPE_NUMBER
    assert int_ui.element_to_message().number.integer_only is True
    assert int_ui.value == 4

    assert isinstance(slider_ui, UINumberField)
    assert slider_ui.field_type == FieldType.FIELD_TYPE_RANGE
    assert slider_ui.element_to_message().number.integer_only is False
    assert slider_ui.value == 2.5

    assert isinstance(str_ui, UITextField)
    assert str_ui.field_type == FieldType.FIELD_TYPE_TEXT
    assert str_ui.element_to_message().text.max_length == 16
    assert isinstance(email_ui, UITextField)
    assert email_ui.field_type == FieldType.FIELD_TYPE_EMAIL
    assert isinstance(date_ui, UITemporalField)
    assert date_ui.field_type == FieldType.FIELD_TYPE_DATE
    assert isinstance(time_ui, UITemporalField)
    assert time_ui.field_type == FieldType.FIELD_TYPE_TIME
    assert isinstance(dt_ui, UITemporalField)
    assert dt_ui.field_type == FieldType.FIELD_TYPE_DATETIME

    assert isinstance(enum_ui, UISelectField)
    assert enum_ui.field_type == FieldType.FIELD_TYPE_SELECT
    assert [lbl for lbl, _ in enum_ui.get_options().values()] == [
        "RACEBAND",
        "FATSHARK",
    ]
    assert enum_ui.value is _RadioBand.FATSHARK

    assert isinstance(choice_ui, UISelectField)
    assert choice_ui.field_type == FieldType.FIELD_TYPE_SELECT
    assert choice_ui.element_to_message().select.allow_custom is True
    assert choice_ui.value == "/dev/ttyACM9"
    assert choice_ui.selected_option_id is None


def test_project_field_spec_rejects_unbound_specs_and_invalid_choices() -> None:
    """project_field_spec rejects unbound specs and choices on non-choice specs."""
    with pytest.raises(TypeError, match="not bound"):
        project_field_spec(EnumFieldSpec(display_name="Unbound Enum"))
    with pytest.raises(TypeError, match="not bound"):
        project_field_spec(ChoiceFieldSpec(display_name="Unbound Choice", choices=()))
    with pytest.raises(TypeError, match="ChoiceFieldSpec"):
        project_field_spec(
            get_field_specs(_make_schema_with_provider([]))["channel"],
            choices=(FieldChoice("A", "a"),),
        )


async def test_project_action_accepts_timing_action_spec() -> None:
    """project_action structurally accepts timing_interface.ActionSpec."""
    called = False

    async def calibrate() -> None:
        nonlocal called
        called = True

    spec = ActionSpec(
        uid="calibrate",
        display_name_key=LocalizationKey("calibrate"),
        attr_name="calibrate",
        description_key=LocalizationKey("measure_baseline_rssi"),
    )
    button = project_action(BoundAction(spec=spec, callback=calibrate))

    assert isinstance(button, UIButtonField)
    assert button.text == LocalizationKey("calibrate")
    assert button.description == LocalizationKey("measure_baseline_rssi")
    assert button.registered is False
    await button.trigger()
    assert called is True


async def test_live_schema_binding_bidirectional_writeback_and_sync() -> None:
    """LiveSchemaBinding syncs updates in both directions and runs bound actions."""
    ports = [FieldChoice("USB 0", "/dev/ttyUSB0"), FieldChoice("USB 1", "/dev/ttyUSB1")]
    schema_cls = _make_schema_with_provider(ports, allow_custom=False)
    current = schema_cls(port="/dev/ttyUSB0")

    received_changes: list[tuple[str, object]] = []
    reject_next = False

    async def on_field_change(field_name: str, value: object) -> None:
        if reject_next:
            msg = "rejected by timer"
            raise RuntimeError(msg)
        received_changes.append((field_name, value))

    action_calls: list[str] = []
    calibrate_spec = ActionSpec(
        uid="calibrate",
        display_name_key=LocalizationKey("calibrate_node"),
        attr_name="calibrate",
        description_key=LocalizationKey("runs_calibration"),
    )

    resolved_choices = await resolve_schema_choices(current)
    binding = LiveSchemaBinding.create(
        current,
        on_field_change=on_field_change,
        actions=(
            BoundAction(
                spec=calibrate_spec, callback=lambda: action_calls.append("calibrated")
            ),
        ),
        resolved_choices=resolved_choices,
        options=UIProjectionOptions(
            label="Node 1",
            permission=SystemPerms.SYSTEM_CONTROL,
        ),
    )

    assert binding.registered is True
    assert binding.schema_type is schema_cls
    assert binding.tree.label == "Node 1"
    assert list(binding.actions.keys()) == ["calibrate"]
    assert all(f.registered for f in binding.fields.values())
    assert all(b.registered for b in binding.actions.values())

    assert await binding.fields["channel"].apply_update(5) == 5
    assert received_changes == [("channel", 5)]

    reject_next = True
    with pytest.raises(RuntimeError, match="rejected by timer"):
        await binding.fields["channel"].apply_update(6)
    assert binding.fields["channel"].value == 5

    await binding.actions["calibrate"].trigger()
    assert action_calls == ["calibrated"]

    updated = schema_cls(
        enabled=False,
        channel=5,
        gain=4.0,
        port="/dev/ttyUSB0",
    )
    published, task = await _collect_events(2)
    try:
        changed = binding.sync_from_schema(updated)
        await asyncio.wait_for(task, timeout=1.0)
    finally:
        if not task.done():
            task.cancel()

    assert changed == frozenset({"enabled", "gain"})
    assert binding.fields["enabled"].value is False
    assert binding.fields["gain"].value == 4.0
    assert len(published) == 2

    binding.unregister()
    binding.unregister()  # idempotent


async def test_live_schema_binding_choice_refresh_disable_and_teardown() -> None:
    """LiveSchemaBinding refreshes dynamic choices, toggles disabled, and tears down."""
    ports = [FieldChoice("USB 0", "/dev/ttyUSB0"), FieldChoice("USB 1", "/dev/ttyUSB1")]
    schema_cls = _make_schema_with_provider(ports, allow_custom=False)
    current = schema_cls(port="/dev/ttyUSB0")

    section_tree = UIElementTree(label="Timer 1", auto_register=True)
    calibrate_spec = ActionSpec(
        uid="calibrate",
        display_name_key=LocalizationKey("calibrate"),
        attr_name="calibrate",
    )
    resolved_choices = await resolve_schema_choices(current)
    binding = LiveSchemaBinding.create(
        current,
        actions=(BoundAction(spec=calibrate_spec, callback=lambda: None),),
        resolved_choices=resolved_choices,
        options=UIProjectionOptions(label="Node 1"),
    )
    section_tree.add_element(binding.tree)

    ports[:] = [FieldChoice("USB 1", "/dev/ttyUSB1")]
    refresh_events, refresh_task = await _collect_events(1)
    try:
        await binding.refresh_choices()
        await binding.refresh_choices()  # identical refresh is a no-op
        await asyncio.wait_for(refresh_task, timeout=1.0)
    finally:
        if not refresh_task.done():
            refresh_task.cancel()

    assert len(refresh_events) == 1
    port_field = binding.fields["port"]
    assert isinstance(port_field, UISelectField)
    assert port_field.value is None
    assert [lbl for lbl, _ in port_field.get_options().values()] == ["USB 1"]

    with pytest.raises(KeyError, match="Unknown field"):
        await binding.refresh_choices("does_not_exist")
    with pytest.raises(TypeError, match="not a ChoiceFieldSpec"):
        await binding.refresh_choices("channel")

    binding.set_disabled(True, publish=False)
    assert all(f.disabled for f in binding.fields.values())
    assert all(b.disabled for b in binding.actions.values())

    binding.unregister()
    assert binding.registered is False
    assert binding.tree not in section_tree
    assert len(ctx.ui_registry.value_fields) == 0
    assert len(ctx.ui_registry.button_fields) == 0
    assert list(ctx.ui_registry.trees.values()) == [section_tree]


async def test_live_schema_binding_error_handling_and_atomic_creation() -> None:
    """LiveSchemaBinding validates inputs and leaks nothing when providers fail."""
    failing_schema = _make_schema_with_provider(
        [FieldChoice("USB 0", "/dev/ttyUSB0")], fail_provider=True
    )
    instance = failing_schema(port="/dev/ttyUSB0")

    with pytest.raises(RuntimeError, match="serial scan failed"):
        await resolve_schema_choices(instance)

    assert len(ctx.ui_registry.value_fields) == 0
    assert len(ctx.ui_registry.button_fields) == 0
    assert len(ctx.ui_registry.trees) == 0

    with pytest.raises(TypeError, match="instance, not a class"):
        LiveSchemaBinding.create(failing_schema)

    working_schema = _make_schema_with_provider([FieldChoice("USB 0", "/dev/ttyUSB0")])
    ok_instance = working_schema(port="/dev/ttyUSB0")
    dup_spec = ActionSpec(
        uid="reset", display_name_key=LocalizationKey("reset"), attr_name="reset"
    )
    ok_choices = await resolve_schema_choices(ok_instance)

    with pytest.raises(ValueError, match="Duplicate action uid"):
        LiveSchemaBinding.create(
            ok_instance,
            actions=(
                BoundAction(spec=dup_spec, callback=lambda: None),
                BoundAction(spec=dup_spec, callback=lambda: None),
            ),
            resolved_choices=ok_choices,
        )

    binding = LiveSchemaBinding.create(
        ok_instance,
        resolved_choices=ok_choices,
        options=UIProjectionOptions(auto_register=False),
    )
    assert binding.registered is False
    binding.register()
    assert binding.registered is True
    with pytest.raises(RuntimeError, match="already registered"):
        binding.register()

    @field_schema
    class _OtherSchema(FieldSchema):
        flag: bool = bool_field(default=False, display_name_key=LocalizationKey("flag"))

    with pytest.raises(TypeError, match="Expected instance of"):
        binding.sync_from_schema(_OtherSchema())

    binding.unregister()


async def test_schema_form_projection_is_unregistered_and_validates_atomically() -> (
    None
):
    """SchemaFormProjection serializes UIFormSchema without polluting global stores."""
    ports = [FieldChoice("USB 0", "/dev/ttyUSB0"), FieldChoice("USB 1", "/dev/ttyUSB1")]
    schema_cls = _make_schema_with_provider(ports, allow_custom=True)

    published, task = await _collect_events(1)
    try:
        resolved_choices = await resolve_schema_choices(schema_cls)
        uid_probe = UIMarkdownField("probe", auto_register=False)
        form = SchemaFormProjection.create(
            schema_cls, resolved_choices=resolved_choices
        )
        assert form.schema_type is schema_cls
        assert all(
            isinstance(f, FormFieldState) and not isinstance(f, UIElement)
            for f in form.fields.values()
        )
        assert len(ctx.ui_registry.value_fields) == 0
        assert len(ctx.ui_registry.trees) == 0
        assert len(ctx.ui_registry.button_fields) == 0
        assert len(ctx.ui_registry.markdown_fields) == 0

        form_msg = form.to_message()
        by_name = {entry.name: entry.field for entry in form_msg.fields}
        assert by_name["enabled"].label.key == "enabled"
        assert by_name["enabled"].description.key == "enable_receiver"
        assert by_name["channel"].number.integer_only is True
        assert by_name["channel"].number.min == 1.0
        assert by_name["channel"].number.max == 8.0
        assert by_name["channel"].number.step == 1.0
        assert by_name["gain"].field_type == FieldType.FIELD_TYPE_RANGE
        assert by_name["contact"].field_type == FieldType.FIELD_TYPE_EMAIL
        assert by_name["race_day"].field_type == FieldType.FIELD_TYPE_DATE
        assert by_name["label"].text.max_length == 16
        assert by_name["port"].select.allow_custom is True
        assert by_name["port"].select.HasField("selected") is False
        assert by_name["port"].select.HasField("custom_value") is False

        ports.append(FieldChoice("USB 2", "/dev/ttyUSB2"))
        await form.refresh_choices("port")
        assert len(form.to_message().fields[-1].field.select.mapping) == 3

        submitted = form.validate_submission(
            {"channel": 4, "gain": 3.0, "port": "/dev/ttyACM0"}
        )
        assert isinstance(submitted, schema_cls)
        assert submitted.channel == 4
        assert submitted.gain == 3.0
        assert submitted.port == "/dev/ttyACM0"

        with pytest.raises(ValueError, match="channel must be <= 8"):
            form.validate_submission({"channel": 99, "port": "/dev/ttyUSB0"})

        sentinel = UIMarkdownField("done", auto_register=True)
        assert sentinel.uid == uid_probe.uid + 1
        sentinel.set_text("really done")
        await asyncio.wait_for(task, timeout=1.0)
    finally:
        if not task.done():
            task.cancel()

    assert len(published) == 1
    assert isinstance(published[0], server_evts.UIElementUpdate)
    assert published[0].ui_element is sentinel


async def test_schema_form_projection_from_instance_and_initial_values() -> None:
    """SchemaFormProjection supports existing instances and initial_values overrides."""
    ports = [FieldChoice("USB 0", "/dev/ttyUSB0"), FieldChoice("USB 1", "/dev/ttyUSB1")]
    schema_cls = _make_schema_with_provider(ports, allow_custom=False)
    existing = schema_cls(channel=6, port="/dev/ttyUSB1")

    resolved_choices = await resolve_schema_choices(existing)
    form = SchemaFormProjection.create(
        existing,
        initial_values={"channel": 2},
        resolved_choices=resolved_choices,
        disabled=True,
    )
    assert form.fields["channel"].value == 2
    assert form.fields["port"].value == "/dev/ttyUSB1"
    assert all(f.disabled for f in form.fields.values())
    assert len(ctx.ui_registry.value_fields) == 0

    with pytest.raises(ValueError, match="Unknown field 'nope'"):
        SchemaFormProjection.create(
            existing, initial_values={"nope": 1}, resolved_choices=resolved_choices
        )


async def test_schema_form_projection_decode_and_validate_protobuf_submission() -> None:
    """decode_submission & validate_protobuf_submission decode all variants cleanly."""
    ports = [FieldChoice("USB 0", "/dev/ttyUSB0"), FieldChoice("USB 1", "/dev/ttyUSB1")]
    schema_cls = _make_schema_with_provider(ports, allow_custom=True)
    form = SchemaFormProjection.create(
        schema_cls, resolved_choices=await resolve_schema_choices(schema_cls)
    )

    day_ts = Timestamp()
    day_ts.FromDatetime(dt.datetime(2026, 7, 4, tzinfo=dt.UTC))
    submission = ui_pb2.UIFormSubmission(
        entries=[
            ui_pb2.UIFormEntry(name="enabled", value=ui_pb2.UIFormValue(boolean=False)),
            ui_pb2.UIFormEntry(name="channel", value=ui_pb2.UIFormValue(number=5.0)),
            ui_pb2.UIFormEntry(name="gain", value=ui_pb2.UIFormValue(number=2.5)),
            ui_pb2.UIFormEntry(name="label", value=ui_pb2.UIFormValue(text="Main")),
            ui_pb2.UIFormEntry(
                name="contact", value=ui_pb2.UIFormValue(text="rd@example.com")
            ),
            ui_pb2.UIFormEntry(
                name="race_day", value=ui_pb2.UIFormValue(datetime=day_ts)
            ),
            ui_pb2.UIFormEntry(
                name="port", value=ui_pb2.UIFormValue(custom_value="/dev/ttyACM9")
            ),
        ]
    )

    instance = form.validate_protobuf_submission(submission)
    assert instance.enabled is False
    assert instance.channel == 5
    assert instance.gain == 2.5
    assert instance.label == "Main"
    assert instance.contact == "rd@example.com"
    assert instance.race_day == dt.date(2026, 7, 4)
    assert instance.port == "/dev/ttyACM9"
    assert len(ctx.ui_registry.value_fields) == 0

    select_schema = _make_schema_with_provider(ports, allow_custom=False)
    select_form = SchemaFormProjection.create(
        select_schema, resolved_choices=await resolve_schema_choices(select_schema)
    )
    select_instance = select_form.validate_protobuf_submission(
        ui_pb2.UIFormSubmission(
            entries=[
                ui_pb2.UIFormEntry(name="port", value=ui_pb2.UIFormValue(option_id=1)),
            ]
        )
    )
    assert select_instance.port == "/dev/ttyUSB1"
    assert len(ctx.ui_registry.value_fields) == 0


async def test_schema_form_projection_decode_submission_errors() -> None:
    """decode_submission rejects duplicates, unknowns, empty values, and bad types."""
    ports = [FieldChoice("USB 0", "/dev/ttyUSB0")]
    schema_cls = _make_schema_with_provider(ports, allow_custom=False)
    form = SchemaFormProjection.create(
        schema_cls, resolved_choices=await resolve_schema_choices(schema_cls)
    )

    with pytest.raises(ValueError, match="Duplicate field 'channel'"):
        form.decode_submission(
            ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(
                        name="channel", value=ui_pb2.UIFormValue(number=1.0)
                    ),
                    ui_pb2.UIFormEntry(
                        name="channel", value=ui_pb2.UIFormValue(number=2.0)
                    ),
                ]
            )
        )

    with pytest.raises(ValueError, match="Unknown field 'missing'"):
        form.decode_submission(
            ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(
                        name="missing", value=ui_pb2.UIFormValue(text="x")
                    ),
                ]
            )
        )

    with pytest.raises(ValueError, match="Field 'channel' value is empty"):
        form.decode_submission(
            ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(name="channel", value=ui_pb2.UIFormValue()),
                ]
            )
        )

    with pytest.raises(TypeError, match="channel expects a numeric update"):
        form.decode_submission(
            ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(
                        name="channel", value=ui_pb2.UIFormValue(text="bad")
                    ),
                ]
            )
        )

    with pytest.raises(ValueError, match="does not allow custom values"):
        form.decode_submission(
            ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(
                        name="port", value=ui_pb2.UIFormValue(custom_value="/dev/bad")
                    ),
                ]
            )
        )

    assert len(ctx.ui_registry.value_fields) == 0


def test_static_schema_projection_is_purely_synchronous() -> None:
    """Static schemas project and validate synchronously without pre-resolution."""

    @field_schema
    class _StaticSchema(FieldSchema):
        enabled: bool = bool_field(
            default=True, display_name_key=LocalizationKey("enabled")
        )
        port: str = choice_field(
            display_name_key=LocalizationKey("port"),
            choices=(
                FieldChoice("USB 0", "/dev/ttyUSB0"),
                FieldChoice("USB 1", "/dev/ttyUSB1"),
            ),
            default="/dev/ttyUSB0",
        )

    binding = LiveSchemaBinding.create(
        _StaticSchema(), options=UIProjectionOptions(label="Static")
    )
    assert binding.registered is True
    assert binding.fields["port"].value == "/dev/ttyUSB0"
    binding.unregister()

    form = SchemaFormProjection.create(_StaticSchema)
    validated = form.validate_submission({"enabled": False, "port": "/dev/ttyUSB1"})
    assert validated == _StaticSchema(enabled=False, port="/dev/ttyUSB1")

    dynamic_schema = _make_schema_with_provider(
        [FieldChoice("USB 0", "/dev/ttyUSB0")], allow_custom=False
    )
    unprepped_form = SchemaFormProjection.create(dynamic_schema)
    with pytest.raises(RuntimeError, match="must be pre-resolved"):
        unprepped_form.validate_submission({"port": "/dev/ttyUSB0"})

    assert len(ctx.ui_registry.value_fields) == 0
