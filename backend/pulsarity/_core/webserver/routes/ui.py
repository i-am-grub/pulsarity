"""Server-managed user interface element and mutation HTTP routes."""

from starlette.responses import Response
from starlette.routing import BaseRoute, Route

from pulsarity._core import ctx
from pulsarity._core.user_interface.value_field import apply_value_update_message
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._core.webserver.routes._models import (
    UIElementParams,
    UIValueUpdateRequest,
)
from pulsarity._core.webserver.routes._wrapper import (
    ProtobufResponse,
    UserValidationError,
    endpoint,
)


@endpoint(requires_auth=True)
async def get_pages() -> Response:
    """Get stored UI page definitions filtered by user permissions."""
    response = ctx.ui_registry.pages_to_message()
    return ProtobufResponse(response)


@endpoint(requires_auth=True)
async def get_etree_mappings() -> Response:
    """Get route-to-element-tree mappings filtered by user permissions."""
    response = ctx.ui_registry.mappings_to_message()
    return ProtobufResponse(response)


@endpoint(requires_auth=True)
async def get_etrees() -> Response:
    """Get stored element trees filtered by user permissions."""
    response = ctx.ui_registry.etrees_to_message()
    return ProtobufResponse(response)


@endpoint(requires_auth=True)
async def get_markdown_fields() -> Response:
    """Get stored markdown fields filtered by user permissions."""
    response = ctx.ui_registry.markdown_fields_to_message()
    return ProtobufResponse(response)


@endpoint(requires_auth=True)
async def get_button_fields() -> Response:
    """Get stored button fields filtered by user permissions."""
    response = ctx.ui_registry.button_fields_to_message()
    return ProtobufResponse(response)


@endpoint(requires_auth=True)
async def get_value_fields() -> Response:
    """Get stored value fields filtered by user permissions."""
    response = ctx.ui_registry.value_fields_to_message()
    return ProtobufResponse(response)


@endpoint(requires_auth=True)
async def get_all_elements() -> Response:
    """Load all UI elements and mappings filtered by user permissions."""
    response = ctx.ui_registry.all_elements_to_message()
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
    field = ctx.ui_registry.get_value_field(path.id)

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
    button = ctx.ui_registry.get_button_field(path.id)

    if button is None:
        return Response(status_code=HTTPStatusCodes.NOT_FOUND)

    if not button.is_authorized():
        return Response(status_code=HTTPStatusCodes.FORBIDDEN)

    try:
        await button.trigger()
    except ValueError as exc:
        raise UserValidationError(str(exc)) from exc

    return Response(status_code=HTTPStatusCodes.NO_CONTENT)


ROUTES: list[BaseRoute] = [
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
]
