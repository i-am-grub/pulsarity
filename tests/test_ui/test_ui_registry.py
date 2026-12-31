"""Tests for UIPage and UIElement registration, validation, hooks, and lifecycle."""

import asyncio
import datetime as dt
import logging
from contextlib import contextmanager
from enum import Enum, auto
from typing import TYPE_CHECKING, Any, override

import pytest
from google.protobuf.timestamp_pb2 import Timestamp
from pulsarity._core import ctx
from pulsarity._core._protobuf import ui_pb2
from pulsarity._core._protobuf.ui_pb2 import FieldType, UIElementType
from pulsarity._core._protobuf.websocket_pb2 import EventID, WebsocketEvent
from pulsarity._core.database.permission import SystemDefaultPerms
from pulsarity._core.events import server as server_evts
from pulsarity._core.fields import (
    BoolFieldSpec,
    ChoiceFieldSpec,
    DateFieldSpec,
    DatetimeFieldSpec,
    EnumFieldSpec,
    FieldChoice,
    FloatFieldSpec,
    IntFieldSpec,
    StrFieldSpec,
    TextFormat,
    TimeFieldSpec,
)
from pulsarity._core.user_interface.elements import (
    UIButtonField,
    UIElement,
    UIElementTree,
    UIMarkdownField,
)
from pulsarity._core.user_interface.pages import UIPage
from pulsarity._core.user_interface.value_field import (
    UIBoolField,
    UINumberField,
    UISelectField,
    UITemporalField,
    UITextField,
    UIValueField,
    apply_value_update_message,
)

if TYPE_CHECKING:
    from collections.abc import Generator


class _SampleMode(Enum):
    """Sample enum for testing EnumFieldSpec-backed UIValueField."""

    MANUAL = auto()
    AUTO = auto()


@contextmanager
def _with_permissions(perms: set[str]) -> Generator[None]:
    """Temporarily set the active user permissions contextvar."""
    token = ctx.user_permissions_ctx.set(perms)
    try:
        yield
    finally:
        ctx.user_permissions_ctx.reset(token)


async def _collect_events(
    count: int,
) -> tuple[list[server_evts.ServerEventData], asyncio.Task[None]]:
    """Start an eager subscriber task collecting `count` broker events."""
    collected: list[server_evts.ServerEventData] = []

    async def _run() -> None:
        async with ctx.event_broker.subscribe() as stream:
            async for evt in stream:
                collected.append(evt)
                if len(collected) == count:
                    break

    task = asyncio.create_task(_run(), eager_start=True)
    return collected, task


def test_ui_page_rejects_missing_parent() -> None:
    """Creating a UIPage with an unregistered parent name raises RuntimeError."""
    with pytest.raises(RuntimeError, match="does not exist"):
        UIPage("child", parent="missing-parent")


def test_default_timers_page_is_registered_without_dynamic_route_entry() -> None:
    """Built-in 'timers' page name is recognized but omitted from dynamic UIPages."""
    assert ctx.ui_registry.is_page_name_registered("timers") is True
    assert ctx.ui_registry.is_page_name_registered("TIMERS") is True

    with _with_permissions(set()):
        assert list(ctx.ui_registry.pages_to_message().pages) == []


async def test_element_tree_set_page_mapping_order_reorders_and_validates() -> None:
    """set_page_mapping_order reorders trees, publishes once, and rejects bad input."""
    t1 = UIElementTree(label="First", auto_register=True)
    t2 = UIElementTree(label="Second", auto_register=True)
    t3 = UIElementTree(label="Other", auto_register=True)
    t1.map_to_page("timers", publish=False)
    t2.map_to_page("timers", publish=False)
    t3.map_to_page("timers", publish=False)

    events, sub_task = await _collect_events(1)
    ctx.ui_registry.set_page_mapping_order("timers", [t2, t1], publish=True)
    await asyncio.wait_for(sub_task, timeout=1.0)

    assert len(events) == 1
    assert isinstance(events[0], server_evts.UIETreeMappingUpdate)
    assert events[0].page_name == "timers"
    assert events[0].trees == (t2, t1, t3)

    # No-op reorder does not mutate; publish=False reorders silently
    ctx.ui_registry.set_page_mapping_order("timers", [t2, t1], publish=True)
    ctx.ui_registry.set_page_mapping_order("timers", [t3, t2, t1], publish=False)
    ctx.ui_registry.set_page_mapping_order("timers", [t2, t1], publish=False)
    with _with_permissions(set()):
        mapped = ctx.ui_registry.mappings_to_message().mapping["timers"].element_ids
    assert list(mapped) == [t2.uid, t1.uid, t3.uid]

    unmapped = UIElementTree(label="Unmapped", auto_register=True)
    with pytest.raises(ValueError, match="not mapped to page"):
        ctx.ui_registry.set_page_mapping_order("timers", [unmapped])
    with pytest.raises(ValueError, match="Duplicate"):
        ctx.ui_registry.set_page_mapping_order("timers", [t1, t1])
    with pytest.raises(ValueError, match="No element trees are mapped"):
        ctx.ui_registry.set_page_mapping_order("missing_page", [t1])
    # Empty sequence on an unmapped page is a safe no-op
    ctx.ui_registry.set_page_mapping_order("missing_page", [])


@pytest.mark.parametrize(
    ("name", "is_valid"),
    [
        pytest.param("settings", True, id="simple-lowercase"),
        pytest.param("my-page_1.0~beta", True, id="allowed-uri-unreserved-chars"),
        pytest.param("bad page name!", False, id="spaces-and-punctuation"),
        pytest.param("", False, id="empty-name"),
        pytest.param("nested/page", False, id="slash-not-allowed"),
    ],
)
def test_ui_page_name_validation(name: str, is_valid: bool) -> None:
    """UIPage accepts URL-safe names and rejects invalid characters or empty strings."""
    if is_valid:
        page = UIPage(name)
        assert page.name == name
    else:
        with pytest.raises(ValueError, match="Invalid UI page name"):
            UIPage(name)


def test_ui_page_register_unregister_and_case_insensitive_lookup() -> None:
    """UIPage transitions cleanly and performs case-insensitive name checks."""
    page = UIPage("Settings")
    assert page.registered is False
    assert ctx.ui_registry.is_page_name_registered(page) is False

    page.register()
    assert page.registered is True
    assert ctx.ui_registry.is_page_name_registered("settings") is True
    assert ctx.ui_registry.is_page_name_registered("SETTINGS") is True
    assert ctx.ui_registry.is_page_name_registered(page) is True

    child = UIPage("advanced", parent="SETTINGS", auto_register=True)
    assert child.parent_name == "SETTINGS"

    page.unregister()
    assert page.registered is False
    assert ctx.ui_registry.is_page_name_registered("settings") is False

    with pytest.raises(RuntimeError, match="not registered"):
        page.unregister()

    page.register()
    assert page.registered is True


def test_ui_page_rejects_duplicate_and_case_insensitive_registration() -> None:
    """Registering the same page twice or colliding case-insensitively raises."""
    page = UIPage("settings", auto_register=True)

    with pytest.raises(RuntimeError, match="already registered"):
        page.register()

    with pytest.raises(ValueError, match="already been registered"):
        UIPage("SETTINGS").register()


def test_ui_page_auto_register_attaches_to_parent() -> None:
    """Creating a child page with a registered parent sets parent_name."""
    parent = UIPage("settings", auto_register=True)
    child = UIPage("advanced", parent=parent, auto_register=True)

    assert child.registered is True
    assert child.parent_name == "settings"


