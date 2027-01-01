"""HTTP REST API route tests."""

from typing import TYPE_CHECKING

import pytest
from pulsarity._core._protobuf import database_pb2, http_pb2
from pulsarity._core._protobuf.ui_pb2 import (
    UIButtonFields,
    UIData,
    UIElementTrees,
    UIETreeMapping,
    UIMarkdownFields,
    UIPages,
    UIValueFields,
    UIValueUpdateRequest,
)
from pulsarity._core.database.event.pilot import Pilot
from pulsarity._core.fields import (
    BoolFieldSpec,
    ChoiceFieldSpec,
    DateFieldSpec,
    DatetimeFieldSpec,
    FieldChoice,
    IntFieldSpec,
    StrFieldSpec,
    TextFormat,
    TimeFieldSpec,
)
from pulsarity._core.user_interface.elements import (
    UIButtonField,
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
)
from pulsarity._core.webserver._status_codes import HTTPStatusCodes

if TYPE_CHECKING:
    from httpx2 import AsyncClient
    from pulsarity._core.database.event.heat import Heat
    from pulsarity._core.database.event.raceclass import RaceClass
    from pulsarity._core.database.event.raceevent import RaceEvent
    from pulsarity._core.database.event.round import Round

_PB_HEADER = {"Content-Type": "application/x-protobuf"}


async def _login_and_get_reset_flag(
    client: AsyncClient, user_creds: tuple[str, str]
) -> bool:
    """Post credentials to /login, assert 200 OK, and return password_reset_required."""
    message = http_pb2.LoginRequest(username=user_creds[0], password=user_creds[1])
    response = await client.post(
        "/login", content=message.SerializeToString(), headers=_PB_HEADER
    )
    assert response.status_code == HTTPStatusCodes.OK

    data = http_pb2.LoginResponse.FromString(response.content)
    return data.password_reset_required


async def test_webserver_login_valid_requires_initial_reset(
    client: AsyncClient, user_creds: tuple[str, str]
) -> None:
    """Logging in with default credentials succeeds and flags password reset."""
    reset_required = await _login_and_get_reset_flag(client, user_creds)
    assert reset_required is True


async def test_login_missing_protobuf_header_returns_415(
    client: AsyncClient, user_creds: tuple[str, str]
) -> None:
    """Posting to /login without application/x-protobuf returns 415."""
    message = http_pb2.LoginRequest(username=user_creds[0], password=user_creds[1])
    response = await client.post("/login", content=message.SerializeToString())
    assert response.status_code == HTTPStatusCodes.UNSUPPORTED_MEDIA_TYPE


async def test_webserver_login_invalid_credentials_returns_401(
    client: AsyncClient, user_creds: tuple[str, str]
) -> None:
    """Posting invalid credentials to /login returns 401."""
    message = http_pb2.LoginRequest(username=user_creds[0], password="wrong_password")
    response = await client.post(
        "/login", content=message.SerializeToString(), headers=_PB_HEADER
    )
    assert response.status_code == HTTPStatusCodes.UNAUTHORIZED


async def test_password_reset_wrong_old_password_returns_401(
    authed_client: AsyncClient, user_creds: tuple[str, str]
) -> None:
    """Resetting a password with the wrong old password returns 401."""
    wrong_password = "wrong-old-password"
    assert wrong_password != user_creds[1]

    message = http_pb2.ResetPasswordRequest(
        old_password=wrong_password, new_password="foo"
    )
    response = await authed_client.post(
        "/reset-password", content=message.SerializeToString(), headers=_PB_HEADER
    )
    assert response.status_code == HTTPStatusCodes.UNAUTHORIZED


async def test_password_reset_valid_clears_reset_required_flag(
    client: AsyncClient, user_creds: tuple[str, str]
) -> None:
    """Resetting password with valid old password succeeds and clears reset flag."""
    new_password = "foo"
    assert await _login_and_get_reset_flag(client, user_creds) is True

    message = http_pb2.ResetPasswordRequest(
        old_password=user_creds[1], new_password=new_password
    )
    response = await client.post(
        "/reset-password", content=message.SerializeToString(), headers=_PB_HEADER
    )
    assert response.status_code == HTTPStatusCodes.OK

    assert await _login_and_get_reset_flag(client, (user_creds[0], new_password)) is (
        False
    )


