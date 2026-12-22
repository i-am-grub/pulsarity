# Contributing to Pulsarity

Thank you for your interest in contributing! This guide covers the repository
structure, development setup, architectural conventions, and pull request
workflow.

> **Note:** Pulsarity is in early development. Some directories and
> documentation referenced for the upcoming frontend migration are noted as
> planned below.

## Repository Structure

```text
├── backend/
│   └── pulsarity/
│       ├── api/             # Public submodule interface for external plugins
│       ├── _core/           # Internal backend implementation (not for external plugins)
│       │   └── _protobuf/   # Generated protobuf modules and .pyi stubs (only edit for import-path fixes)
│       └── _native/         # Built-in plugin-style implementations auto-imported at startup
├── frontend/                # (Planned, not yet migrated) Vue frontend (Vue, Vite, Bun)
├── protobuf/                # Protocol Buffer definitions (.proto) and regeneration guide
├── tests/                   # Backend pytest suite
├── localization/            # Standalone uv workspace package (pulsarity-localization)
└── docs/                    # Sphinx documentation (development/, project_dev/, plugin_dev/)
```

### Backend Package Map (`backend/pulsarity/`)

| Path | Scope | Responsibility |
| :--- | :--- | :--- |
| `api/` (`async/`, `sync/`) | Public | Restricted plugin interface (`pulsarity.api`), including `async/` and `sync/` subpackage placeholders |
| `api/events.py` | Public | Exposes event callback registration (`EventID`, `EvtPriority`) wrapping `_core/events/` via `ctx.event_broker` |
| `api/ruleset.py` | Public | Exposes ruleset base classes, `SoloRuleset`/`SoloLapsManager`, and `register_ruleset` wrapping `_core/race/` and `_core/timing_interface/` |
| `api/ui.py` | Public | Exposes `UIPage`, `UIETree`, `UI*Field`, and `SystemDefaultPerms` wrapping `_core/user_interface/` and `_core/database/` |
| `_core/ctx.py` | Internal | Holds process-wide singletons (`event_broker`, `race_manager`, `timer_manager`, `evt_loop`) and per-request/WebSocket `ContextVar`s |
| `_core/database/` | Internal | Tortoise ORM models for `system_db` (users, roles, permissions) and `event_db` (events, heats, slots, pilots, laps, signals, formats) |
| `_core/events/` | Internal | Priority-ordered `EventBroker`, server/client event definitions, and WebSocket event pub/sub registry |
| `_core/race/` | Internal | Race state machine (`RaceManager`, `RaceStateManager`), active ruleset lifecycle, and lap/signal metrics calculation |
| `_core/timing_interface/` | Internal | Lap timer abstraction (`TimerInterface`) and `TimerInterfaceManager` lap/signal ingestion queues |
| `_core/user_interface/` | Internal | Server-driven UI page and element registry with permission filtering and live `UIElementUpdate` notifications |
| `_core/utils/` | Internal | Config, logging, environment detection, background task tracking, WebSocket connection tracking, sorted collections, and crypto |
| `_core/webserver/` | Internal | Granian/Starlette ASGI app, SPA fallback, session/cookie auth, HTTP `@endpoint` routing, and `/ws/*` WebSockets |
| `_core/_protobuf/` | Internal | Auto-generated Python Protobuf modules and `.pyi` stubs compiled from `protobuf/*.proto` (only edit for import-path fixes) |
| `_native/` (`rulesets/`) | Internal | Auto-imported built-in rulesets (`fastest_lap`, `fastest_consec`, `first_to_lap`, `most_laps`, `most_progress`) built on `pulsarity.api` |

## Development Setup

### Prerequisites

-   **Python `>=3.14,<3.16`** managed via [uv](https://docs.astral.sh/uv/) (CI
    tests standard and free-threaded builds: `3.14`, `3.14t`, `3.15`, and
    `3.15t` on Ubuntu and macOS)
-   **Protobuf compiler (`protoc`)** — see `protobuf/README.md` for required
    tooling and versions
-   **Bun** *(for the planned `frontend/` migration)* — frontend runtime and
    package manager