@pytest.mark.parametrize(
    ("permissions", "expected_pages"),
    [
        pytest.param(set(), ["advanced"], id="without-required-permission"),
        pytest.param(
            {SystemDefaultPerms.READ_PILOTS},
            ["settings", "advanced"],
            id="with-required-permission",
        ),
    ],
)
def test_ui_page_pages_to_message_filters_by_permission(
    permissions: set[str], expected_pages: list[str]
) -> None:
    """UIRegistry.pages_to_message omits pages whose permission is not held."""
    parent = UIPage(
        "settings", permission=SystemDefaultPerms.READ_PILOTS, auto_register=True
    )
    UIPage("advanced", parent=parent, auto_register=True)

    with _with_permissions(permissions):
        msg = ctx.ui_registry.pages_to_message()

    assert [p.name for p in msg.pages] == expected_pages


def test_ui_elements_support_identity_hashing_and_equality() -> None:
    """All UIElement classes including containers are hashable by identity."""
    tree_a = UIElementTree(label="A")
    tree_b = UIElementTree(label="A")
    select_spec = ChoiceFieldSpec(
        display_name="Mode",
        choices=(FieldChoice("One", "1"),),
        value_type=str,
    )
    select_a = UISelectField(spec=select_spec)
    select_b = UISelectField(spec=select_spec)
    text_a = UITextField(spec=StrFieldSpec(display_name="Name"), default="x")
    button_a = UIButtonField(text="Run", callback=lambda: None)
    markdown_a = UIMarkdownField(text="# Hi")

    elements = {tree_a, tree_b, select_a, select_b, text_a, button_a, markdown_a}
    assert len(elements) == 7
    assert tree_a != tree_b
    assert select_a != select_b


def test_ui_element_lookup_and_registration_guards() -> None:
    """UIRegistry typed lookups respect element stores and guard duplicates."""
    text = UITextField(spec=StrFieldSpec(display_name="Name"), auto_register=True)
    btn = UIButtonField("Run", lambda: None, auto_register=True)

    assert ctx.ui_registry.get_value_field(text.uid) is text
    assert ctx.ui_registry.get_button_field(text.uid) is None
    assert ctx.ui_registry.get_button_field(btn.uid) is btn
    assert ctx.ui_registry.get_element(text.uid) is text
    assert ctx.ui_registry.get_element(btn.uid) is btn
    assert ctx.ui_registry.get_value_field(999_999) is None
    assert ctx.ui_registry.get_element(999_999) is None

    with pytest.raises(RuntimeError, match="already registered"):
        text.register()

    text.unregister()
    assert text.registered is False
    with pytest.raises(RuntimeError, match="not registered"):
        text.unregister()


async def test_ui_element_visibility_toggles_and_publishes_update_event() -> None:
    """Toggling visibility updates state and publishes only when registered."""
    markdown = UIMarkdownField(text="**hello**", auto_register=True)
    assert markdown.registered is True
    assert markdown.visible is True

    published, task = await _collect_events(3)
    try:
        markdown.set_invisible()
        assert markdown.visible is False
        markdown.set_invisible()  # no-op

        markdown.set_visible()
        assert markdown.visible is True

        markdown.set_invisible(publish=False)
        assert markdown.visible is False

        markdown.visible = True
        assert markdown.visible is True

        await asyncio.wait_for(task, timeout=1.0)
    finally:
        if not task.done():
            task.cancel()

    assert len(published) == 3
    for evt in published:
        assert isinstance(evt, server_evts.UIElementUpdate)
        assert evt.ui_element is markdown

    with pytest.raises(TypeError, match="visible must be a bool"):
        markdown.visible = 1


async def test_unregistered_elements_never_publish_updates() -> None:
    """Mutations on unregistered elements do not emit UIElementUpdate events."""
    published, task = await _collect_events(1)
    try:
        text = UITextField(spec=StrFieldSpec(display_name="Transient"), default="a")
        text.value = "b"
        text.set_invisible()
        text.set_disabled(True)

        sentinel = UIMarkdownField(text="sentinel", auto_register=True)
        sentinel.set_text("updated")

        await asyncio.wait_for(task, timeout=1.0)
    finally:
        if not task.done():
            task.cancel()

    assert len(published) == 1
    assert isinstance(published[0], server_evts.UIElementUpdate)
    assert published[0].ui_element is sentinel


def test_ui_value_field_serializes_all_field_spec_types() -> None:
    """UIValueField maps every FieldSpec type to its exact wire representation."""
    dt_val = dt.datetime(2026, 6, 15, 12, 30, 0, tzinfo=dt.UTC)
    cases: list[tuple[UIValueField, FieldType]] = [
        (
            UITextField(
                spec=StrFieldSpec(
                    display_name="Callsign", description="desc", max_length=20
                ),
                default="initial",
            ),
            FieldType.FIELD_TYPE_TEXT,
        ),
        (
            UITextField(
                spec=StrFieldSpec(
                    display_name="Secret", text_format=TextFormat.PASSWORD
                ),
                default="pw",
            ),
            FieldType.FIELD_TYPE_PASSWORD,
        ),
        (
            UITextField(
                spec=StrFieldSpec(display_name="Email", text_format=TextFormat.EMAIL),
                default="a@b.c",
            ),
            FieldType.FIELD_TYPE_EMAIL,
        ),
        (
            UITextField(
                spec=StrFieldSpec(display_name="Site", text_format=TextFormat.URL),
                default="https://example.com",
            ),
            FieldType.FIELD_TYPE_URL,
        ),
        (
            UITextField(
                spec=StrFieldSpec(display_name="Phone", text_format=TextFormat.TEL),
                default="555-0100",
            ),
            FieldType.FIELD_TYPE_TEL,
        ),
        (
            UINumberField(
                spec=IntFieldSpec(display_name="Count", min=0, max=10, step=1),
                default=5,
            ),
            FieldType.FIELD_TYPE_NUMBER,
        ),
        (
            UINumberField(
                spec=IntFieldSpec(
                    display_name="Level", min=0, max=100, step=5, use_slider=True
                ),
                default=50,
            ),
            FieldType.FIELD_TYPE_RANGE,
        ),
        (
            UINumberField(
                spec=FloatFieldSpec(
                    display_name="Gain", min=0.0, max=1.0, step=0.1, use_slider=True
                ),
                default=0.5,
            ),
            FieldType.FIELD_TYPE_RANGE,
        ),
        (
            UIBoolField(spec=BoolFieldSpec(display_name="Active"), default=True),
            FieldType.FIELD_TYPE_CHECKBOX,
        ),
        (
            UITemporalField(
                spec=DatetimeFieldSpec(display_name="When"), default=dt_val
            ),
            FieldType.FIELD_TYPE_DATETIME,
        ),
        (
            UITemporalField(
                spec=DateFieldSpec(display_name="Day"), default=dt.date(2026, 6, 15)
            ),
            FieldType.FIELD_TYPE_DATE,
        ),
        (
            UITemporalField(
                spec=TimeFieldSpec(display_name="Clock"), default=dt.time(1, 2, 3)
            ),
            FieldType.FIELD_TYPE_TIME,
        ),
        (
            UISelectField(
                spec=EnumFieldSpec(display_name="Mode", enum_type=_SampleMode),
                default=_SampleMode.AUTO,
            ),
            FieldType.FIELD_TYPE_SELECT,
        ),
    ]

    for field_obj, expected_type in cases:
        msg = field_obj.element_to_message()
        assert field_obj.field_type == expected_type
        assert msg.field_type == expected_type

    text_msg = cases[0][0].element_to_message()
    assert text_msg.label == "Callsign"
    assert text_msg.description == "desc"
    assert text_msg.text.value == "initial"
    assert text_msg.text.max_length == 20

    int_msg = cases[5][0].element_to_message()
    assert int_msg.number.integer_only is True
    assert int_msg.number.value == 5.0

    float_msg = cases[7][0].element_to_message()
    assert float_msg.number.integer_only is False
    assert float_msg.number.value == 0.5

    assert cases[8][0].element_to_message().boolean is True
    assert cases[9][0].element_to_message().datetime.ToDatetime(tzinfo=dt.UTC) == dt_val
    assert cases[10][0].element_to_message().datetime.ToDatetime(tzinfo=dt.UTC) == (
        dt.datetime(2026, 6, 15, tzinfo=dt.UTC)
    )
    assert cases[11][0].element_to_message().datetime.seconds == 3723
    enum_msg = cases[12][0].element_to_message()
    assert dict(enum_msg.select.mapping) == {0: "MANUAL", 1: "AUTO"}
    assert enum_msg.select.selected == 1