async def test_password_reset_unauthenticated_returns_401(
    client: AsyncClient, user_creds: tuple[str, str]
) -> None:
    """Posting to /reset-password while unauthenticated returns 401."""
    message = http_pb2.ResetPasswordRequest(
        old_password=user_creds[1], new_password="foo"
    )
    response = await client.post(
        "/reset-password", content=message.SerializeToString(), headers=_PB_HEADER
    )
    assert response.status_code == HTTPStatusCodes.UNAUTHORIZED


@pytest.mark.parametrize(
    "path",
    [
        pytest.param("/pilots/1", id="missing-pilot"),
        pytest.param("/events/1", id="missing-event"),
        pytest.param("/raceclasses/1", id="missing-raceclass"),
        pytest.param("/rounds/1", id="missing-round"),
        pytest.param("/heats/1", id="missing-heat"),
    ],
)
async def test_get_missing_resource_returns_no_content(
    authed_client: AsyncClient, path: str
) -> None:
    """Fetching a non-existent resource by ID returns 204 NO_CONTENT."""
    response = await authed_client.get(path)
    assert response.status_code == HTTPStatusCodes.NO_CONTENT


async def test_get_pilot(authed_client: AsyncClient) -> None:
    """GET /pilots/{id} returns each persisted pilot's protobuf payload."""
    await Pilot.bulk_create([Pilot(callsign="foo"), Pilot(callsign="bar")])

    response1 = await authed_client.get("/pilots/1")
    assert response1.status_code == HTTPStatusCodes.OK
    pilot1 = database_pb2.Pilot.FromString(response1.content)
    assert pilot1.id == 1
    assert pilot1.display_callsign == "foo"

    response2 = await authed_client.get("/pilots/2")
    assert response2.status_code == HTTPStatusCodes.OK
    pilot2 = database_pb2.Pilot.FromString(response2.content)
    assert pilot2.id == 2
    assert pilot2.display_callsign == "bar"


async def test_get_pilots(authed_client: AsyncClient) -> None:
    """GET /pilots returns all persisted pilots."""
    await Pilot.bulk_create([Pilot(callsign="foo"), Pilot(callsign="bar")])

    response = await authed_client.get("/pilots")
    assert response.status_code == HTTPStatusCodes.OK

    pilots = database_pb2.Pilots.FromString(response.content).pilots
    assert [p.display_callsign for p in pilots] == ["foo", "bar"]


async def test_get_pilots_pagination_and_validation(authed_client: AsyncClient) -> None:
    """GET /pilots supports cursor/limit coercion and rejects invalid parameters."""
    await Pilot.bulk_create(
        [Pilot(callsign="alpha"), Pilot(callsign="beta"), Pilot(callsign="gamma")]
    )

    page = await authed_client.get("/pilots?cursor=1&limit=1")
    assert page.status_code == HTTPStatusCodes.OK
    pilots = database_pb2.Pilots.FromString(page.content).pilots
    assert [(p.id, p.display_callsign) for p in pilots] == [(2, "beta")]

    bad_type = await authed_client.get("/pilots?limit=abc")
    assert bad_type.status_code == HTTPStatusCodes.BAD_REQUEST

    bad_limit = await authed_client.get("/pilots?limit=0")
    assert bad_limit.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT

    bad_cursor = await authed_client.get("/pilots?cursor=-1")
    assert bad_cursor.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT

    bad_lookup = await authed_client.get("/pilots/0")
    assert bad_lookup.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT


async def test_get_event(authed_client: AsyncClient, basic_event: RaceEvent) -> None:
    """GET /events/{id} returns the matching race event."""
    response = await authed_client.get("/events/1")
    assert response.status_code == HTTPStatusCodes.OK

    event = database_pb2.RaceEvent.FromString(response.content)
    assert event.id == basic_event.id
    assert event.name == basic_event.name


