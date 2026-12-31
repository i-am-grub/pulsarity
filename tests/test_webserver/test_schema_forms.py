"""Vertical-slice HTTP tests for SchemaFormProjection timer and raceformat routes."""

import uuid
from enum import Enum, IntEnum
from typing import TYPE_CHECKING, Any, ClassVar, final

import pytest
from pulsarity._core import ctx
from pulsarity._core._protobuf import http_pb2, ui_pb2
from pulsarity._core.database import Permission, RaceFormat, Role, RulesetField, User
from pulsarity._core.fields import (
    FieldChoice,
    FieldSchema,
    bool_field,
    choice_field,
    enum_field,
    field_schema,
    get_field_specs,
    int_field,
    str_field,
    validate_schema_values,
)
from pulsarity._core.fields.specs import BoolFieldSpec
from pulsarity._core.localization import LocalizationKey
from pulsarity._core.race.ruleset import (
    RulesetCustomFields,
    RulesetMeta,
    SafeRaceFormat,
    SlotResult,
)
from pulsarity._core.timing_interface import timer_manager as tm_mod
from pulsarity._core.timing_interface.timer_interface import (
    ConnectionStatus,
    EmptyNodeSettings,
    EmptyTimerSettings,
    TimerConfig,
    TimerEmitter,
    TimerMeta,
)
from pulsarity._core.user_interface import projection as proj_mod
from pulsarity._core.user_interface.projection import SchemaFormProjection
from pulsarity._core.user_interface.value_field import (
    UIBoolField,
    apply_value_update_message,
)
from pulsarity._core.utils import config
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from starsessions import CookieStore, JsonSerializer

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from httpx2 import AsyncClient
    from pulsarity._core.database.permission import SystemPerms
    from pulsarity._core.fields import FieldValue
    from pulsarity._core.timing_interface.timer_interface import FullLapData

_PB_HEADER = {"Content-Type": "application/x-protobuf"}


@field_schema
class _DemoTimerConfig(TimerConfig):
    """Test timer startup config schema."""

    port: str = choice_field(
        display_name_key=LocalizationKey("serial_port"),
        choices=(
            FieldChoice("USB 0", "/dev/ttyUSB0"),
            FieldChoice("USB 1", "/dev/ttyUSB1"),
        ),
        allow_custom=True,
    )
    baud_rate: int = int_field(
        default=115200,
        display_name_key=LocalizationKey("baud_rate"),
        min=9600,
        max=921600,
    )


class _DemoTimerInterface:
    """Minimal concrete TimerInterface for HTTP integration tests."""

    __meta__: ClassVar[TimerMeta] = TimerMeta(
        uid="demo_timer",
        display_name_key=LocalizationKey("timer_name", "demo_plugin"),
        description_key=LocalizationKey("timer_desc", "demo_plugin"),
        config_fields=_DemoTimerConfig,
        timer_settings=EmptyTimerSettings,
        node_settings=EmptyNodeSettings,
    )

    def __init__(self, config: _DemoTimerConfig, emitter: TimerEmitter) -> None:
        self.config = config
        self._emitter = emitter
        self._status = ConnectionStatus.DISCONNECTED
        self._timer_settings = EmptyTimerSettings()
        self._nodes: tuple[EmptyNodeSettings, ...] = ()

    @property
    def connection_status(self) -> ConnectionStatus:
        """Current connection state."""
        return self._status

    @property
    def timer_settings(self) -> EmptyTimerSettings:
        """Current timer settings."""
        return self._timer_settings

    @property
    def nodes(self) -> tuple[EmptyNodeSettings, ...]:
        """Current node settings."""
        return self._nodes

    async def start(self) -> None:
        """Mark the timer connected."""
        self._status = ConnectionStatus.CONNECTED

    async def shutdown(self) -> None:
        """Mark the timer disconnected."""
        self._status = ConnectionStatus.DISCONNECTED

    async def apply_timer_settings(
        self, settings: EmptyTimerSettings, changed: frozenset[str]
    ) -> None:
        """Accept timer settings updates."""
        _ = changed
        self._timer_settings = settings

    async def apply_node_settings(
        self, node_index: int, settings: EmptyNodeSettings, changed: frozenset[str]
    ) -> None:
        """Accept node settings updates."""
        _ = (node_index, settings, changed)


