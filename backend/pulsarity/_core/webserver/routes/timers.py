"""Timer registration, lifecycle, and configuration form HTTP routes."""

import inspect

from starlette.responses import Response
from starlette.routing import BaseRoute, Route

from pulsarity._core import ctx
from pulsarity._core._protobuf import http_pb2
from pulsarity._core.database.permission import SystemDefaultPerms
from pulsarity._core.fields import has_dynamic_choices, resolve_schema_choices
from pulsarity._core.user_interface.projection import SchemaFormProjection
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._core.webserver.routes._models import (
    CreateTimerRequest,
    ReorderTimersRequest,
    TimerIdParams,
    UidParams,
)
from pulsarity._core.webserver.routes._wrapper import (
    ProtobufResponse,
    UserValidationError,
    endpoint,
)


@endpoint(SystemDefaultPerms.READ_TIMERS)
async def get_registered_timers() -> Response:
    """List metadata for all registered `TimerInterface` types."""
    timers = []

    for spec in ctx.timer_manager.list_registered():
        raw_doc = spec.cls.__doc__
        description = inspect.cleandoc(raw_doc) if raw_doc is not None else None
        timers.append(
            http_pb2.RegisteredTimer(
                uid=spec.meta.uid,
                display_name=spec.meta.display_name,
                description=description or None,
            )
        )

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


ROUTES: list[BaseRoute] = [
    Route("/timers/registered", endpoint=get_registered_timers),
    Route(
        "/timers/registered/{uid:str}/config-form",
        endpoint=get_timer_config_form,
    ),
    Route("/timers/order", endpoint=reorder_timers, methods=["PUT"]),
    Route("/timers", endpoint=get_active_timers, methods=["GET"]),
    Route("/timers", endpoint=create_timer, methods=["POST"]),
    Route("/timers/{id:str}", endpoint=remove_timer, methods=["DELETE"]),
]