### Backend Commands

Run these from the repository root:

-   **Install dependencies (including the `dev` group):**

    ```bash
    uv sync
    ```

-   **Start the backend server:**

    ```bash
    uv run pulsarity
    ```

-   **Run unit tests:**

    ```bash
    uv run pytest
    ```

    Tests run with `pytest-asyncio` (`asyncio_mode = "auto"`),
    `--strict-markers`, and `pytest-randomly` (execution order is randomized, so
    tests must be isolated).

-   **Run the linter:**

    ```bash
    uv run ruff check
    ```

-   **Run the import sort check (also checked in CI):**

    ```bash
    uv run ruff check --select I
    ```

-   **Run the type checker:**

    ```bash
    uv run ty check
    ```

-   **Format code / check formatting:**

    ```bash
    uv run ruff format .
    uv run ruff format --check --diff
    ```

### Documentation Commands

See [Building the Documentation Locally](docs/development/local_docs.rst) for
installing the `docs` dependency group and building the HTML documentation
with Sphinx.

### Frontend Commands (Planned)

> `frontend/` has not yet been migrated into this repository. These commands
> apply once the migration lands and should be run from the `frontend/`
> directory (`cd frontend`). Until then, built frontend assets can be placed or
> symlinked at `backend/pulsarity/frontend/index.html` to be served by the
> backend—see
> [Running the Full Stack Application](docs/development/full_stack_dev.rst).

-   **Install dependencies:**

    ```bash
    bun install
    ```

-   **Start the local development server:**

    ```bash
    bun run dev
    ```

-   **Run the type checker:**

    ```bash
    bun run type-check
    ```

-   **Run the formatter:**

    ```bash
    bun run format
    ```

No frontend linter or test command is configured yet.

## Development Guidelines

### Protocol Buffers

All REST API and WebSocket communication between the backend and frontend is
serialized using Protocol Buffers. These `.proto` files are the communication
contract between the frontend and backend.