class _DemoScoringMode(Enum):
    """Sample string-backed Enum for ruleset HTTP round-trip tests."""

    SOLO = "solo"
    TEAM = "team"


class _DemoTieBreaker(IntEnum):
    """Sample IntEnum for ruleset HTTP round-trip tests."""

    TIME = 1
    LAPS = 2


@field_schema
class _DemoRulesetFields(RulesetCustomFields):
    """Test ruleset custom fields schema."""

    holeshot: bool = bool_field(
        default=True, display_name_key=LocalizationKey("holeshot")
    )
    goal_laps: int = int_field(
        default=3, display_name_key=LocalizationKey("goal_laps"), min=1, max=50
    )
    tag: str = str_field(
        default="std", display_name_key=LocalizationKey("tag"), max_length=12
    )
    scoring_mode: _DemoScoringMode = enum_field(
        default=_DemoScoringMode.SOLO, display_name_key=LocalizationKey("scoring_mode")
    )
    tie_breaker: _DemoTieBreaker = enum_field(
        default=_DemoTieBreaker.TIME, display_name_key=LocalizationKey("tie_breaker")
    )


class _DemoRuleset:
    """Minimal concrete RaceRuleset for HTTP integration tests."""

    __meta__: ClassVar[RulesetMeta] = RulesetMeta(
        uid="demo_ruleset",
        fields=_DemoRulesetFields,
        display_name_key=LocalizationKey("ruleset_name", "demo_plugin"),
        description_key=LocalizationKey("ruleset_desc", "demo_plugin"),
    )

    def __init__(self, race_format: SafeRaceFormat[_DemoRulesetFields]) -> None:
        self._format = race_format

    def add_lap_record(self, slot: int, record: FullLapData) -> int | None:
        """No-op lap record add."""
        _ = (slot, record)
        return None

    def remove_lap_record(self, slot: int, key: int) -> None:
        """No-op lap record remove."""

    def is_slot_done(self, slot_num: int) -> bool:
        """Always incomplete."""
        _ = slot_num
        return False

    def all_slots_finished(self) -> bool:
        """Always incomplete."""
        return False

    def get_race_results(self) -> Sequence[SlotResult[object]]:
        """No results."""
        return ()

    def get_slot_result(self, slot_num: int) -> SlotResult[object] | None:
        """No slot result."""
        _ = slot_num
        return None

    def get_laps_iterable(self) -> Iterable[FullLapData]:
        """No laps."""
        return ()


async def _login_restricted_user(
    client: AsyncClient, permissions: Sequence[SystemPerms]
) -> None:
    """Create and authenticate a user with only `permissions`."""
    role = await Role.create(name=f"role-{uuid.uuid4().hex[:8]}")

    for perm_val in permissions:
        perm = await Permission.get(value=perm_val)
        await role.permissions.add(perm)

    username = f"user_{uuid.uuid4().hex[:8]}"
    user = await User.create(username=username, reset_required=False)
    await user.roles.add(role)

    store = CookieStore(secret_key=config.config_manager.secrets.secret_key)
    payload = JsonSerializer().serialize({"auth_id": user.auth_id.hex})
    client.cookies.set("session", await store.write("", payload, 60 * 30, 0))


async def test_registered_timers_includes_docstring_description(
    authed_client: AsyncClient,
) -> None:
    """Registered timers route surfaces localization keys and omits missing ones."""
    ctx.timer_registry.register(_DemoTimerInterface)

    class _NoDocTimerInterface(_DemoTimerInterface):
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="no_doc_timer",
            display_name_key=LocalizationKey("no_doc_timer_name"),
            config_fields=_DemoTimerConfig,
            timer_settings=EmptyTimerSettings,
            node_settings=EmptyNodeSettings,
        )

    ctx.timer_registry.register(_NoDocTimerInterface)

    reg_resp = await authed_client.get("/timers/registered")
    assert reg_resp.status_code == HTTPStatusCodes.OK
    reg_msg = http_pb2.RegisteredTimers.FromString(reg_resp.content)
    assert [
        (t.uid, t.display_name_key, t.HasField("description_key"))
        for t in reg_msg.timers
    ] == [
        ("demo_timer", "demo_plugin:timer_name", True),
        ("no_doc_timer", "no_doc_timer_name", False),
    ]
    assert reg_msg.timers[0].description_key == "demo_plugin:timer_desc"