def test_ui_value_field_presence_semantics_and_double_precision() -> None:
    """Optional fields distinguish unset from zero/empty and keep 53-bit ints."""
    unset_num = UINumberField(spec=IntFieldSpec(display_name="Unset", min=0, max=10))
    zero_num = UINumberField(
        spec=IntFieldSpec(display_name="Zero", min=0, max=10), default=0
    )
    large_int = 9_007_199_254_740_991
    big_num = UINumberField(spec=IntFieldSpec(display_name="Large"), default=large_int)
    unset_str = UITextField(spec=StrFieldSpec(display_name="Notes", max_length=5))
    empty_str = UITextField(
        spec=StrFieldSpec(display_name="Notes", max_length=5), default=""
    )
    unset_dt = UITemporalField(spec=DatetimeFieldSpec(display_name="DT"))
    unset_date = UITemporalField(spec=DateFieldSpec(display_name="D"))
    unset_time = UITemporalField(spec=TimeFieldSpec(display_name="T"))
    default_bool = UIBoolField(spec=BoolFieldSpec(display_name="Flag"))

    assert unset_num.element_to_message().number.HasField("value") is False
    assert zero_num.element_to_message().number.HasField("value") is True
    assert zero_num.element_to_message().number.value == 0.0
    assert big_num.element_to_message().number.value == large_int

    assert unset_str.element_to_message().text.HasField("value") is False
    assert unset_str.element_to_message().text.max_length == 5
    assert empty_str.element_to_message().text.HasField("value") is True
    assert empty_str.element_to_message().text.value == ""

    assert unset_dt.element_to_message().WhichOneof("value") is None
    assert unset_date.element_to_message().WhichOneof("value") is None
    assert unset_time.element_to_message().WhichOneof("value") is None
    assert default_bool.value is False
    default_bool.value = True
    assert default_bool.value is True


def test_ui_value_field_rejects_unbound_specs_and_invalid_choices() -> None:
    """UIValueField subclasses reject mismatched/unbound specs and invalid values."""
    wrong_int: Any = IntFieldSpec(display_name="Wrong")
    with pytest.raises(TypeError, match="requires StrFieldSpec"):
        UITextField(spec=wrong_int)

    wrong_str: Any = StrFieldSpec(display_name="Wrong")
    with pytest.raises(TypeError, match="requires EnumFieldSpec, ChoiceFieldSpec"):
        UISelectField(spec=wrong_str)

    with pytest.raises(TypeError, match="not bound"):
        UISelectField(spec=EnumFieldSpec(display_name="Unbound Enum"))

    with pytest.raises(TypeError, match="not bound"):
        UISelectField(spec=ChoiceFieldSpec(display_name="Unbound Choice", choices=()))

    with pytest.raises(TypeError, match="only be provided for ChoiceFieldSpec"):
        UISelectField(
            spec=EnumFieldSpec(display_name="Mode", enum_type=_SampleMode),
            choices=(FieldChoice("A", "a"),),
        )

    num_field = UINumberField(spec=IntFieldSpec(display_name="Port", min=1, max=10))
    with pytest.raises(TypeError, match="Port must be an int"):
        num_field.value = True
    with pytest.raises(ValueError, match="Port must be <= 10"):
        num_field.value = 99

    enum_select = UISelectField(
        spec=EnumFieldSpec(display_name="Mode", enum_type=_SampleMode)
    )
    with pytest.raises(TypeError, match="not a ChoiceFieldSpec"):
        enum_select.set_choices(())


async def test_ui_value_field_choices_custom_values_and_refresh() -> None:
    """ChoiceFieldSpec-backed UIValueField supports dynamic refresh and allow_custom."""
    ports = [FieldChoice("USB 0", "/dev/ttyUSB0"), FieldChoice("USB 1", "/dev/ttyUSB1")]

    async def list_ports() -> tuple[FieldChoice[str], ...]:
        return tuple(ports)

    strict_spec = ChoiceFieldSpec(
        display_name="Port", choices=list_ports, value_type=str, allow_custom=False
    )
    field = UISelectField(spec=strict_spec, auto_register=True)
    assert field.value is None
    assert field.selected_option_id is None
    assert field.element_to_message().select.HasField("selected") is False

    await field.refresh_choices()
    field.value = "/dev/ttyUSB0"
    assert field.selected_option_id == 0
    assert field.element_to_message().select.HasField("selected") is True

    with pytest.raises(ValueError, match="not a valid choice"):
        field.value = "/dev/ttyACM9"

    # Bad set_choices does not clobber existing options
    before_opts = dict(field.get_options())
    with pytest.raises(TypeError, match="FieldChoice instances"):
        field.set_choices(["not-a-choice"])
    with pytest.raises(ValueError, match="Duplicate choice value"):
        field.set_choices(
            [FieldChoice("A", "/dev/ttyUSB0"), FieldChoice("B", "/dev/ttyUSB0")]
        )
    assert dict(field.get_options()) == before_opts

    # Removing selected choice during refresh resets value to None and publishes once
    ports[:] = [FieldChoice("USB 1", "/dev/ttyUSB1")]
    published, task = await _collect_events(1)
    try:
        await field.refresh_choices()
        await field.refresh_choices()  # identical refresh is a no-op
        await asyncio.wait_for(task, timeout=1.0)
    finally:
        if not task.done():
            task.cancel()

    assert len(published) == 1
    assert field.value is None
    assert [lbl for lbl, _ in field.get_options().values()] == ["USB 1"]

    # allow_custom preserves custom values outside options and serializes option_values
    custom_spec = ChoiceFieldSpec(
        display_name="Custom Port",
        choices=(FieldChoice("USB 0", "/dev/ttyUSB0"),),
        value_type=str,
        allow_custom=True,
    )
    custom_field = UISelectField(spec=custom_spec, default="/dev/ttyACM9")
    custom_msg = custom_field.element_to_message().select
    assert custom_msg.allow_custom is True
    assert custom_msg.HasField("selected") is False
    assert custom_msg.custom_value == "/dev/ttyACM9"
    assert dict(custom_msg.option_values) == {0: "/dev/ttyUSB0"}

    custom_field.value = "/dev/ttyUSB0"
    matched_msg = custom_field.element_to_message().select
    assert matched_msg.HasField("selected") is True
    assert matched_msg.selected == 0
    assert matched_msg.HasField("custom_value") is False