-   Follow [Protobuf Best Practices](https://protobuf.dev/best-practices/) when
    modifying definitions in `protobuf/`.
-   Follow the regeneration, import-path fix, and verification workflow in
    [protobuf/README.md](protobuf/README.md) whenever modifying `.proto` files,
    and commit the updated generated files alongside your changes.

## Development Guidelines

### Protocol Buffers

All REST API and WebSocket communication between the backend and frontend is
serialized using Protocol Buffers. These `.proto` files are the communication
contract between the frontend and backend.

-   Follow [Protobuf Best Practices](https://protobuf.dev/best-practices/) when
    modifying definitions in `protobuf/`.
-   Follow the regeneration, import-path fix, and verification workflow in
    [protobuf/README.md](protobuf/README.md) whenever modifying `.proto` files,
    and commit the updated generated files alongside your changes.

### Backend

-   **Documentation:** Current development guides live in `docs/development/`
    and `docs/project_dev/backend/` (see
    [Backend Architecture & Data-Flow Overview](docs/development/architecture.md)
    and [Backend Architecture](docs/project_dev/backend/index.rst); additional
    frontend architecture docs under `docs/project_dev/frontend` are planned).
-   **Data-Driven Design:** Build data structures using Python standard library
    collections (`dataclass`, `TypedDict`, `NamedTuple`, `dict`, `list`, etc.).
    Do not introduce Pydantic or third-party validation models.
-   **Free-threading awareness:** CI tests free-threaded Python builds
    (`3.14t`, `3.15t`). Avoid relying on the GIL for thread safety and keep
    C-extension compatibility in mind.
-   **Plugin boundaries:** `backend/pulsarity/api/` is the restricted public
    interface exposed to external plugins; `backend/pulsarity/_core/` is
    internal. Changes to `backend/pulsarity/api/` affect community
    plugins—document them in `docs/` and expect careful review.
-   **Dependency pinning & versioning:**
    -   All direct and transitive runtime dependencies in the root
        `pyproject.toml` must be pinned to a single exact version (`==`).
    -   `[tool.uv]` enforces `exclude-newer = "7 days"` for dependency
        resolution (with tool-specific overrides documented in
        `pyproject.toml`).
    -   Project versions are managed dynamically via `versioningit` git tags
        (`pulsarity-v*`); do not hardcode version numbers in `pyproject.toml`.
-   **Static checks:** `ruff` enforces a strict ruleset (including Google-style
    docstrings, `SLOT`, `PTH`, `TC`, `EM`, `TRY`, and `T20`), and `ty` treats
    all rules as errors (`[tool.ty.rules] all = "error"`). Both exclude
    `backend/pulsarity/_core/_protobuf/`, and `ty` currently checks `backend/`
    only.
-   **Quality gates:**
    -   Before committing: run formatting (`uv run ruff format .`).
    -   During development: you may run targeted `pytest` subsets
        (`uv run pytest tests/...`) for faster feedback, as tests for the race
        state machine and authentication requests (which include artificial
        security delays) can take longer to run.
    -   Before opening a PR: ensure formatting check, linting
        (`uv run ruff check`), type checking (`uv run ty check`), and the full
        unit test suite (`uv run pytest`) pass.
-   **Testing & fixtures (`tests/conftest.py`):**
    -   `context_and_cleanup` (`autouse=True`) initializes `ctx.evt_loop`,
        `ctx.event_broker`, `ctx.race_manager`, and `ctx.timer_manager` per
        test, then awaits `background.shutdown(5)` and calls `clear_register()`
        on teardown to clear `TimerInterfaceManager`, `RaceRulesetManager`,
        `EventBroker`, and UI element/page stores.
    -   `database_init` (`autouse=True`) initializes in-memory SQLite Tortoise
        ORM databases (`system` and `event`), generates schemas, runs
        `setup_default_objects()`, and closes connections on teardown.
    -   Reuse shared fixtures in `tests/conftest.py` instead of re-creating
        app/DB state: `client`, `user_creds`, and `authed_client` for ASGI HTTP
        tests (`httpx2.AsyncClient`), and `limited_schedule`,
        `limited_no_ot_schedule`, `unlimited_schedule`, `basic_event`,
        `basic_raceclass`, `basic_round`, `basic_heat`, and `basic_slot` for
        race domain tests.

### Frontend (Planned)

-   **Documentation:** Dedicated frontend architecture docs are planned under
    `docs/project_dev/frontend`.
-   **State & data management:** Favor readable data structures that support
    fast, efficient UI updates. Load data from the backend on demand and unload
    it when it is no longer needed; keep data in memory only if it is small and
    frequently accessed.
-   **Formatting:** Code is formatted with Prettier. Run `bun run format` before
    committing.
-   **Linting:** We plan to adopt a frontend linter in the future; keep code
    clean and idiomatic in the meantime.

### Localization

`localization/` is a separate Python project (`pulsarity-localization`)
co-located as a `uv` workspace member so it can be released on a different
cadence than the main application.

-   Its version is managed via `localization-v*` git tags.
-   Its dependencies in `localization/pyproject.toml` are intentionally left
    unpinned for compatibility across multiple versions of Pulsarity—do not pin
    them to exact versions.
-   Note licensing: the root project is licensed under **Apache-2.0**, while
    `localization/` is licensed under **MIT**.

## Pull Request Workflow

1.  **Discuss large changes first:** Consider opening an issue before starting
    large architectural changes or modifying the plugin API
    (`backend/pulsarity/api/`).
2.  **Branch off `main`:** Always create a new branch from `main` for your work.
    Never open a PR directly from `main`.
3.  **Keep PRs focused:** Submit one focused change per branch and pull request.
4.  **Update tests and docs:** Update `tests/` and relevant files in `docs/` in
    the same PR as the behavior they describe.
5.  **Write a clear PR description:**
    -   Explain what changed and why the change is needed.
    -   Explicitly disclose whether AI tools were used to generate or assist
        with the code, tests, or documentation.

## Developing Plugins

Plugins live outside this repository. If you are building a plugin or modifying
the backend's plugin interface (`backend/pulsarity/api/`), refer to the plugin
development guides in `docs/plugin_dev/`.