async def test_timer_schema_form_and_lifecycle_routes(
    authed_client: AsyncClient,
) -> None:
    """Timer routes list types, project config forms, create, reorder, and delete."""
    ctx.timer_registry.register(_DemoTimerInterface)
    ctx.timer_manager.start()

    try:
        reg_resp = await authed_client.get("/timers/registered")
        assert reg_resp.status_code == HTTPStatusCodes.OK
        reg_msg = http_pb2.RegisteredTimers.FromString(reg_resp.content)
        assert [(t.uid, t.display_name_key) for t in reg_msg.timers] == [
            ("demo_timer", "demo_plugin:timer_name")
        ]

        form_resp = await authed_client.get("/timers/registered/demo_timer/config-form")
        assert form_resp.status_code == HTTPStatusCodes.OK
        form_msg = ui_pb2.UIFormSchema.FromString(form_resp.content)
        assert [entry.name for entry in form_msg.fields] == ["port", "baud_rate"]
        assert len(ctx.ui_registry.value_fields) == 0
        assert len(ctx.ui_registry.trees) == 0
        assert len(ctx.ui_registry.button_fields) == 0

        missing_form = await authed_client.get("/timers/registered/unknown/config-form")
        assert missing_form.status_code == HTTPStatusCodes.NOT_FOUND

        create_req_1 = http_pb2.CreateTimerRequest(
            uid="demo_timer",
            config=ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(
                        name="port", value=ui_pb2.UIFormValue(option_id=0)
                    ),
                    ui_pb2.UIFormEntry(
                        name="baud_rate", value=ui_pb2.UIFormValue(number=115200.0)
                    ),
                ]
            ),
        )
        create_resp_1 = await authed_client.post(
            "/timers", content=create_req_1.SerializeToString(), headers=_PB_HEADER
        )
        assert create_resp_1.status_code == HTTPStatusCodes.CREATED
        timer_id_1 = http_pb2.CreateTimerResponse.FromString(create_resp_1.content).id

        create_req_2 = http_pb2.CreateTimerRequest(
            uid="demo_timer",
            config=ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(
                        name="port",
                        value=ui_pb2.UIFormValue(custom_value="/dev/ttyACM0"),
                    ),
                ]
            ),
        )
        create_resp_2 = await authed_client.post(
            "/timers", content=create_req_2.SerializeToString(), headers=_PB_HEADER
        )
        assert create_resp_2.status_code == HTTPStatusCodes.CREATED
        timer_id_2 = http_pb2.CreateTimerResponse.FromString(create_resp_2.content).id

        active_resp = await authed_client.get("/timers")
        assert active_resp.status_code == HTTPStatusCodes.OK
        active = http_pb2.ActiveTimers.FromString(active_resp.content).timers
        assert [t.id for t in active] == [timer_id_1, timer_id_2]
        assert [t.index for t in active] == [0, 1]

        reorder_resp = await authed_client.put(
            "/timers/order",
            content=http_pb2.ReorderTimersRequest(
                timer_ids=[timer_id_2, timer_id_1]
            ).SerializeToString(),
            headers=_PB_HEADER,
        )
        assert reorder_resp.status_code == HTTPStatusCodes.NO_CONTENT

        active_after = http_pb2.ActiveTimers.FromString(
            (await authed_client.get("/timers")).content
        ).timers
        assert [t.id for t in active_after] == [timer_id_2, timer_id_1]

        bad_reorder = await authed_client.put(
            "/timers/order",
            content=http_pb2.ReorderTimersRequest(
                timer_ids=[timer_id_1]
            ).SerializeToString(),
            headers=_PB_HEADER,
        )
        assert bad_reorder.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT

        del_resp_1 = await authed_client.delete(f"/timers/{timer_id_1}")
        assert del_resp_1.status_code == HTTPStatusCodes.NO_CONTENT

        del_missing = await authed_client.delete(f"/timers/{uuid.uuid4()}")
        assert del_missing.status_code == HTTPStatusCodes.NOT_FOUND

        del_bad_uuid = await authed_client.delete("/timers/not-a-uuid")
        assert del_bad_uuid.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT

        del_resp_2 = await authed_client.delete(f"/timers/{timer_id_2}")
        assert del_resp_2.status_code == HTTPStatusCodes.NO_CONTENT
        assert len(ctx.ui_registry.trees) == 0
        assert len(ctx.ui_registry.value_fields) == 0
    finally:
        await ctx.timer_manager.shutdown()


