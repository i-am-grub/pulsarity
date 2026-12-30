"""HTTP Rest API Routes."""

import asyncio
import datetime as dt
import logging
import secrets
from enum import Enum
from typing import TYPE_CHECKING, Any
from uuid import UUID

import async_lru
import pulsarity_localization
from starlette.background import BackgroundTask, BackgroundTasks
from starlette.responses import Response
from starlette.routing import BaseRoute, Route
from starsessions import session
from tortoise.transactions import in_transaction

import pulsarity
from pulsarity._core import ctx
from pulsarity._core._protobuf import http_pb2, ui_pb2
from pulsarity._core.database.heat import Heat
from pulsarity._core.database.permission import SystemDefaultPerms
from pulsarity._core.database.pilot import Pilot
from pulsarity._core.database.raceclass import RaceClass
from pulsarity._core.database.raceevent import RaceEvent
from pulsarity._core.database.raceformat import RaceFormat, RulesetField
from pulsarity._core.database.round import Round
from pulsarity._core.database.user import User
from pulsarity._core.fields import (
    EnumFieldSpec,
    get_field_specs,
    has_dynamic_choices,
    resolve_schema_choices,
    validate_field_value,
)
from pulsarity._core.race.ruleset import RaceRulesetManager
from pulsarity._core.user_interface.elements import (
    UIButtonField,
    UIElementTree,
    UIMarkdownField,
)
from pulsarity._core.user_interface.pages import (
    UIPage,
)
from pulsarity._core.user_interface.projection import SchemaFormProjection
from pulsarity._core.user_interface.value_field import (
    UIValueField,
    apply_value_update_message,
)
from pulsarity._core.utils import config
from pulsarity._core.webserver._models import (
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
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._core.webserver._wrapper import (
    ProtobufResponse,
    UserValidationError,
    endpoint,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pulsarity._core.database._base import ProtobufValue
    from pulsarity._core.fields import FieldSpec
    from pulsarity._core.race.ruleset import RulesetCustomFields

logger = logging.getLogger(__name__)
rng = secrets.SystemRandom()


@endpoint(requires_auth=False)
async def check_auth() -> Response:
    """Check if a user is authenticated.

    :return: The user's authentication status
    """
    request = ctx.request_ctx.get()
    user_perms = ctx.user_permissions_ctx.get()
    auth_user = request.user

    user_info = http_pb2.UserInfo(
        authenticated=auth_user.is_authenticated,
        auth_id=auth_user.identity,
        username=auth_user.username,
        dispay_name=auth_user.display_name,
        permissions=user_perms,
    )
    response = http_pb2.AuthenticatedResponse(status=True, userinfo=user_info)

    return ProtobufResponse(response)


@endpoint(requires_auth=False, request_model=LoginRequest)
async def login(request: LoginRequest) -> Response:
    """Attempt to authenticate the user with the provided credentials."""
    loop = asyncio.get_running_loop()
    start = loop.time()
    evt = asyncio.Event()

    user = await User.get_by_username_prefetch(request.username)

    if user is not None and await user.verify_password(request.password):
        request_ = ctx.request_ctx.get()
        request_.session.update({"auth_id": user.auth_id.hex})
        session.regenerate_session_id(request_)

        logger.info("%s has been authenticated to the server", user.auth_id.hex)

        user_info = http_pb2.UserInfo(
            authenticated=True,
            auth_id=user.auth_id.hex,
            username=user.username,
            dispay_name=user.display_name,
            permissions=user.permissions,
        )

        response = http_pb2.LoginResponse(
            password_reset_required=user.reset_required,
            userinfo=user_info,
        )
        background = BackgroundTasks(
            (
                BackgroundTask(user.update_user_login_time),
                BackgroundTask(user.check_for_rehash, request.password),
            ),
        )

        loop.call_at(start + rng.uniform(0.2, 0.5), evt.set)
        await evt.wait()

        return ProtobufResponse(response, background=background)

    loop.call_at(start + rng.uniform(1.0, 2.0), evt.set)
    await evt.wait()

    return Response(status_code=HTTPStatusCodes.UNAUTHORIZED)


@endpoint()
async def logout() -> Response:
    """Logout the currently connected client."""
    auth_user = ctx.request_ctx.get().user
    logger.info("Logging out user %s", auth_user.identity)
    ctx.request_ctx.get().session.clear()
    return Response(status_code=HTTPStatusCodes.OK)


@endpoint(request_model=ResetPasswordRequest)
async def reset_password(request: ResetPasswordRequest) -> Response:
    """Resets the password for the client user."""
    if request.new_password == request.old_password:
        return Response(status_code=HTTPStatusCodes.BAD_REQUEST)

    start = ctx.evt_loop.time()
    evt = asyncio.Event()

    auth_user = ctx.request_ctx.get().user
    uuid = UUID(hex=auth_user.identity)

    if await User.verify_password_uuid(uuid, request.old_password):
        await User.update_user_password_and_status(uuid, request.new_password)

        logger.info("Password reset for %s completed", auth_user.identity)

        ctx.evt_loop.call_at(start + rng.uniform(0.2, 0.5), evt.set)
        await evt.wait()

        return Response(status_code=HTTPStatusCodes.OK)

    ctx.evt_loop.call_at(start + rng.uniform(1.0, 2.0), evt.set)
    await evt.wait()

    return Response(status_code=HTTPStatusCodes.UNAUTHORIZED)


@endpoint(
    SystemDefaultPerms.READ_PILOTS,
    path_model=LookupParams,
)
async def get_pilot(path: LookupParams) -> Response:
    """Get the pilot by id."""
    pilot = await Pilot.get_by_id_with_attributes(path.id)

    if pilot is None:
        return Response(status_code=HTTPStatusCodes.NO_CONTENT)

    return ProtobufResponse(pilot.to_message())


@endpoint(SystemDefaultPerms.READ_PILOTS, query_model=PaginationParams)
async def get_pilots(query: PaginationParams) -> Response:
    """A route for getting all pilots currently stored in the database."""
    pilots = (
        await Pilot.filter(id__gt=query.cursor)
        .limit(query.limit)
        .prefetch_related("attributes")
    )
    return ProtobufResponse(Pilot.iterable_to_message(pilots))


@endpoint(SystemDefaultPerms.READ_EVENTS, path_model=LookupParams)
async def get_event(path: LookupParams) -> Response:
    """Get the event by id."""
    event = await RaceEvent.get_by_id_with_attributes(path.id)

    if event is None:
        return Response(status_code=HTTPStatusCodes.NO_CONTENT)

    return ProtobufResponse(event.to_message())


@endpoint(SystemDefaultPerms.READ_EVENTS, query_model=PaginationParams)
async def get_events(query: PaginationParams) -> Response:
    """A route for getting all events currently stored in the database."""
    events = (
        await RaceEvent.filter(id__gt=query.cursor)
        .limit(query.limit)
        .prefetch_related("attributes")
    )
    return ProtobufResponse(RaceEvent.iterable_to_message(events))


@endpoint(SystemDefaultPerms.READ_RACECLASS, path_model=LookupParams)
async def get_racelass(path: LookupParams) -> Response:
    """Get the raceclass by id."""
    raceclass = await RaceClass.get_by_id_with_attributes(path.id)

    if raceclass is None:
        return Response(status_code=HTTPStatusCodes.NO_CONTENT)

    return ProtobufResponse(raceclass.to_message())


@endpoint(
    SystemDefaultPerms.READ_RACECLASS,
    path_model=LookupParams,
    query_model=PaginationParams,
)
async def get_raceclasses_for_event(
    path: LookupParams,
    query: PaginationParams,
) -> Response:
    """A route for getting all raceclasses currently stored in the database."""
    raceclasses = (
        await RaceClass.filter(event_id=path.id, id__gt=query.cursor)
        .limit(query.limit)
        .prefetch_related("attributes")
    )
    return ProtobufResponse(RaceClass.iterable_to_message(raceclasses))


@endpoint(SystemDefaultPerms.READ_ROUND, path_model=LookupParams)
async def get_round(path: LookupParams) -> Response:
    """Get the round by id."""
    round_ = await Round.get_by_id_with_attributes(path.id)

    if round_ is None:
        return Response(status_code=HTTPStatusCodes.NO_CONTENT)

    return ProtobufResponse(round_.to_message())


@endpoint(
    SystemDefaultPerms.READ_ROUND,
    path_model=LookupParams,
    query_model=PaginationParams,
)
async def get_rounds_for_raceclass(
    path: LookupParams,
    query: PaginationParams,
) -> Response:
    """Gets all rounds for a specific racelass."""
    rounds = (
        await Round.filter(raceclass_id=path.id, id__gt=query.cursor)
        .limit(query.limit)
        .prefetch_related("attributes")
    )
    return ProtobufResponse(Round.iterable_to_message(rounds))


@endpoint(SystemDefaultPerms.READ_HEAT, path_model=LookupParams)
async def get_heat(path: LookupParams) -> Response:
    """Get the heat by id."""
    heat = await Heat.get_by_id_with_attributes(path.id)

    if heat is None:
        return Response(status_code=HTTPStatusCodes.NO_CONTENT)

    return ProtobufResponse(heat.to_message())


@endpoint(
    SystemDefaultPerms.READ_HEAT,
    path_model=LookupParams,
    query_model=PaginationParams,
)
async def get_heats_for_round(
    path: LookupParams,
    query: PaginationParams,
) -> Response:
    """Gets all heats for a specific round."""
    heats = (
        await Heat.filter(round_id=path.id, id__gt=query.cursor)
        .limit(query.limit)
        .prefetch_related("attributes")
    )
    return ProtobufResponse(Heat.iterable_to_message(heats))


@endpoint(requires_auth=False)
async def get_server_info() -> Response:
    """Gets general server information."""
    configs = config.config_manager

    packs = pulsarity_localization.get_language_packs()

    message = http_pb2.ServerData(
        version=pulsarity.__version__,
        server_name=configs.general.server_name,
        language_version=pulsarity_localization.__version__,
        language_packs=packs,
    )

    return ProtobufResponse(message)


@endpoint(requires_auth=False, path_model=LocalizationPack)
@async_lru.alru_cache()
async def get_localization_pack(path: LocalizationPack) -> Response:
    """Gets a localization pack for the key in the path."""
    pack = await pulsarity_localization.load_language_pack_async(path.key)

    if pack is not None:
        pack_data = http_pb2.LocalizationData(
            messages=pack["messages"],
            pluralization=pack["pluralization"],
        )
        return ProtobufResponse(pack_data)

    return Response(status_code=HTTPStatusCodes.NO_CONTENT)


@endpoint(requires_auth=True)
async def get_pages() -> Response:
    """Get the stored ui page data.

    Data is filtered based on user permissions.
    """
    response = UIPage.store_to_message()
    return ProtobufResponse(response)


@endpoint(requires_auth=True)
async def get_etree_mappings() -> Response:
    """Get the route to element tree(s) mappings.

    Data is filtered based on user permissions.
    """
    response = UIElementTree.mappings_to_message()
    return ProtobufResponse(response)


@endpoint(requires_auth=True)
async def get_etrees() -> Response:
    """Get the stored element tree data.

    Data is filtered based on user permissions.
    """
    response = UIElementTree.store_to_message()
    return ProtobufResponse(response)


@endpoint(requires_auth=True)
async def get_markdown_fields() -> Response:
    """Get the stored markdown field data.

    Data is filtered based on user permissions.
    """
    response = UIMarkdownField.store_to_message()
    return ProtobufResponse(response)


@endpoint(requires_auth=True)
async def get_button_fields() -> Response:
    """Get the stored button field data.

    Data is filtered based on user permissions.
    """
    response = UIButtonField.store_to_message()
    return ProtobufResponse(response)


@endpoint(requires_auth=True)
async def get_value_fields() -> Response:
    """Get the stored value field data.

    Data is filtered based on user permissions.
    """
    response = UIValueField.store_to_message()
    return ProtobufResponse(response)


@endpoint(requires_auth=True)
async def get_all_elements() -> Response:
    """Load all user interface data from the server.

    Data is filtered based on user permissions.
    """
    response = ui_pb2.UIData(
        mappings=UIElementTree.mappings_to_message(),
        etrees=UIElementTree.store_to_message(),
        markdown=UIMarkdownField.store_to_message(),
        buttons=UIButtonField.store_to_message(),
        values=UIValueField.store_to_message(),
    )
    return ProtobufResponse(response)


@endpoint(
    requires_auth=True,
    path_model=UIElementParams,
    request_model=UIValueUpdateRequest,
)
async def update_value_field(
    path: UIElementParams,
    request: UIValueUpdateRequest,
) -> Response:
    """Validate and apply a client update to a registered `UIValueField`."""
    field = UIValueField.get_element_by_uid(path.id)
    if field is None:
        return Response(status_code=HTTPStatusCodes.NOT_FOUND)

    if not field.is_authorized():
        return Response(status_code=HTTPStatusCodes.FORBIDDEN)

    try:
        await apply_value_update_message(field, request.message)
    except (TypeError, ValueError) as exc:
        raise UserValidationError(str(exc)) from exc

    return Response(status_code=HTTPStatusCodes.NO_CONTENT)


@endpoint(requires_auth=True, path_model=UIElementParams)
async def trigger_button_field(path: UIElementParams) -> Response:
    """Trigger a registered `UIButtonField` callback."""
    button = UIButtonField.get_element_by_uid(path.id)
    if button is None:
        return Response(status_code=HTTPStatusCodes.NOT_FOUND)

    if not button.is_authorized():
        return Response(status_code=HTTPStatusCodes.FORBIDDEN)

    try:
        await button.trigger()
    except ValueError as exc:
        raise UserValidationError(str(exc)) from exc

    return Response(status_code=HTTPStatusCodes.NO_CONTENT)


def _raceformat_to_message(raceformat: RaceFormat) -> http_pb2.RaceFormatData:
    """Serialize a `RaceFormat` ORM record into a `RaceFormatData` protobuf."""
    return http_pb2.RaceFormatData(
        id=raceformat.id,
        name=raceformat.name,
        stage_time_sec=raceformat.stage_time_sec,
        random_stage_delay=raceformat.random_stage_delay,
        unlimited_time=raceformat.unlimited_time,
        race_time_sec=raceformat.race_time_sec,
        overtime_sec=raceformat.overtime_sec,
        ruleset_id=raceformat.ruleset_id,
    )


def _serialize_ruleset_field_value(value: object) -> ProtobufValue:
    """Convert a validated `@field_schema` value into a `ProtobufValue`."""
    if isinstance(value, Enum):
        return _serialize_ruleset_field_value(value.value)

    if isinstance(value, (bool, int, float, str, bytes, dt.datetime, dt.date, dt.time)):
        return value

    msg = f"Unsupported ruleset field value type: {type(value).__name__}"
    raise TypeError(msg)


def _deserialize_ruleset_field_value(spec: FieldSpec, raw: object) -> object:
    """Coerce a stored `RulesetField.value` back into the spec's Python type."""
    if isinstance(spec, EnumFieldSpec) and spec.enum_type is not None:
        return spec.enum_type(raw)

    return raw


def _deserialize_ruleset_initial_values(
    schema_cls: type[RulesetCustomFields],
    stored_fields: Iterable[RulesetField[Any]],
) -> dict[str, object]:
    """Build valid `initial_values` for `SchemaFormProjection` from stored DB rows."""
    specs = get_field_specs(schema_cls)
    initial: dict[str, object] = {}

    for row in stored_fields:
        spec = specs.get(row.name)

        if spec is None:
            continue

        try:
            candidate = _deserialize_ruleset_field_value(spec, row.value)
            initial[row.name] = validate_field_value(spec, candidate)
        except TypeError, ValueError:
            continue

    return initial


@endpoint(SystemDefaultPerms.READ_TIMERS)
async def get_registered_timers() -> Response:
    """List metadata for all registered `TimerInterface` types."""
    timers = [
        http_pb2.RegisteredTimer(
            uid=spec.meta.uid,
            display_name=spec.meta.display_name,
        )
        for spec in ctx.timer_manager.list_registered()
    ]
    return ProtobufResponse(http_pb2.RegisteredTimers(timers=timers))


@endpoint(SystemDefaultPerms.READ_TIMERS, path_model=UidParams)
async def get_timer_config_form(path: UidParams) -> Response:
    """Project a registered timer's `TimerConfig` schema into a `UIFormSchema`."""
    try:
        spec = ctx.timer_manager.get_registered(path.uid)
    except KeyError:
        return Response(status_code=HTTPStatusCodes.NOT_FOUND)

    resolved_choices = (
        await resolve_schema_choices(spec.meta.config_fields)
        if has_dynamic_choices(spec.meta.config_fields)
        else None
    )
    form = SchemaFormProjection.create(
        spec.meta.config_fields, resolved_choices=resolved_choices
    )
    return ProtobufResponse(form.to_message())


@endpoint(SystemDefaultPerms.READ_TIMERS)
async def get_active_timers() -> Response:
    """List snapshots of all active timer instances in track order."""
    timers = []

    for info in ctx.timer_manager.list_active():
        spec = ctx.timer_manager.get_registered(info.uid)
        timers.append(
            http_pb2.ActiveTimer(
                id=str(info.instance_id),
                uid=info.uid,
                display_name=spec.meta.display_name,
                index=info.index,
                connection_status=info.connection_status.name,
                node_count=info.node_count,
            )
        )

    return ProtobufResponse(http_pb2.ActiveTimers(timers=timers))


@endpoint(SystemDefaultPerms.WRITE_TIMERS, request_model=CreateTimerRequest)
async def create_timer(request: CreateTimerRequest) -> Response:
    """Validate timer configuration atomically and start a new timer instance."""
    try:
        spec = ctx.timer_manager.get_registered(request.uid)
    except KeyError:
        return Response(status_code=HTTPStatusCodes.NOT_FOUND)

    resolved_choices = (
        await resolve_schema_choices(spec.meta.config_fields)
        if has_dynamic_choices(spec.meta.config_fields)
        else None
    )
    form = SchemaFormProjection.create(
        spec.meta.config_fields, resolved_choices=resolved_choices
    )

    try:
        decoded = form.decode_submission(request.config)
        form.validate_submission(decoded)
        timer_id = await ctx.timer_manager.create_timer(
            request.uid, decoded, resolved_choices=resolved_choices
        )
    except (TypeError, ValueError) as exc:
        raise UserValidationError(str(exc)) from exc

    return ProtobufResponse(
        http_pb2.CreateTimerResponse(id=str(timer_id)),
        status_code=HTTPStatusCodes.CREATED,
    )


@endpoint(SystemDefaultPerms.WRITE_TIMERS, path_model=TimerIdParams)
async def remove_timer(path: TimerIdParams) -> Response:
    """Decommission and remove an active timer instance."""
    try:
        await ctx.timer_manager.remove_timer(path.timer_uuid)
    except KeyError:
        return Response(status_code=HTTPStatusCodes.NOT_FOUND)

    return Response(status_code=HTTPStatusCodes.NO_CONTENT)


@endpoint(SystemDefaultPerms.WRITE_TIMERS, request_model=ReorderTimersRequest)
async def reorder_timers(request: ReorderTimersRequest) -> Response:
    """Reorder active timer instances."""
    try:
        ctx.timer_manager.reorder_timers(request.timer_ids)
    except ValueError as exc:
        raise UserValidationError(str(exc)) from exc

    return Response(status_code=HTTPStatusCodes.NO_CONTENT)


@endpoint(SystemDefaultPerms.READ_RACEFORMAT)
async def get_registered_rulesets() -> Response:
    """List all registered `RaceRuleset` identifiers."""
    rulesets = [
        http_pb2.RegisteredRuleset(uid=ruleset.__meta__.uid)
        for ruleset in RaceRulesetManager.list_registered()
    ]
    return ProtobufResponse(http_pb2.RegisteredRulesets(rulesets=rulesets))


@endpoint(SystemDefaultPerms.READ_RACEFORMAT, path_model=UidParams)
async def get_ruleset_form(path: UidParams) -> Response:
    """Project a registered ruleset's `RulesetCustomFields` into a `UIFormSchema`."""
    try:
        ruleset = RaceRulesetManager.get_ruleset(path.uid)
    except KeyError:
        return Response(status_code=HTTPStatusCodes.NOT_FOUND)

    resolved_choices = (
        await resolve_schema_choices(ruleset.__meta__.fields)
        if has_dynamic_choices(ruleset.__meta__.fields)
        else None
    )
    form = SchemaFormProjection.create(
        ruleset.__meta__.fields, resolved_choices=resolved_choices
    )
    return ProtobufResponse(form.to_message())


@endpoint(SystemDefaultPerms.READ_RACEFORMAT)
async def get_raceformats() -> Response:
    """List all persisted `RaceFormat` records."""
    formats = await RaceFormat.all().order_by("id")
    return ProtobufResponse(
        http_pb2.RaceFormats(formats=(_raceformat_to_message(fmt) for fmt in formats))
    )


@endpoint(SystemDefaultPerms.READ_RACEFORMAT, path_model=LookupParams)
async def get_raceformat_form(path: LookupParams) -> Response:
    """Project an existing `RaceFormat`'s ruleset fields with persisted values."""
    raceformat = await RaceFormat.get_or_none(id=path.id).prefetch_related(
        "ruleset_fields"
    )

    if raceformat is None:
        return Response(status_code=HTTPStatusCodes.NOT_FOUND)

    try:
        ruleset = RaceRulesetManager.get_ruleset(raceformat.ruleset_id)
    except KeyError:
        return Response(status_code=HTTPStatusCodes.NOT_FOUND)

    initial_values = _deserialize_ruleset_initial_values(
        ruleset.__meta__.fields, raceformat.ruleset_fields
    )
    resolved_choices = (
        await resolve_schema_choices(ruleset.__meta__.fields)
        if has_dynamic_choices(ruleset.__meta__.fields)
        else None
    )
    form = SchemaFormProjection.create(
        ruleset.__meta__.fields,
        initial_values=initial_values,
        resolved_choices=resolved_choices,
    )
    return ProtobufResponse(form.to_message())


async def _validate_raceformat_custom_fields(
    request: RaceFormatRequest,
) -> dict[str, ProtobufValue]:
    """Validate `request.ruleset_id` and `request.custom_fields` atomically."""
    try:
        ruleset = RaceRulesetManager.get_ruleset(request.ruleset_id)
    except KeyError as exc:
        msg = f"Unknown ruleset '{request.ruleset_id}'"
        raise UserValidationError(msg) from exc

    resolved_choices = (
        await resolve_schema_choices(ruleset.__meta__.fields)
        if has_dynamic_choices(ruleset.__meta__.fields)
        else None
    )
    form = SchemaFormProjection.create(
        ruleset.__meta__.fields, resolved_choices=resolved_choices
    )

    try:
        validated = form.validate_protobuf_submission(request.custom_fields)
    except (TypeError, ValueError) as exc:
        raise UserValidationError(str(exc)) from exc

    specs = get_field_specs(ruleset.__meta__.fields)
    return {
        name: _serialize_ruleset_field_value(getattr(validated, name)) for name in specs
    }


@endpoint(SystemDefaultPerms.WRITE_RACEFORMAT, request_model=RaceFormatRequest)
async def create_raceformat(request: RaceFormatRequest) -> Response:
    """Validate and persist a new `RaceFormat` along with its `RulesetField` rows."""
    serialized_fields = await _validate_raceformat_custom_fields(request)

    async with in_transaction(RaceFormat._meta.default_connection):
        raceformat = await RaceFormat.create(
            name=request.name.strip(),
            stage_time_sec=request.stage_time_sec,
            random_stage_delay=request.random_stage_delay,
            unlimited_time=request.unlimited_time,
            race_time_sec=request.race_time_sec,
            overtime_sec=request.overtime_sec,
            ruleset_id=request.ruleset_id.strip(),
        )

        if serialized_fields:
            await RulesetField.bulk_create(
                [
                    RulesetField(raceformat=raceformat, name=name, value=value)
                    for name, value in serialized_fields.items()
                ]
            )

    return ProtobufResponse(
        _raceformat_to_message(raceformat),
        status_code=HTTPStatusCodes.CREATED,
    )


@endpoint(
    SystemDefaultPerms.WRITE_RACEFORMAT,
    path_model=LookupParams,
    request_model=RaceFormatRequest,
)
async def update_raceformat(
    path: LookupParams,
    request: RaceFormatRequest,
) -> Response:
    """Validate and update an existing `RaceFormat` and its `RulesetField` rows."""
    raceformat = await RaceFormat.get_or_none(id=path.id)

    if raceformat is None:
        return Response(status_code=HTTPStatusCodes.NOT_FOUND)

    serialized_fields = await _validate_raceformat_custom_fields(request)

    async with in_transaction(RaceFormat._meta.default_connection):
        raceformat.name = request.name.strip()
        raceformat.stage_time_sec = request.stage_time_sec
        raceformat.random_stage_delay = request.random_stage_delay
        raceformat.unlimited_time = request.unlimited_time
        raceformat.race_time_sec = request.race_time_sec
        raceformat.overtime_sec = request.overtime_sec
        raceformat.ruleset_id = request.ruleset_id.strip()
        await raceformat.save()

        await RulesetField.filter(raceformat=raceformat).delete()

        if serialized_fields:
            await RulesetField.bulk_create(
                [
                    RulesetField(raceformat=raceformat, name=name, value=value)
                    for name, value in serialized_fields.items()
                ]
            )

    return ProtobufResponse(_raceformat_to_message(raceformat))


ROUTES: list[BaseRoute] = [
    Route("/login", endpoint=login, methods=["POST"]),
    Route("/logout", endpoint=logout),
    Route("/auth-check", endpoint=check_auth),
    Route("/reset-password", endpoint=reset_password, methods=["POST"]),
    Route("/pilots/{id:int}", endpoint=get_pilot),
    Route("/pilots", endpoint=get_pilots),
    Route("/events/{id:int}", endpoint=get_event),
    Route("/events", endpoint=get_events),
    Route("/events/{id:int}/raceclasses", endpoint=get_raceclasses_for_event),
    Route("/raceclasses/{id:int}", endpoint=get_racelass),
    Route("/raceclasses/{id:int}/rounds", endpoint=get_rounds_for_raceclass),
    Route("/rounds/{id:int}", endpoint=get_round),
    Route("/rounds/{id:int}/heats", endpoint=get_heats_for_round),
    Route("/heats/{id:int}", endpoint=get_heat),
    Route("/server-info", endpoint=get_server_info),
    Route("/localization-pack/{key:str}", endpoint=get_localization_pack),
    Route("/ui-pages", endpoint=get_pages),
    Route("/etree-mappings", endpoint=get_etree_mappings),
    Route("/etrees", endpoint=get_etrees),
    Route("/markdown-fields", endpoint=get_markdown_fields),
    Route("/button-fields", endpoint=get_button_fields),
    Route("/value-fields", endpoint=get_value_fields),
    Route("/value-fields/{id:int}", endpoint=update_value_field, methods=["POST"]),
    Route(
        "/button-fields/{id:int}/trigger",
        endpoint=trigger_button_field,
        methods=["POST"],
    ),
    Route("/all-elements", endpoint=get_all_elements),
    Route("/timers/registered", endpoint=get_registered_timers),
    Route(
        "/timers/registered/{uid:str}/config-form",
        endpoint=get_timer_config_form,
    ),
    Route("/timers/order", endpoint=reorder_timers, methods=["PUT"]),
    Route("/timers", endpoint=get_active_timers, methods=["GET"]),
    Route("/timers", endpoint=create_timer, methods=["POST"]),
    Route("/timers/{id:str}", endpoint=remove_timer, methods=["DELETE"]),
    Route("/rulesets", endpoint=get_registered_rulesets),
    Route("/rulesets/{uid:str}/form", endpoint=get_ruleset_form),
    Route("/raceformats", endpoint=get_raceformats, methods=["GET"]),
    Route("/raceformats", endpoint=create_raceformat, methods=["POST"]),
    Route("/raceformats/{id:int}", endpoint=update_raceformat, methods=["PUT"]),
    Route("/raceformats/{id:int}/form", endpoint=get_raceformat_form),
]