async def test_get_events(authed_client: AsyncClient, basic_event: RaceEvent) -> None:
    """GET /events returns all race events."""
    response = await authed_client.get("/events")
    assert response.status_code == HTTPStatusCodes.OK

    events = database_pb2.RaceEvents.FromString(response.content).events
    assert len(events) == 1
    assert events[0].id == basic_event.id
    assert events[0].name == basic_event.name


async def test_get_raceclass(
    authed_client: AsyncClient, basic_raceclass: RaceClass
) -> None:
    """GET /raceclasses/{id} returns the matching raceclass."""
    response = await authed_client.get("/raceclasses/1")
    assert response.status_code == HTTPStatusCodes.OK

    raceclass = database_pb2.RaceClass.FromString(response.content)
    assert raceclass.id == basic_raceclass.id
    assert raceclass.name == basic_raceclass.name


async def test_get_event_raceclasses(
    authed_client: AsyncClient, basic_raceclass: RaceClass
) -> None:
    """GET /events/{id}/raceclasses returns raceclasses belonging to the event."""
    response = await authed_client.get("/events/1/raceclasses")
    assert response.status_code == HTTPStatusCodes.OK

    raceclasses = database_pb2.RaceClasses.FromString(response.content).raceclasses
    assert len(raceclasses) == 1
    assert raceclasses[0].id == basic_raceclass.id
    assert raceclasses[0].name == basic_raceclass.name


async def test_get_round(authed_client: AsyncClient, basic_round: Round) -> None:
    """GET /rounds/{id} returns the matching round."""
    response = await authed_client.get("/rounds/1")
    assert response.status_code == HTTPStatusCodes.OK

    round_ = database_pb2.Round.FromString(response.content)
    assert round_.id == basic_round.id
    assert round_.round_num == basic_round.round_num


async def test_get_raceclass_rounds(
    authed_client: AsyncClient, basic_round: Round
) -> None:
    """GET /raceclasses/{id}/rounds returns rounds belonging to the raceclass."""
    response = await authed_client.get("/raceclasses/1/rounds")
    assert response.status_code == HTTPStatusCodes.OK

    rounds = database_pb2.Rounds.FromString(response.content).rounds
    assert len(rounds) == 1
    assert rounds[0].id == basic_round.id
    assert rounds[0].round_num == basic_round.round_num


async def test_get_heat(authed_client: AsyncClient, basic_heat: Heat) -> None:
    """GET /heats/{id} returns the matching heat."""
    response = await authed_client.get("/heats/1")
    assert response.status_code == HTTPStatusCodes.OK

    heat = database_pb2.Heat.FromString(response.content)
    assert heat.id == basic_heat.id
    assert heat.heat_num == basic_heat.heat_num


async def test_get_round_heats(authed_client: AsyncClient, basic_heat: Heat) -> None:
    """GET /rounds/{id}/heats returns heats belonging to the round."""
    response = await authed_client.get("/rounds/1/heats")
    assert response.status_code == HTTPStatusCodes.OK

    heats = database_pb2.Heats.FromString(response.content).heats
    assert len(heats) == 1
    assert heats[0].id == basic_heat.id
    assert heats[0].heat_num == basic_heat.heat_num


@pytest.mark.parametrize(
    "path",
    [
        pytest.param("/etree-mappings", id="etree-mappings"),
        pytest.param("/etrees", id="etrees"),
        pytest.param("/markdown-fields", id="markdown-fields"),
        pytest.param("/button-fields", id="button-fields"),
        pytest.param("/value-fields", id="value-fields"),
        pytest.param("/ui-pages", id="ui-pages"),
        pytest.param("/all-elements", id="all-elements"),
    ],
)
async def test_ui_routes_reject_unauthenticated(client: AsyncClient, path: str) -> None:
    """UI metadata routes return 401 UNAUTHORIZED when unauthenticated."""
    response = await client.get(path)
    assert response.status_code == HTTPStatusCodes.UNAUTHORIZED


