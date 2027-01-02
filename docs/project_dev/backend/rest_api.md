# REST API & Protobuf Handler Mapping

Pulsarity's HTTP REST API is built on **Starlette** and uses **Protocol
Buffers** (`application/x-protobuf`) for structured request and response
payloads. REST endpoints are organized under
`backend/pulsarity/_core/webserver/routes/` and aggregated into `ROUTES` in
`backend/pulsarity/_core/webserver/routes/__init__.py`, wrapped by a declarative
`@endpoint` decorator in `backend/pulsarity/_core/webserver/routes/_wrapper.py` that
handles authentication, permission checks, request decoding/validation, and
context binding.

## Application Mounting & Middleware

`generate_pulsarity_application()`
(`backend/pulsarity/_core/webserver/application.py`) configures `CORSMiddleware`
from `config_manager.webserver.origins` and mounts `generate_api_application()`
at `/api` (alongside optional SPA static files at `/` and built docs at
`/docs`). Server-wide ASGI `lifespan` and Tortoise ORM initialization are wired
in `backend/pulsarity/_core/server.py`. Inside `generate_api_application()`,
`routes.ROUTES + websockets.ROUTES` are served behind three Starlette middleware
layers (outermost to innermost):

1.  **`SessionMiddleware`** (`starsessions`, `CookieStore`): Rolling 30-minute
    cookie sessions (`cookie_same_site="strict"`, `cookie_https_only` from
    `config_manager.webserver.using_ssl`).
2.  **`SessionAutoloadMiddleware`**: Automatically loads session data for
    incoming requests.
3.  **`AuthenticationMiddleware`** (`PulsarityAuthBackend` in `_auth.py`): Reads
    `conn.session.get("auth_id")`, resolves cached `(user, scopes)` via
    `ctx.auth_cache` (`AuthScopeCache`, expanding `implies` rules and granting
    all registered permissions to `SYSTEM_ADMIN`), and attaches
    `PulsarityCredentials(scopes)` and `PulsarityAuthenticatedUser(user)`. If
    unauthenticated (or invalid UUID), it resolves cached `UNAUTHENTICATED`
    scopes and attaches `PulsarityUnauthenticatedUser`.

> **Note:** Routes in `routes.ROUTES` are defined relative to the API
> sub-application (e.g., `/login`, `/pilots/{id:int}`), so they are exposed at
> `/api/login`, `/api/pilots/{id:int}`, etc., in the full application.

---

## Request Lifecycle & Protobuf Mapping

The `@endpoint` decorator (`backend/pulsarity/_core/webserver/routes/_wrapper.py`)
bridges Starlette `Request` objects, Protobuf bytes, immutable dataclass models,
and internal handlers.

```mermaid
sequenceDiagram
    participant Client
    participant MW as Session & Auth Middleware
    participant Ep as "@endpoint wrapper"
    participant Model as "Request / Query / Path Model"
    participant Handler as "Internal Handler (routes/*.py)"

    Client->>MW: HTTP Request (session cookie + optional Protobuf body)
    MW->>Ep: PulsarityRequest (user + auth.scopes)
    Ep->>Ep: Check is_authenticated (401 if requires_auth=True) & permissions (403)
    Ep->>Ep: Set ctx.request_ctx & ctx.user_permissions_ctx
    alt request_model configured
        Ep->>Ep: Verify Content-Type == application/x-protobuf (else 415)
        Ep->>Model: from_protobuf(await request.body())
        Note right of Model: DecodeError -> 400 / ValueError -> 422
    end
    alt query_model / path_model configured
        Ep->>Model: coerce scalar strings (int/float/bool) -> model(**params)
        Note right of Model: TypeError -> 400 / ValueError -> 422
    end
    Ep->>Handler: await func(**validated_kwargs)
    Handler-->>Ep: ProtobufResponse(pb_msg) or Response(status_code)
    Ep->>Ep: Reset ContextVars in finally block
    Ep-->>Client: HTTP Response (application/x-protobuf bytes)
```

### Signature & Model Validation (`_wrapper.py`)

At decoration time, `@endpoint(...)` inspects the handler's signature:

-   Handler parameter names must be a subset of `{"request", "query", "path"}`
    (raises `KeyError` otherwise).
-   Each parameter name may appear **if and only if** its corresponding model
    argument (`request_model`, `query_model`, `path_model`) is provided, and
    each model must subclass `_HttpModel`.

All route models use `@http_route_dataclass` (`frozen=True, slots=True`
dataclasses) and inherit from one of three base classes:

