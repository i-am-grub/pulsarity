"""Race domain entity lookup and pagination HTTP routes."""

from starlette.responses import Response
from starlette.routing import BaseRoute, Route

from pulsarity._core.database.event.heat import Heat
from pulsarity._core.database.event.pilot import Pilot
from pulsarity._core.database.event.raceclass import RaceClass
from pulsarity._core.database.event.raceevent import RaceEvent
from pulsarity._core.database.event.round import Round
from pulsarity._core.permission import SystemPerms
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._core.webserver.routes._models import LookupParams, PaginationParams
from pulsarity._core.webserver.routes._wrapper import ProtobufResponse, endpoint


@endpoint(SystemPerms.PILOTS_READ, requires_auth=False, path_model=LookupParams)
async def get_pilot(path: LookupParams) -> Response:
    """Get a pilot by ID."""
    pilot = await Pilot.get_by_id_with_attributes(path.id)

    if pilot is None:
        return Response(status_code=HTTPStatusCodes.NO_CONTENT)

    return ProtobufResponse(pilot.to_message())


@endpoint(SystemPerms.PILOTS_READ, requires_auth=False, query_model=PaginationParams)
async def get_pilots(query: PaginationParams) -> Response:
    """List pilots paginated by cursor and limit."""
    pilots = (
        await Pilot.filter(id__gt=query.cursor)
        .limit(query.limit)
        .prefetch_related("attributes")
    )

    return ProtobufResponse(Pilot.iterable_to_message(pilots))


@endpoint(SystemPerms.EVENTS_READ, requires_auth=False, path_model=LookupParams)
async def get_event(path: LookupParams) -> Response:
    """Get a race event by ID."""
    event = await RaceEvent.get_by_id_with_attributes(path.id)

    if event is None:
        return Response(status_code=HTTPStatusCodes.NO_CONTENT)

    return ProtobufResponse(event.to_message())


@endpoint(SystemPerms.EVENTS_READ, requires_auth=False, query_model=PaginationParams)
async def get_events(query: PaginationParams) -> Response:
    """List race events paginated by cursor and limit."""
    events = (
        await RaceEvent.filter(id__gt=query.cursor)
        .limit(query.limit)
        .prefetch_related("attributes")
    )

    return ProtobufResponse(RaceEvent.iterable_to_message(events))


@endpoint(SystemPerms.EVENTS_READ, requires_auth=False, path_model=LookupParams)
async def get_racelass(path: LookupParams) -> Response:
    """Get a race class by ID."""
    raceclass = await RaceClass.get_by_id_with_attributes(path.id)

    if raceclass is None:
        return Response(status_code=HTTPStatusCodes.NO_CONTENT)

    return ProtobufResponse(raceclass.to_message())


@endpoint(
    SystemPerms.EVENTS_READ,
    requires_auth=False,
    path_model=LookupParams,
    query_model=PaginationParams,
)
async def get_raceclasses_for_event(
    path: LookupParams,
    query: PaginationParams,
) -> Response:
    """List race classes for an event paginated by cursor and limit."""
    raceclasses = (
        await RaceClass.filter(event_id=path.id, id__gt=query.cursor)
        .limit(query.limit)
        .prefetch_related("attributes")
    )

    return ProtobufResponse(RaceClass.iterable_to_message(raceclasses))


@endpoint(SystemPerms.EVENTS_READ, requires_auth=False, path_model=LookupParams)
async def get_round(path: LookupParams) -> Response:
    """Get a round by ID."""
    round_ = await Round.get_by_id_with_attributes(path.id)

    if round_ is None:
        return Response(status_code=HTTPStatusCodes.NO_CONTENT)

    return ProtobufResponse(round_.to_message())


@endpoint(
    SystemPerms.EVENTS_READ,
    requires_auth=False,
    path_model=LookupParams,
    query_model=PaginationParams,
)
async def get_rounds_for_raceclass(
    path: LookupParams,
    query: PaginationParams,
) -> Response:
    """List rounds for a race class paginated by cursor and limit."""
    rounds = (
        await Round.filter(raceclass_id=path.id, id__gt=query.cursor)
        .limit(query.limit)
        .prefetch_related("attributes")
    )

    return ProtobufResponse(Round.iterable_to_message(rounds))


@endpoint(SystemPerms.EVENTS_READ, requires_auth=False, path_model=LookupParams)
async def get_heat(path: LookupParams) -> Response:
    """Get a heat by ID."""
    heat = await Heat.get_by_id_with_attributes(path.id)

    if heat is None:
        return Response(status_code=HTTPStatusCodes.NO_CONTENT)

    return ProtobufResponse(heat.to_message())


@endpoint(
    SystemPerms.EVENTS_READ,
    requires_auth=False,
    path_model=LookupParams,
    query_model=PaginationParams,
)
async def get_heats_for_round(
    path: LookupParams,
    query: PaginationParams,
) -> Response:
    """List heats for a round paginated by cursor and limit."""
    heats = (
        await Heat.filter(round_id=path.id, id__gt=query.cursor)
        .limit(query.limit)
        .prefetch_related("attributes")
    )

    return ProtobufResponse(Heat.iterable_to_message(heats))


ROUTES: list[BaseRoute] = [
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
]