async def test_create_timer_validation_and_unknown_uid(
    authed_client: AsyncClient,
) -> None:
    """POST /timers returns 404 for unknown uid and 422 without leaking state."""
    ctx.timer_registry.register(_DemoTimerInterface)
    ctx.timer_manager.start()

    try:
        unknown_req = http_pb2.CreateTimerRequest(uid="does_not_exist")
        unknown_resp = await authed_client.post(
            "/timers", content=unknown_req.SerializeToString(), headers=_PB_HEADER
        )
        assert unknown_resp.status_code == HTTPStatusCodes.NOT_FOUND

        invalid_req = http_pb2.CreateTimerRequest(
            uid="demo_timer",
            config=ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(
                        name="port", value=ui_pb2.UIFormValue(option_id=0)
                    ),
                    ui_pb2.UIFormEntry(
                        name="baud_rate", value=ui_pb2.UIFormValue(number=100.0)
                    ),
                ]
            ),
        )
        invalid_resp = await authed_client.post(
            "/timers", content=invalid_req.SerializeToString(), headers=_PB_HEADER
        )
        assert invalid_resp.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT
        assert "baud_rate" in invalid_resp.text
        assert ctx.timer_manager.list_active() == ()
        assert len(ctx.ui_registry.value_fields) == 0
        assert len(ctx.ui_registry.trees) == 0
    finally:
        await ctx.timer_manager.shutdown()


async def test_timer_routes_enforce_rbac(client: AsyncClient) -> None:
    """Timer endpoints return 403 when user lacks READ_TIMERS / WRITE_TIMERS."""
    ctx.timer_registry.register(_DemoTimerInterface)
    await _login_restricted_user(client, ())

    assert (
        await client.get("/timers/registered")
    ).status_code == HTTPStatusCodes.FORBIDDEN
    assert (
        await client.get("/timers/registered/demo_timer/config-form")
    ).status_code == HTTPStatusCodes.FORBIDDEN
    assert (await client.get("/timers")).status_code == HTTPStatusCodes.FORBIDDEN

    create_payload = http_pb2.CreateTimerRequest(uid="demo_timer").SerializeToString()
    assert (
        await client.post("/timers", content=create_payload, headers=_PB_HEADER)
    ).status_code == HTTPStatusCodes.FORBIDDEN
    assert (
        await client.delete(f"/timers/{uuid.uuid4()}")
    ).status_code == HTTPStatusCodes.FORBIDDEN
    assert (
        await client.put(
            "/timers/order",
            content=http_pb2.ReorderTimersRequest().SerializeToString(),
            headers=_PB_HEADER,
        )
    ).status_code == HTTPStatusCodes.FORBIDDEN