| Base Class | Source | Construction | Validation Errors |
| :--- | :--- | :--- | :--- |
| `RequestModelType` | Raw request body (`bytes`) | Abstract `@classmethod from_protobuf(cls, data: bytes) -> Self` parses `*_pb2.<Msg>.FromString(data)` | `DecodeError` or `TypeError` → `400`; `ValueError` → `422` |
| `QueryDataModelType` | `request.query_params` | Pre-resolved scalar coercion (`int`, `float`, `bool`) on string params, then `model(**coerced)` | `TypeError` (bad literal, missing/extra key) → `400`; `ValueError` (constraints, non-finite float) → `422` |
| `PathDataModelType` | `request.path_params` | Pre-resolved scalar coercion (`int`, `float`, `bool`) on string params, then `model(**coerced)` | `TypeError` (bad literal, missing/extra key) → `400`; `ValueError` (constraints, non-finite float) → `422` |

At decoration time, `@endpoint(...)` resolves scalar coercers once from each
query/path model's type annotations via `typing.get_type_hints()` (`int` accepts
strict ASCII base-10 literals, `float` accepts finite floats without whitespace
or underscores, and `bool` accepts case-insensitive `true`/`false`/`1`/`0`).
Route models in `backend/pulsarity/_core/webserver/routes/_models.py` reuse the
primitive validators (`validate_int_value`, `validate_bool_value`,
`validate_str_value`) from `pulsarity._core.fields` inside `__post_init__`
rather than duplicating type and range checks.

Handlers can also read the active `PulsarityRequest` and `set[str]` permission
scopes via `ctx.request_ctx.get()` and `ctx.user_permissions_ctx.get()`
(`backend/pulsarity/_core/ctx.py`).

### Response Serialization (`ProtobufResponse`)

`ProtobufResponse` (`_wrapper.py`) subclasses `starlette.responses.Response`
with `media_type = "application/x-protobuf"`. Its `render()` method calls
`content.SerializeToString()` on any `google.protobuf.message.Message`. Handlers
may also attach Starlette `BackgroundTask` / `BackgroundTasks` (for example,
`login` updates last-login time and checks password rehashing in the
background).

### Status Codes (`_status_codes.py`)

| Status Code | `HTTPStatusCodes` Member | When Returned |
| :--- | :--- | :--- |
| `200` | `OK` | Successful `ProtobufResponse` or empty `Response`. |
| `201` | `CREATED` | Newly created timer instance or persisted `RaceFormat`. |
| `204` | `NO_CONTENT` | Entity lookup by ID or localization pack key not found, or successful mutation without body. |
| `400` | `BAD_REQUEST` | Protobuf `DecodeError`, `TypeError` in query/path model, or invalid password reset input. |
| `401` | `UNAUTHORIZED` | Missing authentication (`requires_auth=True`) or invalid login/reset credentials. |
| `403` | `FORBIDDEN` | Caller (authenticated or guest) lacks one or more required `SystemPerms` / plugin scopes. |
| `415` | `UNSUPPORTED_MEDIA_TYPE` | `request_model` is configured, but `Content-Type` is not `application/x-protobuf`. |
| `422` | `UNPROCESSABLE_CONTENT` | `ValueError` raised during `from_protobuf()` or dataclass `__post_init__` validation. |
| `429` | `TOO_MANY_REQUESTS` | Authentication rate limit or account lockout exceeded (`Retry-After` header set in seconds). |
| `500` | `INTERNAL_SERVER_ERROR` | `ValueError` raised inside the endpoint handler itself. |

---

## Route & Protobuf Mapping Reference

All HTTP routes are defined in `backend/pulsarity/_core/webserver/routes/`
(`auth.py`, `race.py`, `ui.py`, `timers.py`, and `raceformat.py`) and aggregated
into `ROUTES` in `backend/pulsarity/_core/webserver/routes/__init__.py`. Routes
without an explicit `methods` argument default to `GET`.

### Authentication & System (`protobuf/http.proto` → `http_pb2`)

| Method & Path | Handler | Auth / Perms | Request / Path Model | Response Payload |
| :--- | :--- | :--- | :--- | :--- |
| `POST /login` | `login` | `requires_auth=False` | `LoginRequest` (`http_pb2.LoginRequest`) | `http_pb2.LoginResponse` (sets session `auth_id`), `401`, or `429` |
| `GET /logout` | `logout` | Authenticated | — | `200 OK` (clears session) |
| `GET /auth-check` | `check_auth` | `requires_auth=False` | — | `http_pb2.AuthenticatedResponse` |
| `POST /reset-password` | `reset_password` | Authenticated | `ResetPasswordRequest` (`http_pb2.ResetPasswordRequest`) | `200 OK`, `400`, `401`, or `429` |
| `GET /server-info` | `get_server_info` | `requires_auth=False` | — | `http_pb2.ServerData` |
| `GET /localization-pack/{key:str}` | `get_localization_pack` | `requires_auth=False` | `LocalizationPack` (`key: str`) | `http_pb2.LocalizationData` (merged & cached in `ctx.localization_registry`), or `204` |

