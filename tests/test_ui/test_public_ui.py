"""Unit and vertical-slice integration tests for `pulsarity.api.ui`."""

from __future__ import annotations

import datetime as dt
import logging
from enum import Enum
from typing import TYPE_CHECKING, Annotated, ClassVar

import pytest
from conftest import authenticate_client
from pulsarity._core import ctx, database
from pulsarity._core._protobuf.ui_pb2 import (
    UIData,
    UIPages,
    UIValueUpdateRequest,
)
from pulsarity._core._protobuf.websocket_pb2 import WebsocketEvent
from pulsarity._core.database import Role, User
from pulsarity._core.events.server import UIElementUpdate
from pulsarity._core.permission import SystemPerms
from pulsarity._core.server import _warn_missing_localization_keys
from pulsarity._core.timing_interface import (
    ConnectionStatus,
    NodeSettings,
    TimerConfig,
    TimerEmitter,
    TimerMeta,
    TimerSettings,
    register_timer,
    timer_action,
)
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity.api.database import (
    FieldOptions,
    FieldVisibility,
    SystemSettingsSchema,
    get_system_settings_store,
    register_system_settings,
)
from pulsarity.api.fields import (
    FieldChoice,
    TextFormat,
    bool_field,
    field_schema,
    int_field,
    str_field,
)
from pulsarity.api.localization import LocalizationKey
from pulsarity.api.permissions import PermissionNamespace
from pulsarity.api.ui import (
    AdminPage,
    BoolField,
    Button,
    ChoiceField,
    DateField,
    DatetimeField,
    EnumField,
    FloatField,
    Group,
    IntField,
    Markdown,
    Page,
    SchemaBinding,
    Section,
    SettingsBinding,
    StrField,
    TimeField,
    ValueField,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from httpx2 import AsyncClient

_PROTO_HEADERS = {"Content-Type": "application/x-protobuf"}


def _k(key: str) -> LocalizationKey:
    """Create a test `LocalizationKey`."""
    return LocalizationKey(key, "test_public_ui")


class _Mode(Enum):
    FAST = "fast"
    SAFE = "safe"


@pytest.mark.usefixtures("database_init")
async def test_page_admin_pages_and_section_group_depth_guards(
    authed_client: AsyncClient,
) -> None:
    """Pages mount/unmount with title_key and Section/Group enforce depth <= 1."""
    page = Page(
        "sync_plugin",
        title_key=_k("sync_title"),
        parent=AdminPage.ADMIN,
        permission=SystemPerms.SYSTEM_CONTROL,
    )
    assert page.mounted is False
    assert page.parent_name == "admin"
    page.mount()
    assert page.mounted is True

    resp = await authed_client.get("/ui-pages")
    assert resp.status_code == HTTPStatusCodes.OK
    pages = UIPages.FromString(resp.content).pages
    matched = [p for p in pages if p.name == "sync_plugin"]
    assert len(matched) == 1
    assert matched[0].title.key == "test_public_ui:sync_title"

    # Depth enforcement: Section cannot nest in Section/Group; Group cannot nest
    inner_section = Section("Inner")
    outer_section = Section("Outer")
    inner_group = Group("Inner Group")
    outer_group = Group("Outer Group")

    with pytest.raises(TypeError, match="Section cannot be nested"):
        outer_section.add(inner_section)  # type: ignore[arg-type]

    with pytest.raises(TypeError, match="Section cannot be nested"):
        outer_group.add(inner_section)  # type: ignore[arg-type]

    with pytest.raises(TypeError, match="Group cannot be nested"):
        outer_group.add(inner_group)  # type: ignore[arg-type]

    page.unmount()
    assert page.mounted is False


def test_section_mount_unmount_and_live_add_remove() -> None:
    """Section/Group auto-register on mount, update live, and tear down cleanly."""
    md = Markdown("Hello **world**")
    flag = BoolField("Flag", default=True)
    btn = Button("Run", callback=lambda: None)
    grp = Group("Controls", children=[flag])
    sec = Section("Panel", children=[md, grp])

    # Inert before mounting
    assert sec.mounted is False
    assert ctx.ui_registry.trees == {}
    assert ctx.ui_registry.markdown_fields == {}
    assert ctx.ui_registry.value_fields == {}

    sec.mount(AdminPage.RACE)
    assert sec.mounted is True
    assert len(ctx.ui_registry.trees) == 2
    assert len(ctx.ui_registry.markdown_fields) == 1
    assert len(ctx.ui_registry.value_fields) == 1
    assert "race" in ctx.ui_registry.page_mappings

    # Live add/remove on mounted Group and Section
    grp.add(btn)
    assert len(ctx.ui_registry.button_fields) == 1
    grp.remove(btn)
    assert len(ctx.ui_registry.button_fields) == 0

    sec.remove(md)
    assert len(ctx.ui_registry.markdown_fields) == 0

    sec.unmount()
    assert sec.mounted is False
    assert ctx.ui_registry.trees == {}
    assert ctx.ui_registry.value_fields == {}
    assert "race" not in ctx.ui_registry.page_mappings


async def test_standalone_ephemeral_fields_and_dynamic_choice_hydration() -> None:
    """All 9 standalone ValueFields validate, serialize, and hydrate choices."""
    dynamic_ports = [FieldChoice("USB 0", "/dev/ttyUSB0")]

    async def _list_ports() -> tuple[FieldChoice[str], ...]:
        return tuple(dynamic_ports)

    b = BoolField("Bool", default=False)
    i = IntField("Int", default=5, min=0, max=10, step=1, use_slider=True)
    f = FloatField("Float", default=1.5, min=0.0, max=5.0, step=0.5)
    s = StrField("Str", default="ok", max_length=10, text_format=TextFormat.EMAIL)
    d = DateField("Date", default=dt.date(2026, 7, 4))
    t = TimeField("Time", default=dt.time(12, 30, 0))
    dt_f = DatetimeField(
        "Datetime", default=dt.datetime(2026, 7, 4, 12, 30, tzinfo=dt.UTC)
    )
    e = EnumField("Mode", _Mode, default=_Mode.FAST)
    c = ChoiceField("Port", choices=_list_ports, default="/dev/ttyUSB0")

    for item in (b, i, f, s, d, t, dt_f, e, c):
        assert isinstance(item, ValueField)

    sec = Section("Ephemeral", children=[b, i, f, s, d, t, dt_f, e, c])
    await sec.mount_async(AdminPage.OVERVIEW)

    assert len(c.get_options()) == 1
    dynamic_ports.append(FieldChoice("USB 1", "/dev/ttyUSB1"))
    await c.refresh_choices()
    assert len(c.get_options()) == 2
    sec.unmount()


_SYNC_VIEW = "ext_sync:view"
_SYNC_EDIT = "ext_sync:edit"


@pytest.mark.usefixtures("database_init")
async def test_settings_binding_startup_hydration_pre_commit_and_multi_placement(  # noqa: PLR0915
    client: AsyncClient,
) -> None:
    """SettingsBinding hydrates at startup, validates/clamps, and syncs across pages."""
    perms = PermissionNamespace("ext_sync")
    perm_view = perms.register("view", label_key=_k("perm_view"))
    perm_edit = perms.register(
        "edit",
        label_key=_k("perm_edit"),
        implies=(perm_view,),
    )
    assert perm_view == _SYNC_VIEW
    assert perm_edit == _SYNC_EDIT
    await database.sync_permissions()

    @field_schema
    class _SyncSettings(SystemSettingsSchema):
        api_key: Annotated[
            str | None,
            FieldOptions(read_permission=_SYNC_VIEW, write_permission=_SYNC_EDIT),
        ] = str_field(
            default=None,
            display_name_key=_k("api_key"),
            text_format=TextFormat.PASSWORD,
            nullable=True,
        )
        interval: Annotated[
            int,
            FieldOptions(read_permission=_SYNC_VIEW, write_permission=_SYNC_EDIT),
        ] = int_field(default=30, display_name_key=_k("interval"), min=5, max=300)
        status_note: Annotated[
            str,
            FieldOptions(
                visibility=FieldVisibility.READ_ONLY,
                read_permission=_SYNC_VIEW,
            ),
        ] = str_field(default="ready", display_name_key=_k("status_note"))
        secret_cursor: Annotated[
            str | None,
            FieldOptions(visibility=FieldVisibility.HIDDEN),
        ] = str_field(default=None, display_name_key=_k("cursor"), nullable=True)

    register_system_settings(namespace="ext_sync", schema=_SyncSettings)
    store = get_system_settings_store(namespace="ext_sync", schema=_SyncSettings)
    await store.set(_SyncSettings(api_key="init-key", interval=45, status_note="ok"))

    def _validate_and_clamp(
        _cur: _SyncSettings, upd: _SyncSettings
    ) -> _SyncSettings | None:
        if upd.interval < 10:
            msg = "Interval must be >= 10"
            raise ValueError(msg)
        if upd.interval > 120:
            return _SyncSettings(
                api_key=upd.api_key,
                interval=120,
                status_note=upd.status_note,
                secret_cursor=upd.secret_cursor,
            )
        return None

    binding = SettingsBinding(store, on_change=_validate_and_clamp)

    # HIDDEN field cannot be bound explicitly
    with pytest.raises(ValueError, match=r"FieldVisibility\.HIDDEN"):
        _ = binding["secret_cursor"]

    with pytest.raises(ValueError, match=r"FieldVisibility\.HIDDEN"):
        SettingsBinding(store, fields=("secret_cursor",))

    # READ_ONLY field is disabled and rejects direct set_value
    assert binding["status_note"].disabled is True
    with pytest.raises(ValueError, match="read-only"):
        binding["status_note"].value = "tamper"

    page = Page("ext_sync", title_key=_k("page_title"), permission=perm_view)
    page.mount()

    sec_full = Section(
        _k("sec_full"),
        permission=perm_view,
        children=[Group(_k("grp"), children=[binding])],
    )
    sec_quick = Section(
        _k("sec_quick"),
        permission=perm_view,
        children=[binding["interval"]],
    )

    # Sync mount before startup hydration -> queues hydration
    sec_full.mount(page)
    sec_quick.mount(AdminPage.RACE)
    await ctx.ui_registry.hydrate_pending_bindings()

    assert binding["api_key"].value == "init-key"
    assert binding["interval"].value == 45
    assert binding["status_note"].value == "ok"

    # RBAC: viewer (perm_view only) sees controls as disabled=True and gets 403 on POST
    viewer_role = await Role.create(name="SyncViewer")
    await viewer_role.set_permissions([perm_view])
    viewer = await User.create(username="viewer")
    await viewer.set_roles([viewer_role])

    await authenticate_client(client, viewer.auth_id.hex)
    view_resp = await client.get("/all-elements")
    assert view_resp.status_code == HTTPStatusCodes.OK
    view_data = UIData.FromString(view_resp.content)
    assert len(view_data.values.fields) == 3
    assert all(f.disabled for f in view_data.values.fields)

    interval_uid = next(
        f.element_id
        for f in view_data.values.fields
        if f.label.key == "test_public_ui:interval"
    )
    forbidden_post = await client.post(
        f"/value-fields/{interval_uid}",
        content=UIValueUpdateRequest(number=60).SerializeToString(),
        headers=_PROTO_HEADERS,
    )
    assert forbidden_post.status_code == HTTPStatusCodes.FORBIDDEN

    # Per-subscriber UIElementUpdate does not leak enabled=True to viewer
    interval_elem = ctx.ui_registry.get_value_field(interval_uid)
    assert interval_elem is not None
    upd_evt = UIElementUpdate(ui_element=interval_elem)
    viewer_scopes = ctx.permission_registry.resolve_scopes({perm_view})
    editor_scopes = ctx.permission_registry.resolve_scopes({perm_edit})

    tok = ctx.user_permissions_ctx.set(viewer_scopes)
    try:
        viewer_wire = WebsocketEvent.FromString(
            upd_evt.message_dump_protobuf()
        ).ui_element_update
    finally:
        ctx.user_permissions_ctx.reset(tok)

    tok = ctx.user_permissions_ctx.set(editor_scopes)
    try:
        editor_wire = WebsocketEvent.FromString(
            upd_evt.message_dump_protobuf()
        ).ui_element_update
    finally:
        ctx.user_permissions_ctx.reset(tok)

    assert viewer_wire.value.disabled is True
    assert editor_wire.value.disabled is False

    # RBAC: editor (perm_edit implies perm_view) can edit
    editor_role = await Role.create(name="SyncEditor")
    await editor_role.set_permissions([perm_edit])
    editor = await User.create(username="editor")
    await editor.set_roles([editor_role])
    client.cookies.clear()
    await authenticate_client(client, editor.auth_id.hex)

    # Pre-commit rejection -> HTTP 422, DB unchanged
    bad_post = await client.post(
        f"/value-fields/{interval_uid}",
        content=UIValueUpdateRequest(number=5).SerializeToString(),
        headers=_PROTO_HEADERS,
    )
    assert bad_post.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT
    assert (await store.get()).interval == 45
    assert binding["interval"].value == 45

    # Pre-commit clamping -> saved & synced as 120
    clamped_post = await client.post(
        f"/value-fields/{interval_uid}",
        content=UIValueUpdateRequest(number=250).SerializeToString(),
        headers=_PROTO_HEADERS,
    )
    assert clamped_post.status_code == HTTPStatusCodes.NO_CONTENT
    assert (await store.get()).interval == 120
    assert binding["interval"].value == 120

    # External store.update() syncs into live UI field
    await store.update(api_key="rotated-key", interval=60)
    assert binding["api_key"].value == "rotated-key"
    assert binding["interval"].value == 60

    # Unmounting one section preserves subscription for the second section
    sec_full.unmount()
    assert binding._mounted_count == 1
    await store.update(interval=75)
    assert binding["interval"].value == 75

    # Unmounting the last section unsubscribes and cleans up
    sec_quick.unmount()
    assert binding._mounted_count == 0
    assert binding._unsubscribe is None


async def test_schema_binding_in_memory_sync_and_clamping() -> None:
    """SchemaBinding supports whole-schema/field placement, clamping, and sync."""

    @field_schema
    class _MemSchema:
        enabled: bool = bool_field(default=True, display_name_key=_k("enabled"))
        limit: int = int_field(default=10, display_name_key=_k("limit"), min=1, max=100)

    def _clamp(_cur: _MemSchema, upd: _MemSchema) -> _MemSchema | None:
        if upd.limit > 50:
            return _MemSchema(enabled=upd.enabled, limit=50)
        return None

    binding = SchemaBinding(_MemSchema(), on_change=_clamp)
    sec = Section("Memory", children=[binding["limit"]])
    sec.mount(AdminPage.OVERVIEW)

    limit_uid = binding["limit"]._element.uid
    ui_field = ctx.ui_registry.get_value_field(limit_uid)
    assert ui_field is not None

    await ui_field.apply_update(80)
    assert binding.instance.limit == 50
    assert binding["limit"].value == 50

    changed = binding.sync(_MemSchema(enabled=False, limit=25))
    assert changed == frozenset({"enabled", "limit"})
    assert binding["limit"].value == 25

    sec.unmount()


@pytest.mark.usefixtures("database_init")
async def test_timer_ui_binding_read_vs_write_permissions(
    client: AsyncClient,
) -> None:
    """TimerUIBinding grants read-only view to TIMERS_READ and edit to TIMERS_WRITE."""

    @field_schema
    class _TConfig(TimerConfig):
        pass

    @field_schema
    class _TSettings(TimerSettings):
        gain: int = int_field(default=10, display_name_key=_k("gain"), min=0, max=100)

    @field_schema
    class _NSettings(NodeSettings):
        pass

    class _ReadWriteTimer:
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="rw_timer",
            display_name_key=_k("rw_timer"),
            config_fields=_TConfig,
            timer_settings=_TSettings,
            node_settings=_NSettings,
        )

        def __init__(self, config: _TConfig, emitter: TimerEmitter) -> None:
            _ = config
            self._settings = _TSettings()
            self._emitter = emitter

        @property
        def connection_status(self) -> ConnectionStatus:
            return ConnectionStatus.CONNECTED

        @property
        def timer_settings(self) -> _TSettings:
            return self._settings

        @property
        def nodes(self) -> Sequence[_NSettings]:
            return ()

        async def start(self) -> None:
            self._emitter.set_connection_status(ConnectionStatus.CONNECTED)

        async def shutdown(self) -> None:
            pass

        async def apply_timer_settings(
            self, settings: _TSettings, changed: frozenset[str]
        ) -> None:
            _ = changed
            self._settings = settings

        async def apply_node_settings(
            self, node_index: int, settings: _NSettings, changed: frozenset[str]
        ) -> None:
            _ = (node_index, settings, changed)

        @timer_action(uid="ping", display_name_key=_k("ping"))
        async def ping(self) -> None:
            pass

    register_timer(_ReadWriteTimer)
    ctx.timer_manager.start()
    try:
        await ctx.timer_manager.create_timer("rw_timer", {})

        reader_role = await Role.create(name="TimerReader")
        await reader_role.set_permissions([SystemPerms.TIMERS_READ])
        reader = await User.create(username="treader")
        await reader.set_roles([reader_role])
        await authenticate_client(client, reader.auth_id.hex)

        resp = await client.get("/all-elements")
        assert resp.status_code == HTTPStatusCodes.OK
        data = UIData.FromString(resp.content)
        assert len(data.values.fields) == 1
        assert data.values.fields[0].disabled is True
        assert len(data.buttons.fields) == 1
        assert data.buttons.fields[0].disabled is True

        gain_id = data.values.fields[0].element_id
        btn_id = data.buttons.fields[0].element_id

        assert (
            await client.post(
                f"/value-fields/{gain_id}",
                content=UIValueUpdateRequest(number=20).SerializeToString(),
                headers=_PROTO_HEADERS,
            )
        ).status_code == HTTPStatusCodes.FORBIDDEN
        assert (
            await client.post(f"/button-fields/{btn_id}/trigger")
        ).status_code == HTTPStatusCodes.FORBIDDEN
    finally:
        await ctx.timer_manager.shutdown()


def test_warn_missing_localization_keys_for_fields_and_pages(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Startup key check warns on missing en-us keys in settings and pages."""

    @field_schema
    class _MissingKeysSettings(SystemSettingsSchema):
        val: int = int_field(
            default=1,
            display_name_key=LocalizationKey("no_such_field_key"),
            description_key=LocalizationKey("no_such_desc_key"),
        )

    register_system_settings(namespace="missing_l10n", schema=_MissingKeysSettings)

    page = Page("missing_title", title_key=LocalizationKey("no_such_page_title"))
    page.mount()

    with caplog.at_level(logging.WARNING):
        _warn_missing_localization_keys()

    assert "no_such_field_key" in caplog.text
    assert "no_such_desc_key" in caplog.text
    assert "no_such_page_title" in caplog.text