async def test_get_etree_mappings_empty_and_populated(
    authed_client: AsyncClient,
) -> None:
    """GET /etree-mappings returns empty initially and page-to-tree mappings."""
    empty_resp = await authed_client.get("/etree-mappings")
    assert empty_resp.status_code == HTTPStatusCodes.OK
    assert len(UIETreeMapping.FromString(empty_resp.content).mapping) == 0

    tree = UIElementTree(auto_register=True)
    tree.map_to_page("foo")
    tree.map_to_page("bar")

    resp = await authed_client.get("/etree-mappings")
    assert resp.status_code == HTTPStatusCodes.OK
    mapping = UIETreeMapping.FromString(resp.content).mapping
    assert set(mapping.keys()) == {"foo", "bar"}
    assert list(mapping["foo"].element_ids) == [tree.uid]
    assert list(mapping["bar"].element_ids) == [tree.uid]


async def test_get_etrees_empty_and_populated(authed_client: AsyncClient) -> None:
    """GET /etrees returns empty initially and registered UIElementTree IDs."""
    empty_resp = await authed_client.get("/etrees")
    assert empty_resp.status_code == HTTPStatusCodes.OK
    assert len(UIElementTrees.FromString(empty_resp.content).etrees) == 0

    tree1 = UIElementTree(auto_register=True)
    tree2 = UIElementTree(auto_register=True)

    resp = await authed_client.get("/etrees")
    assert resp.status_code == HTTPStatusCodes.OK
    etrees = UIElementTrees.FromString(resp.content).etrees
    assert {e.element_id for e in etrees} == {tree1.uid, tree2.uid}


async def test_get_markdown_fields_empty_and_populated(
    authed_client: AsyncClient,
) -> None:
    """GET /markdown-fields returns registered markdown fields."""
    empty_resp = await authed_client.get("/markdown-fields")
    assert empty_resp.status_code == HTTPStatusCodes.OK
    assert len(UIMarkdownFields.FromString(empty_resp.content).fields) == 0

    field1 = UIMarkdownField("foo", auto_register=True)
    field2 = UIMarkdownField("bar", auto_register=True)

    resp = await authed_client.get("/markdown-fields")
    assert resp.status_code == HTTPStatusCodes.OK
    fields = UIMarkdownFields.FromString(resp.content).fields
    assert {f.element_id for f in fields} == {field1.uid, field2.uid}
    assert {f.text.literal for f in fields} == {"foo", "bar"}


async def test_get_button_fields_empty_and_populated(
    authed_client: AsyncClient,
) -> None:
    """GET /button-fields returns registered button fields."""
    empty_resp = await authed_client.get("/button-fields")
    assert empty_resp.status_code == HTTPStatusCodes.OK
    assert len(UIButtonFields.FromString(empty_resp.content).fields) == 0

    field1 = UIButtonField("foo", lambda: None, auto_register=True)
    field2 = UIButtonField("bar", lambda: None, auto_register=True)

    resp = await authed_client.get("/button-fields")
    assert resp.status_code == HTTPStatusCodes.OK
    fields = UIButtonFields.FromString(resp.content).fields
    assert {f.element_id for f in fields} == {field1.uid, field2.uid}
    assert {f.text.literal for f in fields} == {"foo", "bar"}