#### Authentication Hardening (`_rate_limit.py`, `user.py`)

`POST /login` and `POST /reset-password` enforce defense-in-depth protections
against timing-based user enumeration, brute-force, and credential stuffing:

-   **Constant-work dummy Argon2 verification:** When a login username does not
    exist (or a user record lacks a stored password hash),
    `User.verify_dummy_password()` executes a real Argon2id verification
    against a random startup-generated dummy hash so non-existent and existing
    accounts perform equivalent work.
-   **Bounded Argon2 concurrency:** All Argon2 hashing and verification runs on
    `ctx.compute_executor` (the lifecycle-managed, resource-scaled compute
    `ThreadPoolExecutor`) gated by a scaled `asyncio.Semaphore` in
    `backend/pulsarity/_core/database/user.py` so auth traffic cannot spike
    memory or starve race scoring.
-   **In-memory rate limiting & exponential lockout:** `auth_rate_limiter` in
    `backend/pulsarity/_core/webserver/routes/auth.py` (`AuthRateLimiter` from
    `backend/pulsarity/_core/webserver/_rate_limit.py`) reserves slots *before*
    password verification to block parallel bursts, enforces a per-IP sliding
    window (`20` attempts per `60s`), and applies identical per-account
    progressive lockouts (`5` failures → `15s` base doubling up to `900s`) for
    existing and non-existent usernames alike. Rejected requests return
    `429 TOO_MANY_REQUESTS` with a `Retry-After` header.
-   **Trusted reverse proxy IP resolution:** `webserver.trusted_proxies` in
    `config.json` (default `[]`) accepts IPv4/IPv6 addresses and CIDR subnets
    (e.g., `["127.0.0.1", "10.0.0.0/8"]`). `X-Forwarded-For` is ignored unless
    the direct ASGI peer belongs to a configured trusted proxy network; when
    trusted, `resolve_client_ip()` walks the `X-Forwarded-For` chain from right
    to left and selects the first untrusted hop so client-prepended headers
    cannot bypass per-IP rate limiting.

### Race Domain Entities (`protobuf/database.proto` → `database_pb2`)

Single-record endpoints use `LookupParams` (`id: int > 0`) and
`Model.get_by_id_with_attributes(path.id)` → `to_message()` (or
`204 NO_CONTENT`). List endpoints use `PaginationParams` (`cursor: int = 0`,
`limit: int = 10`) and `Model.iterable_to_message(...)`. All routes below set
`requires_auth=False` so `UNAUTHENTICATED` guest permissions apply while still
enforcing the declared `SystemPerms` scope.

| Method & Path | Handler | Permission (`SystemPerms`) | Params Model | Response Message (`database_pb2`) |
| :--- | :--- | :--- | :--- | :--- |
| `GET /pilots/{id:int}` | `get_pilot` | `PILOTS_READ` | `LookupParams` | `Pilot` (or `204`) |
| `GET /pilots` | `get_pilots` | `PILOTS_READ` | `PaginationParams` | `Pilots` |
| `GET /events/{id:int}` | `get_event` | `EVENTS_READ` | `LookupParams` | `RaceEvent` (or `204`) |
| `GET /events` | `get_events` | `EVENTS_READ` | `PaginationParams` | `RaceEvents` |
| `GET /events/{id:int}/raceclasses` | `get_raceclasses_for_event` | `EVENTS_READ` | `LookupParams`, `PaginationParams` | `RaceClasses` |
| `GET /raceclasses/{id:int}` | `get_raceclass` | `EVENTS_READ` | `LookupParams` | `RaceClass` (or `204`) |
| `GET /raceclasses/{id:int}/rounds` | `get_rounds_for_raceclass` | `EVENTS_READ` | `LookupParams`, `PaginationParams` | `Rounds` |
| `GET /rounds/{id:int}` | `get_round` | `EVENTS_READ` | `LookupParams` | `Round` (or `204`) |
| `GET /rounds/{id:int}/heats` | `get_heats_for_round` | `EVENTS_READ` | `LookupParams`, `PaginationParams` | `Heats` |
| `GET /heats/{id:int}` | `get_heat` | `EVENTS_READ` | `LookupParams` | `Heat` (or `204`) |

### UI Configuration (`protobuf/ui.proto` → `ui_pb2`)

All UI endpoints require authentication (`requires_auth=True`) and filter
returned elements by the caller's permissions via `ctx.user_permissions_ctx`.

