---
name: pulsarity-backend
description: >-
  Author and review Pulsarity backend code across Python 3.14–3.15
  free-threaded concurrency, Starlette REST/WebSocket handlers, Tortoise ORM
  dual-DB models, `pulsarity._core.ctx`, and the public `pulsarity.api` plugin
  boundary. Use when editing `backend/pulsarity/` or reviewing backend changes.
---

# Pulsarity Backend Architecture & Hygiene

Pair this skill with `.agents/skills/python-data-modeling/SKILL.md` for data
structures and pure helpers, and consult `docs/project_dev/backend/` for full
subsystem reference tables rather than duplicating them.

## Core Practices

### 1. Free-Threaded Python (`3.14t`/`3.15t`) & Async Concurrency

CI tests standard and free-threaded builds (`3.14`, `3.14t`, `3.15`, `3.15t`)
on Ubuntu and macOS:

-   **Never rely on the GIL:** Do not assume dict/list mutations or module
    globals are thread-safe across worker threads. Keep shared mutable state on
    the asyncio event loop or guard cross-thread access explicitly.
-   **Avoid async contamination (function coloring):** Keep functions
    synchronous unless they genuinely `await` I/O. Resolve async inputs (such as
    database queries or dynamic `ChoiceProvider`s) at the outer boundary and
    pass resolved values into synchronous builders and core logic rather than
    making whole call chains `async def`.
-   **Keep the event loop non-blocking:** Offload CPU-heavy or blocking work
    (such as Argon2 hashing) with `loop.run_in_executor(...)` (or helpers in
    `pulsarity._core.utils.asyncio`) and use `anyio.open_file` for file I/O.
-   **Structured concurrency & background tasks:** Prefer `asyncio.TaskGroup`
    for scoped concurrent work. Schedule fire-and-forget coroutines via
    `ctx.background_tasks.add_background_task()` (`BackgroundTaskManager` in
    `pulsarity._core.utils.background`) so shutdown awaits and cleans them up
    cleanly.
-   **`ContextVar` discipline:** Request and WebSocket state flows through
    `ctx.request_ctx`, `ctx.websocket_ctx`, and `ctx.user_permissions_ctx`
    (`backend/pulsarity/_core/ctx.py`). Keep all three without a `default` and
    read `ctx.user_permissions_ctx.get()` without fallback arguments (never
    `.get(frozenset())`) so missing or broken context propagation fails loudly
    with `LookupError` instead of silently degrading to empty permissions.
    Always reset tokens in a `finally` block when binding `ContextVar`s
    directly (including in unit tests that call permission-aware code outside
    an HTTP/WebSocket handler).
-   **Keep managers cohesive (avoid God objects):** Keep subsystem managers
    (`TimerInterfaceManager`, `RaceManager`, etc.) focused on core domain
    lifecycle and dispatch. Extract secondary concerns—such as live UI
    projection, coalesced async sync loops, or transport adapters—into a
    focused internal collaborator class (e.g., `TimerUIBinding` in
    `_ui_bindings.py`) rather than adding orchestration methods and state onto
    the manager.

### 2. Starlette REST & WebSocket Event Conventions

-   **REST endpoints (`backend/pulsarity/_core/webserver/http.py`):** Define
    request, query, and path models with `@http_route_dataclass` inheriting
    from `RequestModelType`, `QueryDataModelType`, or `PathDataModelType`, and
    wrap handlers with `@endpoint(...)` (`_wrapper.py`). Raise `ValueError` in
    `from_protobuf()` or `__post_init__` for `422` validation errors, return
    `ProtobufResponse(msg)` or `Response(status_code=HTTPStatusCodes.xxx)`, and
    register routes in `ROUTES`. See `docs/project_dev/backend/rest_api.md`.
-   **WebSocket events (`backend/pulsarity/_core/events/`):** Register inbound
    commands with `@client_event` (`ClientEventData`) and outbound pushes with
    `@server_event` (`ServerEventData`). Use `EventBroker.publish()` for
    WebSocket-only broadcasts and `trigger()` / `trigger_background()` when
    registered plugin callbacks must also run. See
    `docs/project_dev/backend/websockets.md`.
-   **Cache invalidation:** When mutating data cached by `@alru_cache` (such as
    `User.get_authentication_by_uuid` or `get_localization_pack`), clear or
    invalidate the cache explicitly.

### 3. Tortoise ORM Dual-DB Conventions (`backend/pulsarity/_core/database/`)

-   **Two Tortoise apps:** Keep auth/RBAC models (`User`, `Role`, `Permission`)
    in the `system` app and race domain/telemetry models in the `event` app.