async def test_raceformat_and_ruleset_schema_form_lifecycle(
    authed_client: AsyncClient,
) -> None:
    """Ruleset and raceformat routes project forms, create, edit, and validate."""
    ctx.ruleset_registry.register(_DemoRuleset)

    class _MinimalNoDocRuleset(_DemoRuleset):
        __meta__: ClassVar[RulesetMeta] = RulesetMeta(
            uid="minimal_no_doc",
            display_name_key=LocalizationKey("minimal_no_doc_name"),
            fields=_DemoRulesetFields,
        )

    ctx.ruleset_registry.register(_MinimalNoDocRuleset)

    rulesets_resp = await authed_client.get("/rulesets")
    assert rulesets_resp.status_code == HTTPStatusCodes.OK
    rulesets = http_pb2.RegisteredRulesets.FromString(rulesets_resp.content).rulesets
    assert [
        (r.uid, r.display_name_key, r.HasField("description_key")) for r in rulesets
    ] == [
        ("demo_ruleset", "demo_plugin:ruleset_name", True),
        ("minimal_no_doc", "minimal_no_doc_name", False),
    ]
    assert rulesets[0].description_key == "demo_plugin:ruleset_desc"

    ruleset_form_resp = await authed_client.get("/rulesets/demo_ruleset/form")
    assert ruleset_form_resp.status_code == HTTPStatusCodes.OK
    ruleset_form = ui_pb2.UIFormSchema.FromString(ruleset_form_resp.content)
    assert [e.name for e in ruleset_form.fields] == [
        "holeshot",
        "goal_laps",
        "tag",
        "scoring_mode",
        "tie_breaker",
    ]
    assert len(ctx.ui_registry.value_fields) == 0

    assert (
        await authed_client.get("/rulesets/missing_ruleset/form")
    ).status_code == HTTPStatusCodes.NOT_FOUND

    create_req = http_pb2.RaceFormatRequest(
        name="3-Lap Sprint",
        stage_time_sec=5,
        random_stage_delay=1000,
        unlimited_time=False,
        race_time_sec=120,
        overtime_sec=15,
        ruleset_id="demo_ruleset",
        custom_fields=ui_pb2.UIFormSubmission(
            entries=[
                ui_pb2.UIFormEntry(
                    name="holeshot", value=ui_pb2.UIFormValue(boolean=False)
                ),
                ui_pb2.UIFormEntry(
                    name="goal_laps", value=ui_pb2.UIFormValue(number=5.0)
                ),
                ui_pb2.UIFormEntry(name="tag", value=ui_pb2.UIFormValue(text="sprint")),
                ui_pb2.UIFormEntry(
                    name="scoring_mode", value=ui_pb2.UIFormValue(option_id=1)
                ),
                ui_pb2.UIFormEntry(
                    name="tie_breaker", value=ui_pb2.UIFormValue(option_id=1)
                ),
            ]
        ),
    )
    create_resp = await authed_client.post(
        "/raceformats", content=create_req.SerializeToString(), headers=_PB_HEADER
    )
    assert create_resp.status_code == HTTPStatusCodes.CREATED
    created = http_pb2.RaceFormatData.FromString(create_resp.content)
    assert created.name == "3-Lap Sprint"
    assert created.stage_time_sec == 5
    assert created.ruleset_id == "demo_ruleset"

    db_created = await RaceFormat.get(id=created.id).prefetch_related("ruleset_fields")
    safe_created = SafeRaceFormat.from_format(db_created)
    assert safe_created.fields == _DemoRulesetFields(
        holeshot=False,
        goal_laps=5,
        tag="sprint",
        scoring_mode=_DemoScoringMode.TEAM,
        tie_breaker=_DemoTieBreaker.LAPS,
    )

    list_resp = await authed_client.get("/raceformats")
    assert list_resp.status_code == HTTPStatusCodes.OK
    listed = http_pb2.RaceFormats.FromString(list_resp.content).formats
    assert [f.id for f in listed] == [created.id]

    edit_form_resp = await authed_client.get(f"/raceformats/{created.id}/form")
    assert edit_form_resp.status_code == HTTPStatusCodes.OK
    edit_form = ui_pb2.UIFormSchema.FromString(edit_form_resp.content)
    by_name = {entry.name: entry.field for entry in edit_form.fields}
    assert by_name["holeshot"].boolean is False
    assert by_name["goal_laps"].number.value == 5.0
    assert by_name["tag"].text.value == "sprint"
    assert by_name["scoring_mode"].select.selected == 1
    assert by_name["tie_breaker"].select.selected == 1
    assert len(ctx.ui_registry.value_fields) == 0

    update_req = http_pb2.RaceFormatRequest(
        name="5-Lap Main",
        stage_time_sec=3,
        random_stage_delay=500,
        unlimited_time=True,
        race_time_sec=0,
        overtime_sec=0,
        ruleset_id="demo_ruleset",
        custom_fields=ui_pb2.UIFormSubmission(
            entries=[
                ui_pb2.UIFormEntry(
                    name="holeshot", value=ui_pb2.UIFormValue(boolean=True)
                ),
                ui_pb2.UIFormEntry(
                    name="goal_laps", value=ui_pb2.UIFormValue(number=10.0)
                ),
                ui_pb2.UIFormEntry(name="tag", value=ui_pb2.UIFormValue(text="main")),
                ui_pb2.UIFormEntry(
                    name="scoring_mode", value=ui_pb2.UIFormValue(option_id=0)
                ),
                ui_pb2.UIFormEntry(
                    name="tie_breaker", value=ui_pb2.UIFormValue(option_id=1)
                ),
            ]
        ),
    )
    update_resp = await authed_client.put(
        f"/raceformats/{created.id}",
        content=update_req.SerializeToString(),
        headers=_PB_HEADER,
    )
    assert update_resp.status_code == HTTPStatusCodes.OK
    updated = http_pb2.RaceFormatData.FromString(update_resp.content)
    assert updated.name == "5-Lap Main"
    assert updated.unlimited_time is True

    stored_fields = {
        row.name: row.get_value()
        for row in await RulesetField.filter(raceformat_id=created.id)
    }
    assert stored_fields == {
        "holeshot": True,
        "goal_laps": 10,
        "tag": "main",
        "scoring_mode": "solo",
        "tie_breaker": 2,
    }

    assert (
        await authed_client.get("/raceformats/99999/form")
    ).status_code == HTTPStatusCodes.NOT_FOUND
    assert (
        await authed_client.put(
            "/raceformats/99999",
            content=update_req.SerializeToString(),
            headers=_PB_HEADER,
        )
    ).status_code == HTTPStatusCodes.NOT_FOUND


