"""HTTP and Websocket Status Codes."""

from enum import IntEnum


class HTTPStatusCodes(IntEnum):
    """Common HTTP status codes."""

    OK = 200
    CREATED = 201
    NO_CONTENT = 204
    SEE_OTHER = 303
    BAD_REQUEST = 400
    UNAUTHORIZED = 401
    FORBIDDEN = 403
    NOT_FOUND = 404
    UNSUPPORTED_MEDIA_TYPE = 415
    UNPROCESSABLE_CONTENT = 422
    TOO_MANY_REQUESTS = 429
    INTERNAL_SERVER_ERROR = 500


class WebSocketStatusCodes(IntEnum):
    """Common Websocket status codes."""

    NORMAL_CLOSURE = 1000
    GOING_AWAY = 1001
    INTERNAL_ERROR = 1011
    SERVICE_RESTART = 1012
    TRY_AGAIN_LATER = 1013
    PERMISSIONS_REVOKED = 4403