async def test_ui_value_field_auto_publish_and_quiet_set_value() -> None:
    """Server mutations publish UIElementUpdate unless publish=False or unchanged."""
    field = UITextField(
        spec=StrFieldSpec(display_name="Name"), default="alpha", auto_register=True
    )

    published, task = await _collect_events(1)
    try:
        field.set_value("beta", publish=False)
        assert field.value == "beta"

        field.value = "beta"  # unchanged -> no publish
        field.value = "gamma"
        await asyncio.wait_for(task, timeout=1.0)
    finally:
        if not task.done():
            task.cancel()

    assert len(published) == 1
    assert isinstance(published[0], server_evts.UIElementUpdate)
    assert published[0].ui_element is field
    assert field.value == "gamma"


async def test_ui_value_field_apply_update_callbacks_rollback_and_clamping() -> None:
    """apply_update validates, awaits on_change, rolls back on error, keeps clamping."""
    seen: list[object] = []
    should_reject = False

    async def on_change(val: object) -> None:
        seen.append(val)
        if should_reject:
            msg = "hardware busy"
            raise RuntimeError(msg)

    field = UINumberField(
        spec=IntFieldSpec(display_name="Gain", min=0, max=100),
        default=10,
        on_change=on_change,
        auto_register=True,
    )

    # Validation failure never invokes on_change
    with pytest.raises(ValueError, match="Gain must be <= 100"):
        await field.apply_update(200)
    assert seen == []
    assert field.value == 10

    # Rejected callback leaves state unchanged
    should_reject = True
    with pytest.raises(RuntimeError, match="hardware busy"):
        await field.apply_update(20)
    assert seen == [20]
    assert field.value == 10

    # Accepted callback commits and publishes UIElementUpdate
    should_reject = False
    published, task = await _collect_events(1)
    try:
        assert await field.apply_update(30) == 30
        assert field.value == 30
        assert await field.apply_update(30) == 30  # no-op
        await asyncio.wait_for(task, timeout=1.0)
    finally:
        if not task.done():
            task.cancel()

    assert len(published) == 1
    assert seen == [20, 30]

    # Disabled field rejects apply_update
    field.set_disabled(True)
    with pytest.raises(ValueError, match="Gain is disabled"):
        await field.apply_update(40)
    assert field.value == 30

    # Clamping inside on_change is preserved
    clamped_field: UINumberField

    def clamp_cb(val: int) -> None:
        if val > 50:
            clamped_field.set_value(50)

    clamped_field = UINumberField(
        spec=IntFieldSpec(display_name="Power", min=0, max=100),
        default=10,
        on_change=clamp_cb,
        auto_register=True,
    )
    assert await clamped_field.apply_update(80) == 50
    assert clamped_field.value == 50

    # Callback clearing the value to None is preserved instead of returning proposed val
    reset_select: UISelectField

    def reset_cb(_val: str) -> None:
        reset_select.set_choices((), publish=False)

    reset_select = UISelectField(
        spec=ChoiceFieldSpec(
            display_name="Slot",
            choices=(FieldChoice("One", "1"), FieldChoice("Two", "2")),
            value_type=str,
        ),
        default="1",
        on_change=reset_cb,
        auto_register=True,
    )
    assert await reset_select.apply_update("2") is None
    assert reset_select.value is None


async def test_ui_value_field_apply_update_preserves_explicit_previous_reset() -> None:
    """apply_update does not overwrite when on_change explicitly resets to previous."""
    rejected_field: UINumberField

    def reject_to_previous(_val: int) -> None:
        rejected_field.set_value(10)

    rejected_field = UINumberField(
        spec=IntFieldSpec(display_name="Threshold", min=0, max=100),
        default=10,
        on_change=reject_to_previous,
        auto_register=True,
    )

    published, task = await _collect_events(1)
    try:
        result = await rejected_field.apply_update(25)
        assert result == 10
        assert rejected_field.value == 10
        assert not task.done()
    finally:
        if not task.done():
            task.cancel()
        assert published == []

    # Same behavior for async on_change calling set_value(previous, publish=False)
    async_rejected: UISelectField

    async def async_reject(_val: _SampleMode) -> None:
        async_rejected.set_value(_SampleMode.MANUAL, publish=False)

    async_rejected = UISelectField(
        spec=EnumFieldSpec(display_name="Mode", enum_type=_SampleMode),
        default=_SampleMode.MANUAL,
        on_change=async_reject,
        auto_register=True,
    )

    assert await async_rejected.apply_update(_SampleMode.AUTO) is _SampleMode.MANUAL
    assert async_rejected.value is _SampleMode.MANUAL


async def test_ui_select_apply_option_id_and_button_trigger() -> None:
    """apply_option_id and UIButtonField.trigger support sync/async and validate."""
    selected: list[object] = []
    select = UISelectField(
        spec=ChoiceFieldSpec(
            display_name="Band",
            choices=(FieldChoice("Raceband", "R"), FieldChoice("Fatshark", "F")),
            value_type=str,
        ),
        on_change=selected.append,
        auto_register=True,
    )

    assert await select.apply_option_id(1) == "F"
    assert select.value == "F"
    assert selected == ["F"]

    with pytest.raises(TypeError, match="Option ID must be an int"):
        await select.apply_option_id(True)
    with pytest.raises(ValueError, match="not valid"):
        await select.apply_option_id(99)

    enum_select = UISelectField(
        spec=EnumFieldSpec(display_name="Mode", enum_type=_SampleMode)
    )
    with pytest.raises(TypeError, match="not a ChoiceFieldSpec"):
        await enum_select.refresh_choices()

    clicks: list[str] = []

    async def async_click() -> None:
        clicks.append("async")

    sync_btn = UIButtonField("Sync", lambda: clicks.append("sync"), auto_register=True)
    async_btn = UIButtonField(
        "Async",
        async_click,
        description="Triggers calibration",
        auto_register=True,
    )

    await sync_btn.trigger()
    await async_btn.trigger()
    assert clicks == ["sync", "async"]

    async_btn.set_text("Async Updated")
    async_btn.set_text("Async Updated")  # no-op
    assert async_btn.element_to_message().text == "Async Updated"
    assert async_btn.element_to_message().description == "Triggers calibration"

    async_btn.set_disabled(True)
    with pytest.raises(ValueError, match="disabled"):
        await async_btn.trigger()