async def test_nullable_ui_value_field_and_schema_form_clear() -> None:
    """Nullable UIValueField and SchemaFormProjection round-trip None and clear=True."""

    @field_schema
    class _NullableForm(FieldSchema):
        enabled: bool | None = bool_field(
            default=None, display_name_key=LocalizationKey("enabled"), nullable=True
        )
        limit: int | None = int_field(
            default=5, display_name_key=LocalizationKey("limit"), min=1, nullable=True
        )
        required: int = int_field(
            default=1, display_name_key=LocalizationKey("required"), min=1
        )

    specs = get_field_specs(_NullableForm)
    enabled_spec = specs["enabled"]
    assert isinstance(enabled_spec, BoolFieldSpec)
    bool_ui = UIBoolField(spec=enabled_spec, default=None, auto_register=False)
    assert bool_ui.value is None
    wire_bool = bool_ui.element_to_message()
    assert wire_bool.nullable is True
    assert wire_bool.WhichOneof("value") is None

    await bool_ui.apply_update(True)
    assert bool_ui.value is True
    await apply_value_update_message(bool_ui, ui_pb2.UIValueUpdateRequest(clear=True))
    assert bool_ui.value is None

    form = SchemaFormProjection.create(_NullableForm)
    submission = ui_pb2.UIFormSubmission(
        entries=[
            ui_pb2.UIFormEntry(name="enabled", value=ui_pb2.UIFormValue(clear=True)),
            ui_pb2.UIFormEntry(name="limit", value=ui_pb2.UIFormValue(clear=True)),
            ui_pb2.UIFormEntry(name="required", value=ui_pb2.UIFormValue(number=2.0)),
        ]
    )
    validated = form.validate_protobuf_submission(submission)
    assert validated == _NullableForm(enabled=None, limit=None, required=2)

    with pytest.raises(ValueError, match="not nullable"):
        form.decode_submission(
            ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(
                        name="required", value=ui_pb2.UIFormValue(clear=True)
                    )
                ]
            )
        )

    with pytest.raises(ValueError, match="Clear update must be True"):
        form.decode_submission(
            ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(
                        name="limit", value=ui_pb2.UIFormValue(clear=False)
                    )
                ]
            )
        )
    assert len(ctx.ui_registry.value_fields) == 0