| Method & Path | Handler | Internal Source | Response Message (`ui_pb2`) |
| :--- | :--- | :--- | :--- |
| `GET /ui-pages` | `get_pages` | `ctx.ui_registry.pages_to_message()` | `UIPages` |
| `GET /etree-mappings` | `get_etree_mappings` | `ctx.ui_registry.mappings_to_message()` | `UIETreeMapping` |
| `GET /etrees` | `get_etrees` | `ctx.ui_registry.etrees_to_message()` | `UIElementTrees` |
| `GET /markdown-fields` | `get_markdown_fields` | `ctx.ui_registry.markdown_fields_to_message()` | `UIMarkdownFields` |
| `GET /button-fields` | `get_button_fields` | `ctx.ui_registry.button_fields_to_message()` | `UIButtonFields` |
| `GET /value-fields` | `get_value_fields` | `ctx.ui_registry.value_fields_to_message()` | `UIValueFields` |
| `POST /value-fields/{id:int}` | `update_value_field` | `ctx.ui_registry.get_value_field()` + `apply_value_update_message()` (`UIValueUpdateRequest` → `204` / `403` / `404` / `422`) | — |
| `POST /button-fields/{id:int}/trigger` | `trigger_button_field` | `ctx.ui_registry.get_button_field()` + `UIButtonField.trigger()` (`204` / `403` / `404` / `422`) | — |
| `GET /all-elements` | `get_all_elements` | `ctx.ui_registry.all_elements_to_message()` | `UIData` |

### Timers & Schema Forms (`protobuf/http.proto` + `protobuf/ui.proto`)

Timer and race format form endpoints project `@field_schema` definitions via
`SchemaFormProjection` without touching `ctx.ui_registry`. Validation failures
(`TypeError` / `ValueError`) surface as `422` via `UserValidationError`.

| Method & Path | Handler | Permission (`SystemPerms`) | Request / Path Model | Response Payload |
| :--- | :--- | :--- | :--- | :--- |
| `GET /timers/registered` | `get_registered_timers` | `TIMERS_READ` | — | `http_pb2.RegisteredTimers` |
| `GET /timers/registered/{uid:str}/config-form` | `get_timer_config_form` | `TIMERS_READ` | `UidParams` | `ui_pb2.UIFormSchema` (or `404`) |
| `GET /timers` | `get_active_timers` | `TIMERS_READ` | — | `http_pb2.ActiveTimers` |
| `POST /timers` | `create_timer` | `TIMERS_WRITE` | `CreateTimerRequest` | `http_pb2.CreateTimerResponse` (`201`, or `404`/`422`) |
| `DELETE /timers/{id:str}` | `remove_timer` | `TIMERS_WRITE` | `TimerIdParams` | `204` (or `404`/`422`) |
| `PUT /timers/order` | `reorder_timers` | `TIMERS_WRITE` | `ReorderTimersRequest` | `204` (or `422`) |
| `GET /rulesets` | `get_registered_rulesets` | `EVENTS_READ` | — | `http_pb2.RegisteredRulesets` |
| `GET /rulesets/{uid:str}/form` | `get_ruleset_form` | `EVENTS_READ` | `UidParams` | `ui_pb2.UIFormSchema` (or `404`) |
| `GET /raceformats` | `get_raceformats` | `EVENTS_READ` | — | `http_pb2.RaceFormats` |
| `GET /raceformats/{id:int}/form` | `get_raceformat_form` | `EVENTS_READ` | `LookupParams` | `ui_pb2.UIFormSchema` (or `404`) |
| `POST /raceformats` | `create_raceformat` | `EVENTS_WRITE` | `RaceFormatRequest` | `http_pb2.RaceFormatData` (`201`, or `422`) |
| `PUT /raceformats/{id:int}` | `update_raceformat` | `EVENTS_WRITE` | `LookupParams`, `RaceFormatRequest` | `http_pb2.RaceFormatData` (`200`, or `404`/`422`) |

---

## Adding a New REST Endpoint

1.  **Define or reuse Protobuf messages** in `protobuf/` (`http.proto`,
    `database.proto`, or `ui.proto`). If you modify `.proto` files, regenerate
    bindings per `protobuf/README.md`.
2.  **Define route models** in
    `backend/pulsarity/_core/webserver/routes/_models.py`
    decorated with `@http_route_dataclass` (inheriting from `RequestModelType`,
    `QueryDataModelType`, or `PathDataModelType`), validating fields in
    `__post_init__` using the shared primitive validators from
    `pulsarity._core.fields` (raising `ValueError` for constraint failures and
    `TypeError` for improper types).
3.  **Implement the handler** with `@endpoint(...)`, specifying required
    `SystemPerms` / plugin scopes, `requires_auth`, and matching `request` /
    `query` / `path` arguments. Return `ProtobufResponse(message)` or
    `Response(status_code=...)`.
4.  **Register the `Route`** in `ROUTES` in the matching module under
    `backend/pulsarity/_core/webserver/routes/` (aggregated by `__init__.py`,
    specifying `methods=[...]` for non-`GET` routes).
5.  **Add tests** in `tests/test_webserver/test_routes.py` using
    `Content-Type: application/x-protobuf` headers and serialized Protobuf
    payloads.