-   **`PulsarityRaceBase` metaclass caveat:** Tortoise's metaclass shadows
    `__class_getitem__`, so subclasses of `PulsarityRaceBase` cannot specify
    generic type arguments in the class header.
-   **Sequence locks & custom fields:** Acquire class-level `asyncio.Lock`
    (`RaceClass.lock`, `Round.lock`, `Heat.lock`) when claiming sequential
    numbers. `ProtobufField` stores raw bytes and does not support queryset
    filtering or `.update()`. See `docs/project_dev/backend/database.md`.

### 4. Public Plugin API Boundary (`backend/pulsarity/api/`)

-   **Strict stability:** Treat `pulsarity.api` (`events`, `fields`, `ruleset`,
    `timing`) as a semver-governed external contract. Do not make breaking
    changes to exports, signatures, or runtime semantics unless explicitly
    requested.
-   **No `_core` leakage:** Never expose internal `pulsarity._core` types or
    implementation details through `pulsarity.api` signatures or re-exports.
-   **Minimal-export rule:** Do not mirror all of `pulsarity._core` through
    `pulsarity.api`—only export specific high-level plugin features (such as
    rulesets, timers, and events) and the functions, helpers, and types directly
    required to configure or use them. Hide internal metadata classes, unused
    telemetry types, and low-level type aliases.
-   **Sphinx-ready Google docstrings:** `docs/conf.py` uses
    `sphinx.ext.napoleon` with `always_document_param_types = True`. Document
    public classes, functions, parameters, returns, and raised exceptions in
    Google style, and update `docs/plugin_dev/`,
    `backend/pulsarity/_data/skills/pulsarity-plugin-dev/SKILL.md`, and `tests/`
    alongside any API change.

### 5. Code Style, Docstrings & Vertical Whitespace

-   **Docstrings on private methods & helpers:** Write concise Google-style
    docstrings on private methods and module-level `_helper` functions (not
    just public APIs), including `Args:` / `Returns:` / `Raises:` when
    non-obvious.
-   **Class & instance attribute docstrings:** When documenting class attributes,
    fields, enum members, or instance attributes (e.g., Tortoise ORM fields,
    `@dataclass` fields, `Enum` members, or `self._attr` assignments in
    `__init__`), place a one-line docstring (`"""..."""`) directly beneath the
    attribute definition so Sphinx and IDEs render the description, and do
    **not** put a blank line between that docstring and the next field, member,
    or `self._attr` assignment:

    ```python
    @dataclass(frozen=True, slots=True)
    class Example:
        uid: str
        """Unique identifier."""
        index: int
        """Zero-based order index."""
    ```
-   **Vertical whitespace for readability:** Match the repository's airy,
    scannable layout (while staying compatible with `ruff format`):
    -   Put a blank line between distinct logical groups of unrelated
        statements (e.g., input extraction, state mutation, logging, response
        construction, and `return`).
    -   Put a blank line **before and after** indented control-flow blocks
        (`if`/`elif`/`else`, `for`, `while`, `try`/`except`, `with`/`async
        with`) when adjacent to other statements in the same scope.
    -   Do not add a blank line immediately after a `def` header/docstring or
        opening block header, or between `if`/`elif`/`else` and
        `try`/`except`/`finally` clauses.

### 6. Repo `ruff` and `ty` Rules That Trip Agents Up

-   `ty` enforces `all = "error"` across `backend/`, `localization/`, and
    `tests/`; fix types cleanly instead of adding `# type: ignore`.
-   Annotate `@contextmanager` functions with `-> Generator[T]` (not
    `-> Iterator[T]`, which triggers `ty`'s `deprecated` rule).
-   `ty` does not invalidate `@property` narrowing across `await` boundaries
    (triggering `redundant-condition-strict` on re-checks after `await`); use a
    method call (e.g., `self._is_active()`) when re-checking mutable state
    across `await`.
-   Assign exception messages to a variable before raising (`msg = ...; raise
    ValueError(msg)`) to satisfy `EM101`/`EM102`.
-   Use `pathlib.Path` (`PTH`), `__slots__` (`SLOT`), timezone-aware UTC
    datetimes (`DTZ`), lazy `%s` logging (`G`), no `print()` (`T20`), and
    `if TYPE_CHECKING:` for type-only imports (`TC`).

## Guardrails & Verification

-   Keep internal `_core/` refactors simple: update internal call sites and
    delete dead code instead of leaving compatibility shims.
-   Verify `uv run ruff format --check --diff`, `uv run ruff check`,
    `uv run ruff check --select I`, `uv run ty check`, and `uv run pytest`.