async def test_raceformat_validation_errors_are_atomic(
    authed_client: AsyncClient,
) -> None:
    """Invalid raceformat payloads return 422 without persisting partial DB rows."""
    ctx.ruleset_registry.register(_DemoRuleset)

    bad_custom_req = http_pb2.RaceFormatRequest(
        name="Invalid Custom",
        stage_time_sec=3,
        random_stage_delay=0,
        unlimited_time=False,
        race_time_sec=60,
        overtime_sec=0,
        ruleset_id="demo_ruleset",
        custom_fields=ui_pb2.UIFormSubmission(
            entries=[
                ui_pb2.UIFormEntry(
                    name="goal_laps", value=ui_pb2.UIFormValue(number=999.0)
                ),
            ]
        ),
    )
    bad_custom_resp = await authed_client.post(
        "/raceformats", content=bad_custom_req.SerializeToString(), headers=_PB_HEADER
    )
    assert bad_custom_resp.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT
    assert "goal_laps" in bad_custom_resp.text
    assert await RaceFormat.all().count() == 0
    assert await RulesetField.all().count() == 0

    unknown_ruleset_req = http_pb2.RaceFormatRequest(
        name="Unknown Ruleset",
        stage_time_sec=3,
        random_stage_delay=0,
        unlimited_time=False,
        race_time_sec=60,
        overtime_sec=0,
        ruleset_id="nonexistent",
    )
    unknown_resp = await authed_client.post(
        "/raceformats",
        content=unknown_ruleset_req.SerializeToString(),
        headers=_PB_HEADER,
    )
    assert unknown_resp.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT
    assert await RaceFormat.all().count() == 0

    blank_name_req = http_pb2.RaceFormatRequest(
        name="   ",
        stage_time_sec=3,
        random_stage_delay=0,
        unlimited_time=False,
        race_time_sec=60,
        overtime_sec=0,
        ruleset_id="demo_ruleset",
    )
    blank_name_resp = await authed_client.post(
        "/raceformats",
        content=blank_name_req.SerializeToString(),
        headers=_PB_HEADER,
    )
    assert blank_name_resp.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT
    assert await RaceFormat.all().count() == 0

    padded_req = http_pb2.RaceFormatRequest(
        name="  Padded Sprint  ",
        stage_time_sec=3,
        random_stage_delay=0,
        unlimited_time=False,
        race_time_sec=60,
        overtime_sec=-1,
        ruleset_id="  demo_ruleset  ",
    )
    padded_resp = await authed_client.post(
        "/raceformats",
        content=padded_req.SerializeToString(),
        headers=_PB_HEADER,
    )
    assert padded_resp.status_code == HTTPStatusCodes.CREATED
    created_padded = http_pb2.RaceFormatData.FromString(padded_resp.content)
    assert created_padded.name == "Padded Sprint"
    assert created_padded.ruleset_id == "demo_ruleset"
    assert created_padded.overtime_sec == -1


async def test_raceformat_routes_enforce_rbac(client: AsyncClient) -> None:
    """Ruleset and raceformat routes return 403 without READ/WRITE_RACEFORMAT."""
    ctx.ruleset_registry.register(_DemoRuleset)
    await _login_restricted_user(client, ())

    assert (await client.get("/rulesets")).status_code == HTTPStatusCodes.FORBIDDEN
    assert (
        await client.get("/rulesets/demo_ruleset/form")
    ).status_code == HTTPStatusCodes.FORBIDDEN
    assert (await client.get("/raceformats")).status_code == HTTPStatusCodes.FORBIDDEN
    assert (
        await client.get("/raceformats/1/form")
    ).status_code == HTTPStatusCodes.FORBIDDEN

    req_bytes = http_pb2.RaceFormatRequest(
        name="Test",
        stage_time_sec=3,
        random_stage_delay=0,
        unlimited_time=False,
        race_time_sec=60,
        overtime_sec=0,
        ruleset_id="demo_ruleset",
    ).SerializeToString()
    assert (
        await client.post("/raceformats", content=req_bytes, headers=_PB_HEADER)
    ).status_code == HTTPStatusCodes.FORBIDDEN
    assert (
        await client.put("/raceformats/1", content=req_bytes, headers=_PB_HEADER)
    ).status_code == HTTPStatusCodes.FORBIDDEN


