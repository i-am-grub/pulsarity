"""Tests for UIPage and UIElement registration, validation, and permission filtering."""

import pytest
from pulsarity._core import ctx
from pulsarity._core.database.permission import SystemDefaultPerms
from pulsarity._core.user_interface.elements import (
    UIButtonField,
    UIETree,
    UIMarkdownField,
    UINumberValueField,
    UISelectValueField,
    UITextValueField,
)
from pulsarity._core.user_interface.pages import UIPage


def test_ui_page_validation_registration_and_permissions() -> None:
    """Verify UIPage validation, parent lookup, duplicates, and permissions."""
    with pytest.raises(RuntimeError, match="does not exist"):
        UIPage("child", parent="missing-parent")

    with pytest.raises(ValueError, match="Invalid UI page name"):
        UIPage("bad page name!")

    page = UIPage("settings", permission=SystemDefaultPerms.READ_PILOTS)
    assert page.registered is False
    assert UIPage.is_name_registered(page) is False

    page.register()
    assert page.registered is True
    assert UIPage.is_name_registered("settings") is True
    assert UIPage.is_name_registered(page) is True

    child = UIPage("advanced", parent=page, auto_register=True)
    assert child.parent_name == "settings"

    with pytest.raises(RuntimeError, match="already registered"):
        page.register()

    with pytest.raises(ValueError, match="already been registered"):
        UIPage("SETTINGS").register()

    token = ctx.user_permissions_ctx.set(set())
    try:
        unprivileged = UIPage.store_to_message()
        assert [p.name for p in unprivileged.pages] == ["advanced"]
    finally:
        ctx.user_permissions_ctx.reset(token)

    token = ctx.user_permissions_ctx.set({SystemDefaultPerms.READ_PILOTS})
    try:
        privileged = UIPage.store_to_message()
        assert [p.name for p in privileged.pages] == ["settings", "advanced"]
    finally:
        ctx.user_permissions_ctx.reset(token)

    page.unregister()
    assert page.registered is False

    with pytest.raises(RuntimeError, match="not registered"):
        page.unregister()


def test_ui_elements_visibility_updates_and_tree_lifecycle() -> None:
    """Verify UI elements handle registration, visibility, and permission filtering."""
    markdown = UIMarkdownField(
        text="**hello**",
        permission=SystemDefaultPerms.READ_PILOTS,
        auto_register=True,
    )
    button = UIButtonField(text="Go", callback=lambda: None, auto_register=True)
    text_field = UITextValueField(default="initial", auto_register=True)
    num_field = UINumberValueField(default=5, auto_register=True)
    select_field = UISelectValueField(auto_register=True)
    with pytest.raises(ValueError, match="Value not a valid option"):
        UISelectValueField(default=0)

    assert markdown.registered is True
    markdown.set_invsible()
    assert markdown.visible is False
    markdown.set_visible()
    assert markdown.visible is True

    assert button.text == "Go"
    assert text_field.value == "initial"
    assert num_field.value == 5
    assert select_field.value is None

    page = UIPage("controls", auto_register=True)
    tree = UIETree(auto_register=True)
    tree.map_to_page(page)
    assert tree.registered is True

    with pytest.raises(ValueError, match="already mapped"):
        tree.map_to_page(page)

    token = ctx.user_permissions_ctx.set(set())
    try:
        md_msg = UIMarkdownField.store_to_message()
        assert len(md_msg.fields) == 0
    finally:
        ctx.user_permissions_ctx.reset(token)

    token = ctx.user_permissions_ctx.set({SystemDefaultPerms.READ_PILOTS})
    try:
        md_msg = UIMarkdownField.store_to_message()
        assert len(md_msg.fields) == 1
    finally:
        ctx.user_permissions_ctx.reset(token)

    tree.unregister()
    assert tree.registered is False
