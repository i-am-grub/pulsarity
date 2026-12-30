"""Requirement-driven unit tests for HTTP route request, query, and path models."""

import uuid
from typing import Any

import pytest
from pulsarity._core._protobuf import http_pb2, ui_pb2
from pulsarity._core.webserver.routes._models import (
    CreateTimerRequest,
    LocalizationPack,
    LoginRequest,
    LookupParams,
    PaginationParams,
    RaceFormatRequest,
    ReorderTimersRequest,
    ResetPasswordRequest,
    TimerIdParams,
    UidParams,
    UIElementParams,
    UIValueUpdateRequest,
)


def _untyped(value: object) -> Any:
    """Bypass static typing for negative runtime type-validation tests."""
    return value


def test_login_and_reset_password_requests_roundtrip_and_validate() -> None:
    """LoginRequest and ResetPasswordRequest decode protobufs and check string types."""
    login_bytes = http_pb2.LoginRequest(
        username="pilot", password="secret"
    ).SerializeToString()
    login_req = LoginRequest.from_protobuf(login_bytes)
    assert login_req == LoginRequest(username="pilot", password="secret")

    reset_bytes = http_pb2.ResetPasswordRequest(
        old_password="old", new_password="new"
    ).SerializeToString()
    reset_req = ResetPasswordRequest.from_protobuf(reset_bytes)
    assert reset_req == ResetPasswordRequest(old_password="old", new_password="new")

    with pytest.raises(TypeError, match="username must be a str"):
        LoginRequest(username=_untyped(123), password="secret")

    with pytest.raises(TypeError, match="password must be a str"):
        LoginRequest(username="pilot", password=_untyped(None))

    with pytest.raises(TypeError, match="old_password must be a str"):
        ResetPasswordRequest(old_password=_untyped(123), new_password="new")

    with pytest.raises(TypeError, match="new_password must be a str"):
        ResetPasswordRequest(old_password="old", new_password=_untyped(False))


def test_scalar_route_models_accept_valid_boundaries() -> None:
    """Scalar path and query models accept valid boundary values."""
    assert LookupParams(id=1).id == 1

    default_page = PaginationParams()
    assert default_page.cursor == 0
    assert default_page.limit == 10

    min_page = PaginationParams(cursor=0, limit=1)
    assert min_page.cursor == 0
    assert min_page.limit == 1

    assert UIElementParams(id=0).id == 0
    assert LocalizationPack(key="en-us").key == "en-us"


@pytest.mark.parametrize(
    ("factory", "exc_type", "match"),
    [
        pytest.param(
            lambda: LookupParams(id=0), ValueError, "id must be >= 1", id="lookup-zero"
        ),
        pytest.param(
            lambda: LookupParams(id=-3), ValueError, "id must be >= 1", id="lookup-neg"
        ),
        pytest.param(
            lambda: LookupParams(id=True),
            TypeError,
            "id must be an int",
            id="lookup-bool",
        ),
        pytest.param(
            lambda: LookupParams(id=_untyped("1")),
            TypeError,
            "id must be an int",
            id="lookup-str",
        ),
        pytest.param(
            lambda: PaginationParams(cursor=-1),
            ValueError,
            "cursor must be >= 0",
            id="cursor-neg",
        ),
        pytest.param(
            lambda: PaginationParams(cursor=True),
            TypeError,
            "cursor must be an int",
            id="cursor-bool",
        ),
        pytest.param(
            lambda: PaginationParams(limit=0),
            ValueError,
            "limit must be >= 1",
            id="limit-zero",
        ),
        pytest.param(
            lambda: PaginationParams(limit=-5),
            ValueError,
            "limit must be >= 1",
            id="limit-neg",
        ),
        pytest.param(
            lambda: PaginationParams(limit=False),
            TypeError,
            "limit must be an int",
            id="limit-bool",
        ),
        pytest.param(
            lambda: UIElementParams(id=-1),
            ValueError,
            "id must be >= 0",
            id="ui-neg",
        ),
        pytest.param(
            lambda: UIElementParams(id=True),
            TypeError,
            "id must be an int",
            id="ui-bool",
        ),
        pytest.param(
            lambda: LocalizationPack(key=_untyped(42)),
            TypeError,
            "key must be a str",
            id="loc-non-str",
        ),
    ],
)
def test_scalar_route_models_reject_invalid_values(
    factory: Any,
    exc_type: type[Exception],
    match: str,
) -> None:
    """Scalar path and query models reject out-of-range and wrong-type inputs."""
    with pytest.raises(exc_type, match=match):
        factory()


def test_ui_value_update_request_validates_non_empty_oneof() -> None:
    """UIValueUpdateRequest accepts populated oneofs and rejects empty payloads."""
    valid_msg = ui_pb2.UIValueUpdateRequest(text="hello")
    parsed = UIValueUpdateRequest.from_protobuf(valid_msg.SerializeToString())
    assert parsed.message.text == "hello"

    empty_bytes = ui_pb2.UIValueUpdateRequest().SerializeToString()
    with pytest.raises(ValueError, match="Value update payload is empty"):
        UIValueUpdateRequest.from_protobuf(empty_bytes)

    with pytest.raises(ValueError, match="Value update payload is empty"):
        UIValueUpdateRequest(message=ui_pb2.UIValueUpdateRequest())