async def test_get_value_fields_empty_and_populated(
    authed_client: AsyncClient,
) -> None:
    """GET /value-fields returns all registered value field variants."""
    empty_resp = await authed_client.get("/value-fields")
    assert empty_resp.status_code == HTTPStatusCodes.OK
    assert len(UIValueFields.FromString(empty_resp.content).fields) == 0

    init_fields: list[UIValueField] = [
        UITextField(spec=StrFieldSpec(display_name="Text"), auto_register=True),
        UITextField(
            spec=StrFieldSpec(display_name="Password", text_format=TextFormat.PASSWORD),
            auto_register=True,
        ),
        UITextField(
            spec=StrFieldSpec(display_name="Email", text_format=TextFormat.EMAIL),
            auto_register=True,
        ),
        UITextField(
            spec=StrFieldSpec(display_name="URL", text_format=TextFormat.URL),
            auto_register=True,
        ),
        UITextField(
            spec=StrFieldSpec(display_name="Tel", text_format=TextFormat.TEL),
            auto_register=True,
        ),
        UINumberField(spec=IntFieldSpec(display_name="Number"), auto_register=True),
        UINumberField(
            spec=IntFieldSpec(display_name="Range", min=0, max=100, use_slider=True),
            auto_register=True,
        ),
        UIBoolField(spec=BoolFieldSpec(display_name="Checkbox"), auto_register=True),
        UITemporalField(
            spec=DatetimeFieldSpec(display_name="Datetime"), auto_register=True
        ),
        UITemporalField(spec=DateFieldSpec(display_name="Date"), auto_register=True),
        UITemporalField(spec=TimeFieldSpec(display_name="Time"), auto_register=True),
        UISelectField(
            spec=ChoiceFieldSpec(display_name="Select", choices=(), value_type=str),
            auto_register=True,
        ),
    ]

    resp = await authed_client.get("/value-fields")
    assert resp.status_code == HTTPStatusCodes.OK
    decoded_fields = UIValueFields.FromString(resp.content).fields
    assert len(decoded_fields) == len(init_fields)
    assert {f.element_id for f in decoded_fields} == {f.uid for f in init_fields}
    assert {f.field_type for f in decoded_fields} == {f.field_type for f in init_fields}


async def test_get_ui_pages_empty_and_populated(authed_client: AsyncClient) -> None:
    """GET /ui-pages returns registered UI pages."""
    empty_resp = await authed_client.get("/ui-pages")
    assert empty_resp.status_code == HTTPStatusCodes.OK
    assert len(UIPages.FromString(empty_resp.content).pages) == 0

    UIPage("foo", auto_register=True)
    UIPage("bar", auto_register=True)

    resp = await authed_client.get("/ui-pages")
    assert resp.status_code == HTTPStatusCodes.OK
    pages = UIPages.FromString(resp.content).pages
    assert {p.name for p in pages} == {"foo", "bar"}


async def test_get_all_elements_aggregates_registered_ui_data(
    authed_client: AsyncClient,
) -> None:
    """GET /all-elements aggregates mappings, trees, markdown, buttons, and values."""
    tree = UIElementTree(auto_register=True)
    tree.map_to_page("home")
    md = UIMarkdownField("hello", auto_register=True)
    btn = UIButtonField("run", lambda: None, auto_register=True)
    val = UITextField(
        spec=StrFieldSpec(display_name="Code"), default="abc", auto_register=True
    )

    resp = await authed_client.get("/all-elements")
    assert resp.status_code == HTTPStatusCodes.OK

    ui_data = UIData.FromString(resp.content)
    assert list(ui_data.mappings.mapping["home"].element_ids) == [tree.uid]
    assert [e.element_id for e in ui_data.etrees.etrees] == [tree.uid]
    assert [f.element_id for f in ui_data.markdown.fields] == [md.uid]
    assert [f.element_id for f in ui_data.buttons.fields] == [btn.uid]
    assert [f.element_id for f in ui_data.values.fields] == [val.uid]


async def test_ui_writeback_routes_reject_unauthenticated(client: AsyncClient) -> None:
    """Writeback routes return 401 UNAUTHORIZED when unauthenticated."""
    payload = UIValueUpdateRequest(text="hello").SerializeToString()

    unauth_val = await client.post(
        "/value-fields/0", content=payload, headers=_PB_HEADER
    )
    assert unauth_val.status_code == HTTPStatusCodes.UNAUTHORIZED

    unauth_btn = await client.post("/button-fields/0/trigger")
    assert unauth_btn.status_code == HTTPStatusCodes.UNAUTHORIZED


