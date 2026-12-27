"""Tests for UIPage and UIElement registration, validation, and permission filtering."""

import asyncio
import datetime as dt
from contextlib import contextmanager
from typing import TYPE_CHECKING

import pytest
from pulsarity._core import ctx
from pulsarity._core.database.permission import SystemDefaultPerms
from pulsarity._core.events import server as server_evts
from pulsarity._core.user_interface.elements import (
    UIButtonField,
    UICheckboxValueField,
    UIDatetimeValueField,
    UIDateValueField,
    UIETree,
    UIMarkdownField,
    UINumberValueField,
    UIRangeValueField,
    UISelectValueField,
    UITextValueField,
    UITimeValueField,
)
from pulsarity._core.user_interface.pages import UIPage

if TYPE_CHECKING:
    from collections.abc import Generator


@contextmanager
def _with_permissions(perms: set[str]) -> Generator[None]:
    """Temporarily set the active user permissions contextvar."""
    token = ctx.user_permissions_ctx.set(perms)
    try:
        yield
    finally:
        ctx.user_permissions_ctx.reset(token)


def test_ui_page_rejects_missing_parent() -> None:
    """Creating a UIPage with an unregistered parent name raises RuntimeError."""
    with pytest.raises(RuntimeError, match="does not exist"):
        UIPage("child", parent="missing-parent")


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


def test_ui_page_register_unregister_and_reregister() -> None:
    """UIPage transitions cleanly between unregistered and registered states."""
    page = UIPage("settings")
    assert page.registered is False
    assert UIPage.is_name_registered(page) is False

    page.register()
    assert page.registered is True
    assert UIPage.is_name_registered("settings") is True
    assert UIPage.is_name_registered(page) is True

    page.unregister()
    assert page.registered is False
    assert UIPage.is_name_registered("settings") is False

    with pytest.raises(RuntimeError, match="not registered"):
        page.unregister()

    # Name can be re-registered after unregistration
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
def test_ui_page_store_to_message_filters_by_permission(
    permissions: set[str], expected_pages: list[str]
) -> None:
    """UIPage.store_to_message omits pages whose permission is not held."""
    parent = UIPage(
        "settings", permission=SystemDefaultPerms.READ_PILOTS, auto_register=True
    )
    UIPage("advanced", parent=parent, auto_register=True)

    with _with_permissions(permissions):
        msg = UIPage.store_to_message()

    assert [p.name for p in msg.pages] == expected_pages


async def test_ui_element_visibility_toggles_and_publishes_update_event() -> None:
    """Toggling element visibility updates state and publishes UIElementUpdate."""
    markdown = UIMarkdownField(text="**hello**", auto_register=True)
    assert markdown.registered is True
    assert markdown.visible is True

    published: list[server_evts.ServerEventData] = []

    async def _collect() -> None:
        async for evt in ctx.event_broker.subscribe():
            published.append(evt)
            if len(published) == 2:
                break

    task = asyncio.create_task(_collect(), eager_start=True)
    try:
        markdown.set_invsible()
        assert markdown.visible is False

        markdown.set_visible()
        assert markdown.visible is True

        await asyncio.wait_for(task, timeout=1.0)
    finally:
        if not task.done():
            task.cancel()

    assert len(published) == 2
    assert isinstance(published[0], server_evts.UIElementUpdate)
    assert published[0].ui_element is markdown
    assert isinstance(published[1], server_evts.UIElementUpdate)
    assert published[1].ui_element is markdown


