# Contributing to Pulsarity

Thank you for your interest in contributing! This guide covers the repository
structure, development setup, architectural conventions, and pull request
workflow.

> [!NOTE]
> Pulsarity is in early development. Interfaces and internal layouts may evolve
> rapidly.

## Repository Structure

```text
├── backend/
│   └── pulsarity/
│       ├── api/             # Public submodule interface for external plugins
│       ├── _core/           # Internal backend implementation (not for external plugins)
│       │   └── _protobuf/   # Generated protobuf modules and .pyi stubs (only edit for import-path fixes)
│       ├── _data/           # Static package data bundled in wheels (e.g. plugin-dev Agent Skill)
│       ├── _native/         # Built-in plugin-style implementations auto-imported at startup
│       └── _scripts/        # Internal benchmark harnesses exposed via `pulsarity benchmark`
├── frontend/                # Vue frontend source (Vue, Vite, Bun)
├── protobuf/                # Protocol Buffer definitions (.proto) and regeneration guide
├── tests/                   # Backend pytest suite
├── localization/            # Standalone uv workspace package (pulsarity-localization)
└── docs/                    # Sphinx documentation (project_dev/, plugin_dev/)
```

For a detailed breakdown of the backend and frontend package layouts and
subsystem responsibilities, see
[Project Architecture](docs/project_dev/index.md),
[Backend Architecture](docs/project_dev/backend/index.md), and
[Frontend Architecture](docs/project_dev/frontend/index.md).

## Development Setup

### Prerequisites

-   **Python `>=3.14,<3.16`** managed via [uv](https://docs.astral.sh/uv/) (CI
    tests standard and free-threaded builds: `3.14`, `3.14t`, `3.15`, and
    `3.15t` on Ubuntu and macOS)
-   **Protobuf compiler (`protoc`)** — see `protobuf/README.md` for required
    tooling and versions
-   **Bun** — frontend runtime and package manager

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

Run these from the repository root:

-   **Install the `docs` dependency group:**

    ```bash
    uv sync --group docs
    ```

-   **Build the HTML documentation** (outputs to `backend/pulsarity/docs`,
    which `uv run pulsarity` automatically mounts and serves at `/docs`;
    doctree caches are written to `docs/_build/doctrees`):

    ```bash
    uv run sphinx-build -b html -d docs/_build/doctrees docs backend/pulsarity/docs
    ```

### Frontend Commands

Run these from the repository root:

-   **Install dependencies:**

    ```bash
    bun install
    ```

-   **Start the local development server** (Vite HMR at `http://localhost:3000`,
    proxying `/api` HTTP/WebSocket requests and `/docs` to
    `http://localhost:5000`):

    ```bash
    bun run dev
    ```

    Run `uv run pulsarity` in a separate terminal for full-stack development.
    If you change the backend port away from `5000`, update
    `server.proxy["/api"].target` and `server.proxy["/docs"].target` in
    `frontend/vite.config.ts` to match.

-   **Build the production bundle** (outputs to
    `backend/pulsarity/frontend/index.html`, which `uv run pulsarity`
    automatically mounts and serves at `/`; without a build, the backend runs
    headless):

    ```bash
    bun run build
    ```

-   **Run the type checker:**

    ```bash
    bun run type-check
    ```

-   **Run the linter:**

    ```bash
    bun run lint
    ```

-   **Format code / check formatting:**

    ```bash
    bun run format
    bun run format:check
    ```

-   **Run unit and component tests:**

    ```bash
    bun run test
    bun run test:watch
    ```

    Tests run with Vitest in `happy-dom` and are colocated next to source files
    as `frontend/src/**/*.test.ts`.

## Development Guidelines

### Simplicity & Code Hygiene

-   **Prefer simpler solutions with less code:** Favor direct standard-library
    and native web-platform solutions over speculative abstractions, single-use
    wrappers, or unnecessary indirection.
-   **Delete dead internal code:** When refactoring internal code
    (`backend/pulsarity/_core/`, `frontend/src/`), update callers directly and
    remove obsolete helpers, unused branches, and redundant overrides instead
    of leaving compatibility shims behind. Keep cleanup scoped to the PR's
    focus, and preserve backward/wire compatibility on public boundaries
    (`backend/pulsarity/api/` and `protobuf/`).

### Protocol Buffers

All REST API and WebSocket communication between the backend and frontend is
serialized using Protocol Buffers. These `.proto` files are the communication
contract between the frontend and backend.