def test_uid_and_timer_id_params_normalize_and_validate() -> None:
    """UidParams trims whitespace and TimerIdParams parses UUIDs once."""
    uid_param = UidParams(uid="  demo_timer  ")
    assert uid_param.uid == "demo_timer"

    with pytest.raises(ValueError, match="uid must not be empty"):
        UidParams(uid="   ")

    with pytest.raises(TypeError, match="uid must be a str"):
        UidParams(uid=_untyped(123))

    raw_uuid = str(uuid.uuid4())
    timer_param = TimerIdParams(id=raw_uuid)
    assert timer_param.timer_uuid == uuid.UUID(raw_uuid)

    with pytest.raises(ValueError, match="badly formed hexadecimal UUID"):
        TimerIdParams(id="not-a-uuid")

    with pytest.raises(TypeError, match="id must be a str"):
        TimerIdParams(id=_untyped(123))


def test_create_and_reorder_timer_requests() -> None:
    """CreateTimerRequest normalizes uid and ReorderTimersRequest parses UUID tuples."""
    create_bytes = http_pb2.CreateTimerRequest(
        uid="  sinusoidal  ",
        config=ui_pb2.UIFormSubmission(),
    ).SerializeToString()
    created = CreateTimerRequest.from_protobuf(create_bytes)
    assert created.uid == "sinusoidal"

    with pytest.raises(ValueError, match="uid must not be empty"):
        CreateTimerRequest.from_protobuf(
            http_pb2.CreateTimerRequest(uid="  ").SerializeToString()
        )

    with pytest.raises(TypeError, match="uid must be a str"):
        CreateTimerRequest(uid=_untyped(None), config=ui_pb2.UIFormSubmission())

    uid_1 = uuid.uuid4()
    uid_2 = uuid.uuid4()
    reorder_bytes = http_pb2.ReorderTimersRequest(
        timer_ids=[str(uid_1), str(uid_2)]
    ).SerializeToString()
    reordered = ReorderTimersRequest.from_protobuf(reorder_bytes)
    assert reordered.timer_ids == (uid_1, uid_2)

    with pytest.raises(ValueError, match="badly formed hexadecimal UUID"):
        ReorderTimersRequest.from_protobuf(
            http_pb2.ReorderTimersRequest(timer_ids=["bad-uuid"]).SerializeToString()
        )


def test_race_format_request_validates_boundaries_and_normalizes_strings() -> None:
    """RaceFormatRequest accepts boundary values and trims name and ruleset_id."""
    max_name = " " + ("n" * 80) + " "
    max_ruleset = " " + ("r" * 32) + " "
    payload = http_pb2.RaceFormatRequest(
        name=max_name,
        stage_time_sec=0,
        random_stage_delay=0,
        unlimited_time=True,
        race_time_sec=0,
        overtime_sec=-1,
        ruleset_id=max_ruleset,
    ).SerializeToString()

    req = RaceFormatRequest.from_protobuf(payload)
    assert req.name == "n" * 80
    assert req.ruleset_id == "r" * 32
    assert req.overtime_sec == -1


@pytest.mark.parametrize(
    ("overrides", "exc_type", "match"),
    [
        pytest.param(
            {"name": ""}, ValueError, "name must not be empty", id="empty-name"
        ),
        pytest.param(
            {"name": "   "}, ValueError, "name must not be empty", id="blank-name"
        ),
        pytest.param({"name": "x" * 81}, ValueError, "at most 80", id="long-name"),
        pytest.param(
            {"name": _untyped(1)}, TypeError, "name must be a str", id="non-str-name"
        ),
        pytest.param(
            {"ruleset_id": "  "},
            ValueError,
            "ruleset_id must not be empty",
            id="blank-ruleset",
        ),
        pytest.param(
            {"ruleset_id": "r" * 33}, ValueError, "at most 32", id="long-ruleset"
        ),
        pytest.param(
            {"ruleset_id": _untyped(1)},
            TypeError,
            "ruleset_id must be a str",
            id="non-str-ruleset",
        ),
        pytest.param(
            {"stage_time_sec": -1},
            ValueError,
            "stage_time_sec must be >= 0",
            id="neg-stage",
        ),
        pytest.param(
            {"stage_time_sec": _untyped(True)},
            TypeError,
            "stage_time_sec must be an int",
            id="bool-stage",
        ),
        pytest.param(
            {"random_stage_delay": -1},
            ValueError,
            "random_stage_delay must be >= 0",
            id="neg-delay",
        ),
        pytest.param(
            {"unlimited_time": _untyped(1)},
            TypeError,
            "unlimited_time must be a bool",
            id="int-unlimited",
        ),
        pytest.param(
            {"race_time_sec": -1},
            ValueError,
            "race_time_sec must be >= 0",
            id="neg-race",
        ),
        pytest.param(
            {"overtime_sec": -2},
            ValueError,
            "overtime_sec must be >= -1",
            id="bad-overtime",
        ),
    ],
)
def test_race_format_request_rejects_invalid_fields(
    overrides: dict[str, Any], exc_type: type[Exception], match: str
) -> None:
    """RaceFormatRequest validates field types, lengths, and numeric bounds."""
    base: dict[str, Any] = {
        "name": "Sprint",
        "stage_time_sec": 3,
        "random_stage_delay": 0,
        "unlimited_time": False,
        "race_time_sec": 60,
        "overtime_sec": 0,
        "ruleset_id": "first_to_lap",
        "custom_fields": ui_pb2.UIFormSubmission(),
    }
    base.update(overrides)

    with pytest.raises(exc_type, match=match):
        RaceFormatRequest(**base)