@pytest.mark.parametrize(
    ("min_val", "max_val", "step", "value", "should_pass"),
    [
        pytest.param(0, 10, None, 0, True, id="at-min-boundary"),
        pytest.param(0, 10, None, 10, True, id="at-max-boundary"),
        pytest.param(0, 10, None, -1, False, id="below-min"),
        pytest.param(0, 10, None, 11, False, id="above-max"),
        pytest.param(0, 10, 2, 4, True, id="valid-step"),
        pytest.param(0, 10, 2, 3, False, id="invalid-step"),
    ],
)
def test_ui_number_field_bounds_and_step_validation(
    min_val: float | None,
    max_val: float | None,
    step: float | None,
    value: float,
    should_pass: bool,
) -> None:
    """UINumberValueField enforces min, max, and step constraints."""
    if should_pass:
        num = UINumberValueField(default=value, min=min_val, max=max_val, step=step)
        assert num.value == value
    else:
        with pytest.raises(ValueError, match="Value outside of set parameters"):
            UINumberValueField(default=value, min=min_val, max=max_val, step=step)


def test_ui_select_field_options_registration_and_removal() -> None:
    """UISelectValueField validates defaults and manages registered options."""
    select: UISelectValueField[str] = UISelectValueField(auto_register=True)
    assert select.value is None

    with pytest.raises(ValueError, match="selection is None"):
        _ = select.selected_value
    with pytest.raises(ValueError, match="Value not a valid option"):
        UISelectValueField(default=0)

    opt_a = select.register_option("Alpha", "a")
    opt_b = select.register_option("Beta", "b")
    msg = select.element_to_message()
    assert dict(msg.select.mapping) == {opt_a: "Alpha", opt_b: "Beta"}

    select.remove_option(opt_a)
    msg_after = select.element_to_message()
    assert dict(msg_after.select.mapping) == {opt_b: "Beta"}

    select.remove_option(opt_b)
    assert dict(select.element_to_message().select.mapping) == {}
    assert select.value is None


def test_ui_value_fields_serialize_to_protobuf() -> None:
    """Typed UI value fields populate their expected protobuf representations."""
    text_field = UITextValueField(default="initial", description="desc")
    num_field = UINumberValueField(default=5, min=0, max=10, step=1)
    range_field = UIRangeValueField(default=50)
    checkbox_field = UICheckboxValueField(default=True)
    dt_val = dt.datetime(2026, 6, 15, 12, 30, 0, tzinfo=dt.UTC)
    dt_field = UIDatetimeValueField(default=dt_val)
    date_field = UIDateValueField(default=dt.date(2026, 6, 15))
    time_field = UITimeValueField(default=dt.time(1, 2, 3))
    button = UIButtonField(text="Go", callback=lambda: None)

    assert text_field.element_to_message().text == "initial"
    assert num_field.element_to_message().number.value == 5
    assert range_field.element_to_message().number.value == 50
    assert checkbox_field.element_to_message().boolean is True
    assert dt_field.element_to_message().datetime.ToDatetime(tzinfo=dt.UTC) == dt_val
    assert date_field.element_to_message().datetime.ToDatetime(tzinfo=dt.UTC) == (
        dt.datetime(2026, 6, 15, tzinfo=dt.UTC)
    )
    assert time_field.element_to_message().datetime.seconds == 3723
    assert button.element_to_message().text == "Go"


def test_ui_etree_lifecycle_and_page_mapping() -> None:
    """UIETree maps to pages, rejects duplicate mappings, and unregisters cleanly."""
    page = UIPage("controls", auto_register=True)
    tree = UIETree(auto_register=True)
    assert tree.registered is True

    tree.map_to_page(page)
    with pytest.raises(ValueError, match="already mapped"):
        tree.map_to_page(page)

    tree.unregister()
    assert tree.registered is False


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
def test_ui_markdown_store_to_message_filters_by_permission(
    permissions: set[str], expected_texts: list[str]
) -> None:
    """UIMarkdownField.store_to_message filters fields by active user permissions."""
    markdown = UIMarkdownField(
        text="**hello**",
        permission=SystemDefaultPerms.READ_PILOTS,
        auto_register=True,
    )

    with _with_permissions(permissions):
        md_msg = UIMarkdownField.store_to_message()

    assert [f.text for f in md_msg.fields] == expected_texts
    if expected_texts:
        assert md_msg.fields[0].element_id == markdown.uid
        assert md_msg.fields[0].visible is True