-   Follow [Protobuf Best Practices](https://protobuf.dev/best-practices/) when
    modifying definitions in `protobuf/`.
-   Follow the regeneration, import-path fix, and verification workflow in
    [protobuf/README.md](protobuf/README.md) whenever modifying `.proto` files:
    -   **Regenerate and commit Python files:**

        ```bash
        protoc --proto_path=protobuf --python_out=backend/pulsarity/_core/_protobuf --pyi_out=backend/pulsarity/_core/_protobuf protobuf/*.proto
        ```

    -   **Regenerate frontend TypeScript files** (gitignored; also generated
        automatically by `bun install` via `prepare` and explicitly in CI):

        ```bash
        bun run proto:gen
        ```

### Backend

-   **Documentation:** Current development guides live in `docs/project_dev/`
    (see [Project Architecture](docs/project_dev/index.md),
    [Backend Architecture](docs/project_dev/backend/index.md), and
    [Frontend Architecture](docs/project_dev/frontend/index.md)).
-   **Python Data Modeling:** Model domain records and configurations using
    Python standard library primitives (`dataclass`, `NamedTuple`, `TypedDict`,
    `Enum`/`Flag`, `dict`, `tuple`) with pure helper functions and lookup
    tables where appropriate. Do not introduce Pydantic or third-party
    validation libraries.
-   **Free-threading awareness:** CI tests free-threaded Python builds
    (`3.14t`, `3.15t`). Avoid relying on the GIL for thread safety and keep
    C-extension compatibility in mind.
-   **Plugin boundaries:** `backend/pulsarity/api/` is the restricted public
    interface exposed to external plugins; `backend/pulsarity/_core/` is
    internal. Changes to `backend/pulsarity/api/` affect community plugins—keep
    `docs/plugin_dev/`, `backend/pulsarity/_data/skills/pulsarity-plugin-dev/SKILL.md`,
    and `pyproject.toml` wheel `force-include` entries in sync, and expect
    careful review.
-   **Dependency pinning & versioning:**
    -   All direct and transitive runtime dependencies in the root
        `pyproject.toml` must be pinned to a single exact version (`==`).
    -   `[tool.uv]` enforces `exclude-newer = "7 days"` for dependency
        resolution (with tool-specific overrides documented in
        `pyproject.toml`).
    -   Project versions are managed dynamically via `versioningit` git tags
        (`pulsarity-v*`); do not hardcode version numbers in `pyproject.toml`.
-   **Static checks:** `ruff` enforces a strict ruleset (including Google-style
    docstrings on production code, `SLOT`, `PTH`, `TC`, `EM`, `TRY`, `T20`, and
    `PT` on `tests/`), and `ty` treats all rules as errors
    (`[tool.ty.rules] all = "error"`). Both exclude
    `backend/pulsarity/_core/_protobuf/`, and both check `backend/`,
    `localization/`, and `tests/`.
-   **Quality gates:**
    -   Before committing: run formatting (`uv run ruff format .`).
    -   During development: you may run targeted `pytest` subsets
        (`uv run pytest tests/...`) for faster feedback.
    -   **Test coverage:** Pure functions and deterministic logic must maintain
        100% statement and branch coverage, while impure functions should be
        tested within reason. Check coverage locally with `uv run pytest --cov`.
    -   Before opening a PR: ensure formatting check, linting
        (`uv run ruff check`), type checking (`uv run ty check`), and the full
        unit test suite (`uv run pytest`) pass.
-   **Testing & fixtures:** Reuse the shared context, database, HTTP client, and
    domain fixtures in [tests/conftest.py](tests/conftest.py)
    (`context_and_cleanup` is `autouse`; `database_init` is opt-in via
    `@pytest.mark.usefixtures("database_init")` or transitively through
    `client` and domain fixtures) instead of re-creating app or database state
    in individual tests.

### Frontend

-   **Documentation:** See
    [Frontend Architecture](docs/project_dev/frontend/index.md) for data flow,
    Pinia stores, routing, and dynamic UI element conventions.
-   **State & data management:** Favor readable data structures that support
    fast, efficient UI updates. Load data from the backend on demand and unload
    it when it is no longer needed; keep data in memory only if it is small and
    frequently accessed.
-   **Formatting:** Code is formatted with Prettier. Run `bun run format`
    before committing.
-   **Linting:** ESLint is configured in `frontend/eslint.config.mjs` with
    strict Vue and type-checked TypeScript rules. Run `bun run lint` before
    opening a PR (or `bun run lint:fix` to auto-fix).
-   **Testing:** Unit and component tests are configured in
    `frontend/vite.config.ts` using Vitest, `happy-dom`, and `@vue/test-utils`.
    Colocate tests next to source files (`*.test.ts`) and run `bun run test`
    before opening a PR.

### Localization

`localization/` is a separate Python project (`pulsarity-localization`)
co-located as a `uv` workspace member so it can be released on a different
cadence than the main application.

-   Its version is managed via `localization-v*` git tags.
-   Its dependencies in `localization/pyproject.toml` are intentionally left
    unpinned for compatibility across multiple versions of Pulsarity—do not pin
    them to exact versions.
-   **Default/fallback locale (`en-us`):**
    `localization/src/pulsarity_localization/locals/en-us.json` is the default
    and fallback locale pack. Whenever a new `messages` or `pluralization` key
    is introduced—whether in the frontend or in another locale file under
    `locals/`—an `en-us` entry must also be added to `en-us.json`.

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