async def test_ui_writeback_routes_handle_missing_and_forbidden(
    authed_client: AsyncClient,
) -> None:
    """Writeback routes return 404 for missing IDs and 403 for restricted elements."""
    payload = UIValueUpdateRequest(text="hello").SerializeToString()

    missing_val = await authed_client.post(
        "/value-fields/9999", content=payload, headers=_PB_HEADER
    )
    assert missing_val.status_code == HTTPStatusCodes.NOT_FOUND

    missing_btn = await authed_client.post("/button-fields/9999/trigger")
    assert missing_btn.status_code == HTTPStatusCodes.NOT_FOUND

    gated_val = UITextField(
        spec=StrFieldSpec(display_name="Secret"),
        permission="custom.restricted",
        auto_register=True,
    )
    gated_btn = UIButtonField(
        "Secret Btn",
        lambda: None,
        permission="custom.restricted",
        auto_register=True,
    )

    forbidden_val = await authed_client.post(
        f"/value-fields/{gated_val.uid}", content=payload, headers=_PB_HEADER
    )
    assert forbidden_val.status_code == HTTPStatusCodes.FORBIDDEN

    forbidden_btn = await authed_client.post(f"/button-fields/{gated_btn.uid}/trigger")
    assert forbidden_btn.status_code == HTTPStatusCodes.FORBIDDEN


async def test_post_value_field_updates_validates_and_invokes_callback(
    authed_client: AsyncClient,
) -> None:
    """POST /value-fields/{id} supports 0-indexed IDs, validation, and callbacks."""
    seen: list[object] = []
    text_field = UITextField(
        spec=StrFieldSpec(display_name="Callsign", max_length=5),
        default="init",
        on_change=seen.append,
        auto_register=True,
    )
    select_field = UISelectField(
        spec=ChoiceFieldSpec(
            display_name="Band",
            choices=(FieldChoice("Raceband", "R"), FieldChoice("Fatshark", "F")),
            value_type=str,
        ),
        auto_register=True,
    )

    ok_resp = await authed_client.post(
        f"/value-fields/{text_field.uid}",
        content=UIValueUpdateRequest(text="alpha").SerializeToString(),
        headers=_PB_HEADER,
    )
    assert ok_resp.status_code == HTTPStatusCodes.NO_CONTENT
    assert text_field.value == "alpha"
    assert seen == ["alpha"]

    bad_len = await authed_client.post(
        f"/value-fields/{text_field.uid}",
        content=UIValueUpdateRequest(text="too-long").SerializeToString(),
        headers=_PB_HEADER,
    )
    assert bad_len.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT
    assert "at most 5" in bad_len.text
    assert text_field.value == "alpha"

    empty_resp = await authed_client.post(
        f"/value-fields/{text_field.uid}",
        content=UIValueUpdateRequest().SerializeToString(),
        headers=_PB_HEADER,
    )
    assert empty_resp.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT

    select_resp = await authed_client.post(
        f"/value-fields/{select_field.uid}",
        content=UIValueUpdateRequest(option_id=1).SerializeToString(),
        headers=_PB_HEADER,
    )
    assert select_resp.status_code == HTTPStatusCodes.NO_CONTENT
    assert select_field.value == "F"


async def test_post_button_field_trigger_executes_and_rejects_disabled(
    authed_client: AsyncClient,
) -> None:
    """POST /button-fields/{id}/trigger executes callback or returns 422 if disabled."""
    clicks = 0

    async def on_click() -> None:
        nonlocal clicks
        clicks += 1

    button = UIButtonField("Calibrate", on_click, auto_register=True)

    resp = await authed_client.post(f"/button-fields/{button.uid}/trigger")
    assert resp.status_code == HTTPStatusCodes.NO_CONTENT
    assert clicks == 1

    button.set_disabled(True)
    disabled_resp = await authed_client.post(f"/button-fields/{button.uid}/trigger")
    assert disabled_resp.status_code == HTTPStatusCodes.UNPROCESSABLE_CONTENT
    assert "disabled" in disabled_resp.text
    assert clicks == 1