def test_ui_element_tree_page_mapping_warnings_and_unmap(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """UIElementTree warns only for unregistered pages and supports unmapping."""
    page = UIPage("controls", auto_register=True)
    tree = UIElementTree(label="Timer 1", auto_register=True)

    with caplog.at_level(logging.WARNING):
        tree.map_to_page(page)
    assert "unregistered UIPage" not in caplog.text

    with caplog.at_level(logging.WARNING):
        tree.map_to_page("unknown-page")
    assert "unregistered UIPage" in caplog.text

    second_tree = UIElementTree(label="Timer 2", auto_register=True)
    second_tree.map_to_page("unknown-page", publish=False)
    tree.unmap_from_page("unknown-page", publish=False)
    assert ctx.ui_registry.page_mappings["unknown-page"] == (second_tree,)
    second_tree.unmap_from_page("unknown-page")
    with pytest.raises(ValueError, match="not mapped"):
        tree.unmap_from_page("unknown-page")

    with pytest.raises(ValueError, match="already mapped"):
        tree.map_to_page(page)

    tree.unregister()
    with _with_permissions(set()):
        assert "controls" not in ctx.ui_registry.mappings_to_message().mapping
    with pytest.raises(RuntimeError, match="not registered"):
        tree.unregister()


async def test_ui_element_tree_updates_labels_and_detachment() -> None:
    """UIElementTree publishes child/label updates and detaches cleanly."""
    parent_tree = UIElementTree(label="Timer 1", auto_register=True)
    child_tree = UIElementTree(label="Node 1", auto_register=True)
    field_a = UITextField(
        spec=StrFieldSpec(display_name="Port"), default="/dev/tty0", auto_register=True
    )
    shared_md = UIMarkdownField("Shared info", auto_register=True)

    published, task = await _collect_events(4)
    try:
        parent_tree.add_element(child_tree)
        child_tree.add_element(field_a)
        parent_tree.add_element(shared_md)
        parent_tree.remove_element(shared_md)
        await asyncio.wait_for(task, timeout=1.0)
    finally:
        if not task.done():
            task.cancel()

    assert len(published) == 4
    with _with_permissions(set()):
        assert parent_tree.element_to_message().label == "Timer 1"
        assert child_tree.element_to_message().label == "Node 1"
    assert list(parent_tree) == [child_tree]

    parent_tree.set_label("Timer Primary")
    parent_tree.set_label("Timer Primary")  # no-op
    assert parent_tree.label == "Timer Primary"
    parent_tree.set_label(None, publish=False)
    assert parent_tree.label is None

    detach_events, detach_task = await _collect_events(1)
    try:
        child_tree.unregister(recursive=True)
        await asyncio.wait_for(detach_task, timeout=1.0)
    finally:
        if not detach_task.done():
            detach_task.cancel()

    assert child_tree.registered is False
    assert field_a.registered is False
    assert child_tree not in parent_tree
    assert isinstance(detach_events[0], server_evts.UIElementUpdate)
    assert detach_events[0].ui_element is parent_tree

    parent_tree.add_element(shared_md, publish=False)
    parent_tree.unregister()
    assert parent_tree.registered is False
    assert shared_md.registered is True


def test_ui_element_tree_warnings_and_permission_filtered_mappings(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unregistered tree warnings and permission-filtered mappings work cleanly."""
    unreg_tree = UIElementTree()
    unreg_leaf = UITextField(spec=StrFieldSpec(display_name="Unreg"))
    with caplog.at_level(logging.WARNING):
        unreg_tree.add_element(unreg_leaf)
        unreg_tree.map_to_page("admin")
    assert "unregistered UIElementTree" in caplog.text
    assert "unregistered element" in caplog.text

    gated_tree = UIElementTree(
        permission=SystemDefaultPerms.READ_PILOTS, auto_register=True
    )
    gated_tree.map_to_page("secret-page")
    public_tree = UIElementTree(auto_register=True)
    public_leaf = UITextField(spec=StrFieldSpec(display_name="Public"))
    gated_leaf = UITextField(
        spec=StrFieldSpec(display_name="Restricted"),
        permission=SystemDefaultPerms.READ_PILOTS,
    )
    public_tree.add_element(public_leaf, publish=False)
    public_tree.add_element(gated_leaf, publish=False)
    public_tree.map_to_page("public-page")

    # Without user_permissions_ctx set, context lookups fail loudly
    with pytest.raises(LookupError):
        ctx.ui_registry.mappings_to_message()
    with pytest.raises(LookupError):
        public_tree.element_to_message()

    with _with_permissions(set()):
        assert "secret-page" not in ctx.ui_registry.mappings_to_message().mapping
        assert [e.element_id for e in public_tree.element_to_message().elements] == [
            public_leaf.uid
        ]
    with _with_permissions({SystemDefaultPerms.READ_PILOTS}):
        assert list(
            ctx.ui_registry.mappings_to_message().mapping["secret-page"].element_ids
        ) == [gated_tree.uid]
        assert [e.element_id for e in public_tree.element_to_message().elements] == [
            public_leaf.uid,
            gated_leaf.uid,
        ]


@pytest.mark.parametrize(
    ("permissions", "expected_texts"),
    [
        pytest.param(set(), [], id="without-permission"),
        pytest.param(
            {SystemDefaultPerms.READ_PILOTS},
            ["**hello**"],
            id="with-permission",
        ),
    ],
)
def test_ui_markdown_fields_to_message_filters_by_permission(
    permissions: set[str], expected_texts: list[str]
) -> None:
    """markdown_fields_to_message filters fields by active user permissions."""
    markdown = UIMarkdownField(
        text="**hello**",
        permission=SystemDefaultPerms.READ_PILOTS,
        auto_register=True,
    )

    with _with_permissions(permissions):
        md_msg = ctx.ui_registry.markdown_fields_to_message()

    assert [f.text for f in md_msg.fields] == expected_texts
    if expected_texts:
        assert md_msg.fields[0].element_id == markdown.uid
        assert md_msg.fields[0].visible is True


async def test_ui_tree_recursive_unregister_preserves_shared_children() -> None:
    """recursive=True prunes only orphaned children; shared ones stay intact."""
    tree_a = UIElementTree(label="A", auto_register=True)
    tree_b = UIElementTree(label="B", auto_register=True)
    exclusive = UITextField(
        spec=StrFieldSpec(display_name="Exclusive"), auto_register=True
    )
    shared_leaf = UITextField(
        spec=StrFieldSpec(display_name="Shared Leaf"), auto_register=True
    )
    shared_sub = UIElementTree(label="Shared Sub", auto_register=True)
    sub_leaf = UITextField(
        spec=StrFieldSpec(display_name="Sub Leaf"), auto_register=True
    )

    shared_sub.add_element(sub_leaf, publish=False)
    tree_a.add_element(exclusive, publish=False)
    tree_a.add_element(shared_leaf, publish=False)
    tree_a.add_element(shared_sub, publish=False)
    tree_b.add_element(shared_leaf, publish=False)
    tree_b.add_element(shared_sub, publish=False)

    published, task = await _collect_events(4)
    try:
        tree_a.unregister(recursive=True)
        assert tree_a.registered is False
        assert exclusive.registered is False
        assert shared_leaf.registered is True
        assert shared_sub.registered is True
        assert sub_leaf.registered is True
        assert shared_leaf in tree_b
        assert shared_sub in tree_b

        sentinel = UIMarkdownField("ok", auto_register=True)
        sentinel.set_text("done")
        await asyncio.wait_for(task, timeout=1.0)
    finally:
        if not task.done():
            task.cancel()

    assert len(published) == 4
    removed_elements = [
        evt.ui_element
        for evt in published
        if isinstance(evt, server_evts.UIElementUpdate) and evt.removed
    ]
    assert removed_elements == [tree_a, exclusive]
    updated_elements = [
        evt.ui_element
        for evt in published
        if isinstance(evt, server_evts.UIElementUpdate) and not evt.removed
    ]
    assert updated_elements == [sentinel, sentinel]

    tree_b.unregister(recursive=True)
    assert tree_b.registered is False
    assert shared_leaf.registered is False
    assert shared_sub.registered is False
    assert sub_leaf.registered is False


async def test_ui_tree_recursive_unregister_force_removes_shared_and_mapped() -> None:
    """force=True unregisters shared children and page-mapped subtrees."""
    page = UIPage("shared-page", auto_register=True)
    tree_a = UIElementTree(label="A", auto_register=True)
    tree_b = UIElementTree(label="B", auto_register=True)
    shared_leaf = UITextField(
        spec=StrFieldSpec(display_name="Shared"), auto_register=True
    )
    mapped_sub = UIElementTree(label="Mapped Sub", auto_register=True)
    mapped_leaf = UITextField(
        spec=StrFieldSpec(display_name="Mapped Leaf"), auto_register=True
    )

    mapped_sub.add_element(mapped_leaf, publish=False)
    mapped_sub.map_to_page(page)
    tree_a.add_element(shared_leaf, publish=False)
    tree_a.add_element(mapped_sub, publish=False)
    tree_b.add_element(shared_leaf, publish=False)

    tree_a.unregister(recursive=True)
    assert shared_leaf.registered is True
    assert mapped_sub.registered is True
    assert mapped_leaf.registered is True
    with _with_permissions(set()):
        assert "shared-page" in ctx.ui_registry.mappings_to_message().mapping

    tree_c = UIElementTree(label="C", auto_register=True)
    tree_c.add_element(shared_leaf, publish=False)
    tree_c.add_element(mapped_sub, publish=False)

    published, task = await _collect_events(6)
    try:
        tree_c.unregister(recursive=True, force=True)
        await asyncio.wait_for(task, timeout=1.0)
    finally:
        if not task.done():
            task.cancel()

    assert shared_leaf.registered is False
    assert mapped_sub.registered is False
    assert mapped_leaf.registered is False
    assert shared_leaf not in tree_b
    with _with_permissions(set()):
        assert "shared-page" not in ctx.ui_registry.mappings_to_message().mapping
    assert any(
        isinstance(evt, server_evts.UIElementUpdate)
        and evt.ui_element is tree_b
        and not evt.removed
        for evt in published
    )
    assert any(
        isinstance(evt, server_evts.UIETreeMappingUpdate)
        and evt.page_name == "shared-page"
        and evt.trees == ()
        for evt in published
    )


def test_ui_tree_recursive_unregister_handles_diamonds_duplicates_and_cycles() -> None:
    """Orphan-aware recursive unregister handles diamonds, duplicates, and cycles."""
    root = UIElementTree(label="Root", auto_register=True)
    sub_1 = UIElementTree(label="Sub 1", auto_register=True)
    sub_2 = UIElementTree(label="Sub 2", auto_register=True)
    diamond_leaf = UITextField(
        spec=StrFieldSpec(display_name="Diamond Leaf"), auto_register=True
    )
    sub_1.add_element(diamond_leaf, publish=False)
    sub_2.add_element(diamond_leaf, publish=False)
    root.add_element(sub_1, publish=False)
    root.add_element(sub_2, publish=False)
    root.add_element(sub_1, publish=False)

    root.unregister(recursive=True)
    assert root.registered is False
    assert sub_1.registered is False
    assert sub_2.registered is False
    assert diamond_leaf.registered is False

    root2 = UIElementTree(label="Root 2", auto_register=True)
    ext = UIElementTree(label="External", auto_register=True)
    sub_a = UIElementTree(label="Sub A", auto_register=True)
    sub_b = UIElementTree(label="Sub B", auto_register=True)
    kept_leaf = UITextField(
        spec=StrFieldSpec(display_name="Kept Leaf"), auto_register=True
    )
    sub_a.add_element(kept_leaf, publish=False)
    sub_b.add_element(kept_leaf, publish=False)
    ext.add_element(kept_leaf, publish=False)
    root2.add_element(sub_a, publish=False)
    root2.add_element(sub_b, publish=False)

    root2.unregister(recursive=True)
    assert sub_a.registered is False
    assert sub_b.registered is False
    assert kept_leaf.registered is True
    assert kept_leaf in ext

    cyc_a = UIElementTree(label="Cycle A", auto_register=True)
    cyc_b = UIElementTree(label="Cycle B", auto_register=True)
    cyc_a.add_element(cyc_b, publish=False)
    cyc_b.add_element(cyc_a, publish=False)

    cyc_a.unregister(recursive=True)
    assert cyc_a.registered is False
    assert cyc_b.registered is False


@pytest.mark.parametrize(
    ("element_factory", "expected_type", "expected_oneof"),
    [
        pytest.param(
            lambda: UIElementTree(label="Section", auto_register=True),
            UIElementType.ELEMENT_TYPE_ETREE,
            "etree",
            id="etree",
        ),
        pytest.param(
            lambda: UIMarkdownField("hello", auto_register=True),
            UIElementType.ELEMENT_TYPE_MARKDOWN,
            "markdown",
            id="markdown",
        ),
        pytest.param(
            lambda: UIButtonField("Go", lambda: None, auto_register=True),
            UIElementType.ELEMENT_TYPE_BUTTON,
            "button",
            id="button",
        ),
        pytest.param(
            lambda: UITextField(
                spec=StrFieldSpec(display_name="Name"),
                default="Alpha",
                auto_register=True,
            ),
            UIElementType.ELEMENT_TYPE_VALUE,
            "value",
            id="value",
        ),
    ],
)
def test_ui_element_update_serializes_to_websocket_event(
    element_factory: Any,
    expected_type: UIElementType,
    expected_oneof: str,
) -> None:
    """UIElementUpdate encodes uuid, element_type, and oneof payload on the wire."""
    elem = element_factory()
    evt = server_evts.UIElementUpdate(ui_element=elem)
    with _with_permissions(set()):
        wire = WebsocketEvent.FromString(evt.serialize_message())

    assert wire.event_id == EventID.EVENT_UI_ELEMENT_UPDATE
    assert wire.uuid == evt.uuid.bytes
    assert wire.ui_element_update.element_type == expected_type
    assert wire.ui_element_update.element_id == elem.uid
    assert wire.ui_element_update.WhichOneof("field") == expected_oneof


async def test_ui_element_register_and_unregister_publish_controls() -> None:
    """register(publish=False) suppresses publish; unregister emits removed=True."""
    published, task = await _collect_events(3)
    try:
        quiet = UIMarkdownField("quiet")
        quiet.register(publish=False)
        loud = UIMarkdownField("loud")
        loud.register()
        quiet.unregister()
        loud.unregister()
        await asyncio.wait_for(task, timeout=1.0)
    finally:
        if not task.done():
            task.cancel()

    assert len(published) == 3
    assert isinstance(published[0], server_evts.UIElementUpdate)
    assert published[0].ui_element is loud
    assert published[0].removed is False
    assert isinstance(published[1], server_evts.UIElementUpdate)
    assert published[1].ui_element is quiet
    assert published[1].removed is True
    assert isinstance(published[2], server_evts.UIElementUpdate)
    assert published[2].ui_element is loud
    assert published[2].removed is True

    removed_wire = WebsocketEvent.FromString(published[2].message_dump_protobuf())
    assert removed_wire.ui_element_update.WhichOneof("field") == "removed"
    assert removed_wire.ui_element_update.removed is True


def test_ui_element_update_and_mapping_update_enforce_per_subscriber_rbac() -> None:
    """Tree and mapping events filter per subscriber without cross-cache leakage."""
    restricted = UITextField(
        spec=StrFieldSpec(display_name="Secret"),
        permission=SystemDefaultPerms.WRITE_TIMERS,
        auto_register=True,
    )
    public = UITextField(spec=StrFieldSpec(display_name="Public"), auto_register=True)
    tree = UIElementTree(label="Panel", auto_register=True)
    tree.add_element(public, publish=False)
    tree.add_element(restricted, publish=False)

    restricted_evt = server_evts.UIElementUpdate(ui_element=restricted)
    assert restricted.is_authorized(set()) is False
    assert restricted.is_authorized({SystemDefaultPerms.WRITE_TIMERS}) is True
    assert public.is_authorized(set()) is True
    with pytest.raises(LookupError):
        restricted.is_authorized()
    with _with_permissions(set()):
        assert restricted.is_authorized() is False
    with _with_permissions({SystemDefaultPerms.WRITE_TIMERS}):
        assert restricted.is_authorized() is True

    assert restricted_evt.is_authorized({SystemDefaultPerms.READ_WEBSOCKET}) is False
    assert (
        restricted_evt.is_authorized(
            {SystemDefaultPerms.READ_WEBSOCKET, SystemDefaultPerms.WRITE_TIMERS}
        )
        is True
    )

    tree_evt = server_evts.UIElementUpdate(ui_element=tree)
    with _with_permissions({SystemDefaultPerms.READ_WEBSOCKET}):
        wire_without = WebsocketEvent.FromString(tree_evt.message_dump_protobuf())
    with _with_permissions(
        {SystemDefaultPerms.READ_WEBSOCKET, SystemDefaultPerms.WRITE_TIMERS}
    ):
        wire_with = WebsocketEvent.FromString(tree_evt.message_dump_protobuf())

    assert [e.element_id for e in wire_without.ui_element_update.etree.elements] == [
        public.uid
    ]
    assert [e.element_id for e in wire_with.ui_element_update.etree.elements] == [
        public.uid,
        restricted.uid,
    ]

    gated_tree = UIElementTree(
        label="Gated",
        permission=SystemDefaultPerms.WRITE_TIMERS,
        auto_register=True,
    )
    mapping_evt = server_evts.UIETreeMappingUpdate(
        page_name="timers",
        trees=(tree, gated_tree),
    )
    with _with_permissions({SystemDefaultPerms.READ_WEBSOCKET}):
        map_without = WebsocketEvent.FromString(mapping_evt.message_dump_protobuf())
    with _with_permissions(
        {SystemDefaultPerms.READ_WEBSOCKET, SystemDefaultPerms.WRITE_TIMERS}
    ):
        map_with = WebsocketEvent.FromString(mapping_evt.message_dump_protobuf())

    assert map_without.event_id == EventID.EVENT_UI_MAPPING_UPDATE
    assert map_without.ui_mapping_update.page_name == "timers"
    assert list(map_without.ui_mapping_update.element_ids) == [tree.uid]
    assert list(map_with.ui_mapping_update.element_ids) == [tree.uid, gated_tree.uid]


async def test_apply_value_update_message_covers_all_types() -> None:
    """apply_value_update_message decodes and applies every field type."""
    text_f = UITextField(spec=StrFieldSpec(display_name="Name"))
    bool_f = UIBoolField(spec=BoolFieldSpec(display_name="Flag"))
    int_f = UINumberField(spec=IntFieldSpec(display_name="Count", min=0, max=10))
    float_f = UINumberField(spec=FloatFieldSpec(display_name="Gain", min=0.0, max=1.0))
    date_f = UITemporalField(spec=DateFieldSpec(display_name="Day"))
    time_f = UITemporalField(spec=TimeFieldSpec(display_name="Clock"))
    dt_f = UITemporalField(spec=DatetimeFieldSpec(display_name="When"))
    strict_sel = UISelectField(
        spec=ChoiceFieldSpec(
            display_name="Band",
            choices=(FieldChoice("R", "R"),),
            value_type=str,
        )
    )
    int_custom_sel = UISelectField(
        spec=ChoiceFieldSpec(
            display_name="Channel",
            choices=(FieldChoice("Ch1", 1),),
            value_type=int,
            allow_custom=True,
        )
    )
    float_custom_sel = UISelectField(
        spec=ChoiceFieldSpec(
            display_name="Freq",
            choices=(FieldChoice("5.8", 5.8),),
            value_type=float,
            allow_custom=True,
        )
    )
    str_custom_sel = UISelectField(
        spec=ChoiceFieldSpec(
            display_name="Port",
            choices=(FieldChoice("USB0", "/dev/ttyUSB0"),),
            value_type=str,
            allow_custom=True,
        )
    )

    assert (
        await apply_value_update_message(text_f, ui_pb2.UIValueUpdateRequest(text="hi"))
        == "hi"
    )
    assert (
        await apply_value_update_message(
            bool_f, ui_pb2.UIValueUpdateRequest(boolean=True)
        )
        is True
    )
    assert (
        await apply_value_update_message(int_f, ui_pb2.UIValueUpdateRequest(number=5.0))
        == 5
    )
    assert (
        await apply_value_update_message(
            float_f, ui_pb2.UIValueUpdateRequest(number=0.5)
        )
        == 0.5
    )

    day_ts = Timestamp()
    day_ts.FromDatetime(dt.datetime(2026, 7, 1, tzinfo=dt.UTC))
    assert await apply_value_update_message(
        date_f, ui_pb2.UIValueUpdateRequest(datetime=day_ts)
    ) == dt.date(2026, 7, 1)

    time_ts = Timestamp(seconds=3661, nanos=500_000_000)
    assert await apply_value_update_message(
        time_f, ui_pb2.UIValueUpdateRequest(datetime=time_ts)
    ) == dt.time(1, 1, 1, 500_000)

    dt_val = dt.datetime(2026, 7, 1, 12, 30, tzinfo=dt.UTC)
    dt_ts = Timestamp()
    dt_ts.FromDatetime(dt_val)
    assert (
        await apply_value_update_message(
            dt_f, ui_pb2.UIValueUpdateRequest(datetime=dt_ts)
        )
        == dt_val
    )

    assert (
        await apply_value_update_message(
            strict_sel, ui_pb2.UIValueUpdateRequest(option_id=0)
        )
        == "R"
    )
    assert (
        await apply_value_update_message(
            str_custom_sel, ui_pb2.UIValueUpdateRequest(custom_value="/dev/tty1")
        )
        == "/dev/tty1"
    )
    assert (
        await apply_value_update_message(
            int_custom_sel, ui_pb2.UIValueUpdateRequest(custom_value=" 42 ")
        )
        == 42
    )
    assert (
        await apply_value_update_message(
            float_custom_sel, ui_pb2.UIValueUpdateRequest(custom_value=" 5.65 ")
        )
        == 5.65
    )


async def test_apply_value_update_message_rejects_bad_payloads() -> None:
    """apply_value_update_message rejects empty, mismatched, or invalid payloads."""
    text_f = UITextField(spec=StrFieldSpec(display_name="Name"))
    bool_f = UIBoolField(spec=BoolFieldSpec(display_name="Flag"))
    int_f = UINumberField(spec=IntFieldSpec(display_name="Count", min=0, max=10))
    float_f = UINumberField(spec=FloatFieldSpec(display_name="Gain", min=0.0, max=1.0))
    date_f = UITemporalField(spec=DateFieldSpec(display_name="Day"))
    time_f = UITemporalField(spec=TimeFieldSpec(display_name="Clock"))
    dt_f = UITemporalField(spec=DatetimeFieldSpec(display_name="When"))
    strict_sel = UISelectField(
        spec=ChoiceFieldSpec(
            display_name="Band",
            choices=(FieldChoice("R", "R"),),
            value_type=str,
        )
    )
    int_custom_sel = UISelectField(
        spec=ChoiceFieldSpec(
            display_name="Channel",
            choices=(FieldChoice("Ch1", 1),),
            value_type=int,
            allow_custom=True,
        )
    )
    float_custom_sel = UISelectField(
        spec=ChoiceFieldSpec(
            display_name="Freq",
            choices=(FieldChoice("5.8", 5.8),),
            value_type=float,
            allow_custom=True,
        )
    )
    bool_custom_sel = UISelectField(
        spec=ChoiceFieldSpec(
            display_name="BoolChoice",
            choices=(),
            value_type=bool,
            allow_custom=True,
        )
    )

    with pytest.raises(ValueError, match="empty"):
        await apply_value_update_message(text_f, ui_pb2.UIValueUpdateRequest())

    for bad_target, payload in (
        (text_f, ui_pb2.UIValueUpdateRequest(boolean=True)),
        (bool_f, ui_pb2.UIValueUpdateRequest(text="x")),
        (int_f, ui_pb2.UIValueUpdateRequest(text="x")),
        (dt_f, ui_pb2.UIValueUpdateRequest(text="x")),
        (strict_sel, ui_pb2.UIValueUpdateRequest(text="x")),
        (bool_custom_sel, ui_pb2.UIValueUpdateRequest(custom_value="true")),
    ):
        with pytest.raises(TypeError):
            await apply_value_update_message(bad_target, payload)

    with pytest.raises(ValueError, match="finite"):
        await apply_value_update_message(
            float_f, ui_pb2.UIValueUpdateRequest(number=float("nan"))
        )
    with pytest.raises(ValueError, match="integer"):
        await apply_value_update_message(int_f, ui_pb2.UIValueUpdateRequest(number=1.5))
    with pytest.raises(ValueError, match="nanoseconds"):
        await apply_value_update_message(
            time_f,
            ui_pb2.UIValueUpdateRequest(
                datetime=Timestamp(seconds=0, nanos=1_000_000_000)
            ),
        )
    with pytest.raises(ValueError, match="out of range"):
        await apply_value_update_message(
            time_f,
            ui_pb2.UIValueUpdateRequest(datetime=Timestamp(seconds=86_400, nanos=0)),
        )
    with pytest.raises(ValueError, match="Invalid timestamp"):
        await apply_value_update_message(
            date_f,
            ui_pb2.UIValueUpdateRequest(
                datetime=Timestamp(seconds=999_999_999_999_999, nanos=0)
            ),
        )
    with pytest.raises(ValueError, match="does not allow custom values"):
        await apply_value_update_message(
            strict_sel, ui_pb2.UIValueUpdateRequest(custom_value="X")
        )
    with pytest.raises(ValueError, match="integer"):
        await apply_value_update_message(
            int_custom_sel, ui_pb2.UIValueUpdateRequest(custom_value="abc")
        )
    with pytest.raises(ValueError, match="finite number"):
        await apply_value_update_message(
            float_custom_sel, ui_pb2.UIValueUpdateRequest(custom_value="abc")
        )
    with pytest.raises(ValueError, match="finite number"):
        await apply_value_update_message(
            float_custom_sel, ui_pb2.UIValueUpdateRequest(custom_value="inf")
        )


def test_ui_registry_snapshots_lookups_and_clear() -> None:
    """UIRegistry exposes typed views, lookups, serialized snapshots, and clear()."""
    page = UIPage(
        "dashboard", permission=SystemDefaultPerms.READ_PILOTS, auto_register=True
    )
    tree = UIElementTree(label="Panel", auto_register=True)
    md = UIMarkdownField("Notes", auto_register=True)
    btn = UIButtonField(
        "Run",
        lambda: None,
        permission=SystemDefaultPerms.READ_PILOTS,
        auto_register=True,
    )
    val = UITextField(
        spec=StrFieldSpec(display_name="Name"), default="alpha", auto_register=True
    )
    tree.add_element(md, publish=False)
    tree.add_element(btn, publish=False)
    tree.add_element(val, publish=False)
    tree.map_to_page(page, publish=False)

    assert ctx.ui_registry.get_tree(tree.uid) is tree
    assert ctx.ui_registry.get_markdown_field(md.uid) is md
    assert ctx.ui_registry.get_button_field(btn.uid) is btn
    assert ctx.ui_registry.get_value_field(val.uid) is val
    assert ctx.ui_registry.get_element(tree.uid) is tree
    assert ctx.ui_registry.get_element(md.uid) is md

    assert dict(ctx.ui_registry.trees) == {tree.uid: tree}
    assert dict(ctx.ui_registry.markdown_fields) == {md.uid: md}
    assert dict(ctx.ui_registry.button_fields) == {btn.uid: btn}
    assert dict(ctx.ui_registry.value_fields) == {val.uid: val}
    assert ctx.ui_registry.pages == (page,)
    assert dict(ctx.ui_registry.page_mappings) == {"dashboard": (tree,)}

    with _with_permissions(set()):
        assert [e.element_id for e in ctx.ui_registry.etrees_to_message().etrees] == [
            tree.uid
        ]
        assert list(ctx.ui_registry.button_fields_to_message().fields) == []
        assert [
            f.element_id for f in ctx.ui_registry.value_fields_to_message().fields
        ] == [val.uid]
        all_without = ctx.ui_registry.all_elements_to_message()
        assert [p.name for p in ctx.ui_registry.pages_to_message().pages] == []
        assert list(all_without.buttons.fields) == []
        assert [f.element_id for f in all_without.markdown.fields] == [md.uid]

    with _with_permissions({SystemDefaultPerms.READ_PILOTS}):
        all_with = ctx.ui_registry.all_elements_to_message()
        assert [b.element_id for b in all_with.buttons.fields] == [btn.uid]
        assert list(all_with.mappings.mapping["dashboard"].element_ids) == [tree.uid]

    ctx.ui_registry.clear()
    assert dict(ctx.ui_registry.trees) == {}
    assert dict(ctx.ui_registry.markdown_fields) == {}
    assert dict(ctx.ui_registry.button_fields) == {}
    assert dict(ctx.ui_registry.value_fields) == {}
    assert ctx.ui_registry.pages == ()
    assert dict(ctx.ui_registry.page_mappings) == {}
    assert ctx.ui_registry.is_page_name_registered("dashboard") is False
    assert ctx.ui_registry.is_page_name_registered("timers") is True


def test_ui_registry_rejects_unsupported_element_type() -> None:
    """UIRegistry raises TypeError for UIElement subclasses with unknown type ID."""

    class _UnknownElement(UIElement[ui_pb2.UIMarkdownField]):
        element_type_id = UIElementType.ELEMENT_TYPE_UNKNOWN

        @override
        def element_to_message(self) -> ui_pb2.UIMarkdownField:
            return ui_pb2.UIMarkdownField(element_id=self.uid, visible=True, text="")

        @override
        def to_element_update_message(self) -> ui_pb2.UIElementUpdate:
            return ui_pb2.UIElementUpdate(
                element_type=self.element_type_id, element_id=self.uid
            )

    unknown = _UnknownElement()
    with pytest.raises(TypeError, match="Unsupported UIElement type"):
        ctx.ui_registry.register_element(unknown)
