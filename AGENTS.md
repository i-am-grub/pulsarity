# Agent Instructions

## Mandatory Context & Skills

-   **Read `CONTRIBUTING.md` first:** Before making any changes, read
    `CONTRIBUTING.md` at the repository root and follow its repository
    structure, setup, architectural conventions, and PR standards.
-   **Architecture reference:** See `docs/project_dev/index.md`
    (`docs/project_dev/backend/index.md` and
    `docs/project_dev/frontend/index.md`) for system boundaries, subsystem
    maps, and end-to-end data flows.
-   **Check `.agents/` if present:** If an `.agents/` directory exists, inspect
    it for domain-specific skills, workflows, or prompts relevant to the area
    you are modifying.

## Repository Boundaries

-   `backend/pulsarity/api/` is the public plugin interface (imported externally
    as `pulsarity.api`). `backend/pulsarity/_core/` is internal.
-   `backend/pulsarity/_data/` holds static package data bundled in wheels
    (including the `pulsarity-plugin-dev` Agent Skill), and
    `backend/pulsarity/_scripts/` holds internal benchmark harnesses exposed via
    `pulsarity benchmark`.
-   `backend/pulsarity/_core/_protobuf/` contains generated Python protobuf code
    and `.pyi` stubs.
-   `frontend/` contains the Vue frontend source and configs (`vite.config.ts`,
    `eslint.config.mjs`, `tsconfig*.json`, and `buf.gen.json`); `package.json`,
    `bun.lock`, and `.prettierignore` live at the repository root so all
    `bun run` commands work from the root (`bun run build` outputs to
    `backend/pulsarity/frontend/`). Generated frontend protobuf modules under
    `frontend/src/protobuf/` are gitignored and generated via
    `bun run proto:gen` (also run automatically on `bun install` via
    `prepare`).
-   `localization/` is a standalone `uv` workspace member
    (`pulsarity-localization`) with intentionally unpinned dependencies in
    `localization/pyproject.toml`.

## Critical Agent Rules

-   **Simplicity & deletion over layering:** Favor the simplest direct solution
    with less code over adding wrappers, speculative abstractions, or extra
    indirection for a single use case. Inside internal code
    (`backend/pulsarity/_core/`, `frontend/src/`), prefer updating callers and
    deleting dead code, unused branches, or obsolete helpers rather than
    keeping compatibility shims (while preserving stability on public/wire
    boundaries like `backend/pulsarity/api/` and `protobuf/`). Keep cleanup
    scoped to the area you are changing so PRs stay focused.
-   **Backend architecture, style & data modeling:** Model backend data
    structures using Python standard library primitives (`dataclass`,
    `NamedTuple`, `TypedDict`, `Enum`/`Flag`, `dict`, `tuple`) following
    `.agents/skills/python-data-modeling/SKILL.md`—never add Pydantic or
    third-party validation libraries. Follow
    `.agents/skills/pulsarity-backend/SKILL.md` for free-threaded Python
    (`3.14t`/`3.15t`) concurrency, Starlette `@endpoint`/WebSocket handlers,
    Tortoise ORM conventions, `pulsarity.api` hygiene, Google-style docstrings
    on **both public and private** methods/helpers, attribute docstrings
    (including `@dataclass` fields and `self._attr` assignments in `__init__`)
    with **no blank line** before the next attribute, and readable vertical
    whitespace (blank lines separating unrelated logical groups and surrounding
    `if`/`for`/`while`/`try`/`with` blocks).
-   **Plugin API stability (`backend/pulsarity/api/`):** Do not introduce
    breaking changes to `backend/pulsarity/api/` unless explicitly requested.
    Any change to this interface or plugin conventions/loading requires updating
    plugin documentation in `docs/plugin_dev/`, the bundled Agent Skill at
    `backend/pulsarity/_data/skills/pulsarity-plugin-dev/SKILL.md`,
    `[tool.hatch.build.targets.wheel.force-include]` in `pyproject.toml` (when
    adding or removing a `docs/plugin_dev/*.md` guide), and tests in `tests/`.
-   **Coupled updates & docs:** Whenever you modify behavior, update the
    corresponding tests in `tests/` (or colocated `*.test.ts`) and
    documentation in `docs/` in the same task, following
    `.agents/skills/google-markdown-style/SKILL.md` for Markdown and
    Sphinx/MyST conventions.
-   **Requirement-driven testing:** Derive tests from requirements, docs,
    protobuf schemas, and domain invariants—never by mirroring existing
    implementation code. If requirements or edge-case contracts are ambiguous,
    ask the user instead of guessing. Verify bugfix and new-feature tests fail
    when the desired behavior is absent or broken (red-to-green), cover both
    positive and negative paths, and pair focused unit tests with
    vertical-slice integration coverage following
    `.agents/skills/effective-pytest/SKILL.md` (backend) and
    `.agents/skills/effective-vitest/SKILL.md` (frontend). Playwright E2E is
    planned but not yet installed in this repository.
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
    `protobuf/`. Follow `.agents/skills/protobuf-contracts/SKILL.md` and
    `protobuf/README.md` for wire-safe schema evolution, dual codegen, and
    cross-stack verification.
-   Commit regenerated Python bindings under
    `backend/pulsarity/_core/_protobuf/` (applying only the
    `pulsarity._core._protobuf.*` import-path fix when one `.proto` imports
    another); regenerate gitignored frontend TypeScript modules via
    `bun run proto:gen`.
-   Verify protobuf and HTTP/WS payload changes across affected
    `frontend/src/api/` consumers with `uv run ty check`, `uv run pytest`,
    `bun run proto:gen`, `bun run type-check`, `bun run lint`, and
    `bun run test`.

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

For fast iteration, you can run targeted `uv run pytest <path>` subsets during
development, and run the full test suite before opening a pull request:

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
