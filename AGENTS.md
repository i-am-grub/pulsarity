# Agent Instructions

## Mandatory Context & Skills

-   **Read `CONTRIBUTING.md` first:** Before making any changes, read
    `CONTRIBUTING.md` at the repository root and follow its repository
    structure, setup, architectural conventions, and PR standards.
-   **Backend architecture reference:** See `docs/development/architecture.md`
    for the backend startup lifecycle, `pulsarity._core.ctx` state, subsystem
    map, and end-to-end data flows.
-   **Check `.agents/` if present:** If an `.agents/` directory exists, inspect
    it for domain-specific skills, workflows, or prompts relevant to the area
    you are modifying.

## Repository Boundaries

-   `backend/pulsarity/api/` is the public plugin interface (imported externally
    as `pulsarity.api`). `backend/pulsarity/_core/` is internal.
-   `backend/pulsarity/_core/_protobuf/` contains generated Python protobuf code
    and `.pyi` stubs.
-   `frontend/` contains the Vue frontend source and configs (`vite.config.ts`,
    `eslint.config.mjs`, `tsconfig*.json`, and `buf.gen.json`); `package.json`,
    `bun.lock`, and `.prettierignore` live at the repository root so all
    `bun run` commands work from the root (`bun run build` outputs to
    `backend/pulsarity/frontend/`). Generated frontend protobuf modules under
    `frontend/src/protobuf/` are gitignored and generated via `bun run proto:gen`
    (also run automatically on `bun install` via `prepare`).
-   `localization/` is a standalone `uv` workspace member
    (`pulsarity-localization`) with intentionally unpinned dependencies in
    `localization/pyproject.toml` and an `MIT` license (root project is
    `Apache-2.0`).

## Critical Agent Rules

-   **Python Data Modeling:** Model backend data structures using Python
    standard library primitives (`dataclass`, `NamedTuple`, `TypedDict`,
    `Enum`/`Flag`, `dict`, `tuple`) following
    `.agents/skills/python-data-modeling/SKILL.md`. Never add Pydantic or
    third-party data validation libraries.
-   **Plugin API stability (`backend/pulsarity/api/`):** Do not introduce
    breaking changes to `backend/pulsarity/api/` unless explicitly requested.
    Any change to this interface requires updating plugin documentation in
    `docs/` and tests in `tests/`.
-   **Coupled updates:** Whenever you modify behavior, update the corresponding
    tests in `tests/` and documentation in `docs/` in the same task.
-   **Requirement-driven testing:** Derive tests from requirements, docs, and
    contracts—not by mirroring existing implementation code. Verify bugfix and
    new-feature tests fail when the desired behavior is absent or broken, and
    pair fast unit tests with vertical-slice integration or E2E coverage
    following `.agents/skills/effective-pytest/SKILL.md`,
    `.agents/skills/effective-vitest/SKILL.md`, and
    `.agents/skills/effective-playwright/SKILL.md`.
-   **Localization default (`en-us`):**
    `localization/src/pulsarity_localization/locals/en-us.json` is the default
    and fallback locale pack. Whenever a new `messages` or `pluralization` key
    is introduced—whether in the frontend or in another locale file—add a
    corresponding `en-us` entry to `en-us.json`.
-   **Frontend state & memory:** Load data from the backend on demand and
    unload it when no longer needed; keep data in memory only if it is small and
    frequently accessed.
-   **Frontend best practices & browser support:** Follow
    `.agents/skills/typescript-data-modeling/SKILL.md`,
    `.agents/skills/vue-architecture/SKILL.md`, and
    `.agents/skills/modern-web-ui/SKILL.md` when authoring or reviewing frontend
    code. Default to **Baseline Widely Available** web platform features; gate
    Newly Available features behind `@supports` or feature detection with
    graceful degradation.

## Protocol Buffers Workflow

-   All REST API and WebSocket payloads use Protocol Buffers defined in
    `protobuf/`.
-   Follow the regeneration workflow in `protobuf/README.md` when modifying
    `.proto` files, committing regenerated Python files under
    `backend/pulsarity/_core/_protobuf/` alongside `.proto` changes (frontend
    TypeScript protobuf files under `frontend/src/protobuf/` are gitignored and
    regenerated locally and in CI via `bun run proto:gen`).
-   **Python import path fix:** Generated files in
    `backend/pulsarity/_core/_protobuf/` may require manual edits after `protoc`
    to fix import paths when a `.proto` file imports another custom `.proto`
    file (for example, `import pulsarity._core._protobuf.ui_pb2 as ui__pb2`). Do
    not make other manual edits to generated files.
-   Verify protobuf changes with `uv run ty check`, `uv run pytest`,
    `bun run proto:gen`, `bun run type-check`, and `bun run test` after
    regenerating.
-   **Backend HTTP/WS payload changes:** Because the frontend relies on synced
    protobuf schemas and lightweight boundary mappers (including direct decoded
    Protobuf-ES messages on bulk/hot paths), verify affected consumers under
    `frontend/src/api/` whenever changing backend HTTP/WS response shapes,
    status codes, or omitted submessages.

## Verification Commands

Run all applicable static checks from the repository root before completing a
task (do not leave lint, formatting, or type errors unresolved).

### Backend

```bash
uv run ruff format --check --diff
uv run ruff check
uv run ruff check --select I
uv run ty check
```

### Frontend

```bash
bun run format:check
bun run lint
bun run type-check
bun run build
```

For tests, run targeted `uv run pytest <path>` subsets during development for
speed (tests for the race state machine and authentication requests—which include
artificial security delays—can take a while). Run the full test suite before
opening a pull request:

```bash
uv run pytest
```

Notes:

-   `ty` treats all rules as errors (`all = "error"`) and checks `backend/`,
    `localization/`, and `tests/`; `ruff` enforces strict rules across all
    three (including Google-style docstrings in production code, `D1`
    docstrings and `PT` rules in `tests/`).
-   `pytest-randomly` randomizes test execution order—ensure tests are isolated
    and order-independent.
-   **Test coverage:** Pure functions and deterministic logic must maintain
    100% statement and branch coverage (check locally via
    `uv run pytest --cov`), while impure functions should be tested within
    reason.
-   **Writing tests:** Follow `.agents/skills/effective-pytest/SKILL.md` and
    reuse shared fixtures in `tests/conftest.py`.
-   If modifying `localization/`, check `ruff` formatting/linting and `ty` type
    checking, and verify workspace resolution via `uv sync` at the root.

## Git & Safety Guardrails

-   Do not commit or push changes unless explicitly requested by the user.
-   Never commit or propose changes directly on `main`; work on a dedicated,
    single-purpose branch off `main`.
-   Do not add or update dependencies in `pyproject.toml`,
    `localization/pyproject.toml`, or `package.json` without explicit user
    confirmation.
-   When drafting PR descriptions or summaries for the user, include the
    AI-assistance disclosure required by `CONTRIBUTING.md`.
