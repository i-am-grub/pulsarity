"""Ruleset discovery and race format persistence HTTP routes."""

from typing import TYPE_CHECKING

from starlette.responses import Response
from starlette.routing import BaseRoute, Route
from tortoise.transactions import in_transaction

from pulsarity._core import ctx
from pulsarity._core._protobuf import http_pb2
from pulsarity._core.database.permission import SystemDefaultPerms
from pulsarity._core.database.raceformat import RaceFormat, RulesetField
from pulsarity._core.fields import (
    deserialize_schema_values,
    has_dynamic_choices,
    resolve_schema_choices,
    serialize_schema_values,
)
from pulsarity._core.user_interface.projection import SchemaFormProjection
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._core.webserver.routes._models import (
    LookupParams,
    RaceFormatRequest,
    UidParams,
)
from pulsarity._core.webserver.routes._wrapper import (
    ProtobufResponse,
    UserValidationError,
    endpoint,
)

if TYPE_CHECKING:
    from pulsarity._core.fields import SerializedFieldValue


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


async def _validate_raceformat_custom_fields(
    request: RaceFormatRequest,
) -> dict[str, SerializedFieldValue]:
    """Validate `request.ruleset_id` and `request.custom_fields` atomically.

    Args:
        request: Decoded `RaceFormatRequest` payload.

    Returns:
        Mapping of field names to serialized primitive values for persistence.

    Raises:
        UserValidationError: If the ruleset is unknown or custom field
            validation fails.
    """
    try:
        ruleset = ctx.ruleset_registry.get(request.ruleset_id)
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

    return serialize_schema_values(validated)


@endpoint(SystemDefaultPerms.READ_RACEFORMAT)
async def get_registered_rulesets() -> Response:
    """List metadata for all registered `RaceRuleset` types."""
    rulesets = []

    for ruleset in ctx.ruleset_registry.list_registered():
        meta = ruleset.__meta__
        rulesets.append(
            http_pb2.RegisteredRuleset(
                uid=meta.uid,
                display_name_key=meta.display_name_key.qualified,
                description_key=(
                    meta.description_key.qualified
                    if meta.description_key is not None
                    else None
                ),
            )
        )

    return ProtobufResponse(http_pb2.RegisteredRulesets(rulesets=rulesets))


@endpoint(SystemDefaultPerms.READ_RACEFORMAT, path_model=UidParams)
async def get_ruleset_form(path: UidParams) -> Response:
    """Project a registered ruleset's `RulesetCustomFields` into a `UIFormSchema`."""
    try:
        ruleset = ctx.ruleset_registry.get(path.uid)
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
        ruleset = ctx.ruleset_registry.get(raceformat.ruleset_id)
    except KeyError:
        return Response(status_code=HTTPStatusCodes.NOT_FOUND)

    initial_values = deserialize_schema_values(
        ruleset.__meta__.fields,
        {row.name: row.get_value() for row in raceformat.ruleset_fields},
        ignore_invalid=True,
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


@endpoint(SystemDefaultPerms.WRITE_RACEFORMAT, request_model=RaceFormatRequest)
async def create_raceformat(request: RaceFormatRequest) -> Response:
    """Validate and persist a new `RaceFormat` along with its `RulesetField` rows."""
    serialized_fields = await _validate_raceformat_custom_fields(request)

    async with in_transaction(RaceFormat._meta.default_connection):
        raceformat = await RaceFormat.create(
            name=request.name,
            stage_time_sec=request.stage_time_sec,
            random_stage_delay=request.random_stage_delay,
            unlimited_time=request.unlimited_time,
            race_time_sec=request.race_time_sec,
            overtime_sec=request.overtime_sec,
            ruleset_id=request.ruleset_id,
        )

        if serialized_fields:
            await RulesetField.bulk_create(
                (
                    RulesetField(
                        raceformat=raceformat,
                        name=name,
                        **RulesetField.encode_value_columns(value),
                    )
                    for name, value in serialized_fields.items()
                )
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
        raceformat.name = request.name
        raceformat.stage_time_sec = request.stage_time_sec
        raceformat.random_stage_delay = request.random_stage_delay
        raceformat.unlimited_time = request.unlimited_time
        raceformat.race_time_sec = request.race_time_sec
        raceformat.overtime_sec = request.overtime_sec
        raceformat.ruleset_id = request.ruleset_id
        await raceformat.save()

        await RulesetField.filter(raceformat=raceformat).delete()

        if serialized_fields:
            await RulesetField.bulk_create(
                (
                    RulesetField(
                        raceformat=raceformat,
                        name=name,
                        **RulesetField.encode_value_columns(value),
                    )
                    for name, value in serialized_fields.items()
                )
            )

    return ProtobufResponse(_raceformat_to_message(raceformat))


ROUTES: list[BaseRoute] = [
    Route("/rulesets", endpoint=get_registered_rulesets),
    Route("/rulesets/{uid:str}/form", endpoint=get_ruleset_form),
    Route("/raceformats", endpoint=get_raceformats, methods=["GET"]),
    Route("/raceformats", endpoint=create_raceformat, methods=["POST"]),
    Route("/raceformats/{id:int}", endpoint=update_raceformat, methods=["PUT"]),
    Route("/raceformats/{id:int}/form", endpoint=get_raceformat_form),
]