async def test_create_timer_resolves_dynamic_choice_provider_once(
    authed_client: AsyncClient,
) -> None:
    """POST /timers resolves dynamic ChoiceProviders once across form and manager."""
    provider_calls = 0

    async def _scan_ports() -> tuple[FieldChoice[str], ...]:
        nonlocal provider_calls
        provider_calls += 1
        return (
            FieldChoice("USB 0", "/dev/ttyUSB0"),
            FieldChoice("USB 1", "/dev/ttyUSB1"),
        )

    @field_schema
    class _DynamicTimerConfig(TimerConfig):
        port: str = choice_field(
            display_name_key=LocalizationKey("serial_port"),
            choices=_scan_ports,
            allow_custom=False,
        )

    @final
    class _DynamicTimerInterface:
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="dynamic_choice_timer",
            display_name_key=LocalizationKey("dynamic_choice_timer_name"),
            config_fields=_DynamicTimerConfig,
            timer_settings=EmptyTimerSettings,
            node_settings=EmptyNodeSettings,
        )

        def __init__(self, config: _DynamicTimerConfig, emitter: TimerEmitter) -> None:
            self.config = config
            self._emitter = emitter
            self._status = ConnectionStatus.DISCONNECTED
            self._timer_settings = EmptyTimerSettings()
            self._nodes: tuple[EmptyNodeSettings, ...] = ()

        @property
        def connection_status(self) -> ConnectionStatus:
            return self._status

        @property
        def timer_settings(self) -> EmptyTimerSettings:
            return self._timer_settings

        @property
        def nodes(self) -> tuple[EmptyNodeSettings, ...]:
            return self._nodes

        async def start(self) -> None:
            self._status = ConnectionStatus.CONNECTED

        async def shutdown(self) -> None:
            self._status = ConnectionStatus.DISCONNECTED

        async def apply_timer_settings(
            self, settings: EmptyTimerSettings, changed: frozenset[str]
        ) -> None:
            _ = (settings, changed)

        async def apply_node_settings(
            self, node_index: int, settings: EmptyNodeSettings, changed: frozenset[str]
        ) -> None:
            _ = (node_index, settings, changed)

    ctx.timer_registry.register(_DynamicTimerInterface)
    ctx.timer_manager.start()

    try:
        req = http_pb2.CreateTimerRequest(
            uid="dynamic_choice_timer",
            config=ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(
                        name="port", value=ui_pb2.UIFormValue(option_id=1)
                    ),
                ]
            ),
        )
        resp = await authed_client.post(
            "/timers", content=req.SerializeToString(), headers=_PB_HEADER
        )
        assert resp.status_code == HTTPStatusCodes.CREATED
        assert provider_calls == 1
    finally:
        await ctx.timer_manager.shutdown()


async def test_create_timer_validates_config_once_and_rejects_missing_required(
    authed_client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /timers validates config once and returns 422 on missing required fields."""
    validate_calls = 0

    def _counting_validate(
        schema: type[FieldSchema] | FieldSchema,
        values: Mapping[str, object],
        *,
        resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
    ) -> dict[str, FieldValue | None]:
        nonlocal validate_calls
        validate_calls += 1
        return validate_schema_values(schema, values, resolved_choices=resolved_choices)

    monkeypatch.setattr(tm_mod, "validate_schema_values", _counting_validate)
    monkeypatch.setattr(proj_mod, "validate_schema_values", _counting_validate)

    ctx.timer_registry.register(_DemoTimerInterface)
    ctx.timer_manager.start()

    try:
        missing_port_req = http_pb2.CreateTimerRequest(
            uid="demo_timer",
            config=ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(
                        name="baud_rate", value=ui_pb2.UIFormValue(number=115200.0)
                    ),
                ]
            ),
        )
        missing_resp = await authed_client.post(
            "/timers",
            content=missing_port_req.SerializeToString(),
            headers=_PB_HEADER,
        )
        assert missing_resp.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT
        assert validate_calls == 1

        validate_calls = 0
        valid_req = http_pb2.CreateTimerRequest(
            uid="demo_timer",
            config=ui_pb2.UIFormSubmission(
                entries=[
                    ui_pb2.UIFormEntry(
                        name="port", value=ui_pb2.UIFormValue(option_id=0)
                    ),
                ]
            ),
        )
        ok_resp = await authed_client.post(
            "/timers", content=valid_req.SerializeToString(), headers=_PB_HEADER
        )
        assert ok_resp.status_code == HTTPStatusCodes.CREATED
        assert validate_calls == 1
    finally:
        await ctx.timer_manager.shutdown()
