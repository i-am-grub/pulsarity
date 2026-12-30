---
name: effective-pytest
description: >-
  Write isolated, maintainable, high-signal Python tests with pytest in
  `tests/`. Covers observable behavior, vertical-slice integration, pure-logic
  edge cases, `tests/conftest.py` fixtures, async/free-threaded hygiene, and
  `pytest-randomly` debugging. Use when writing, refactoring, or debugging
  backend tests.
---

# Effective Pytest Design

Follow the universal requirement-driven testing rules in `AGENTS.md` (derive
cases from specs/schemas rather than existing code, ask on ambiguity, verify
red-to-green failures, and cover both allowed and rejected paths). Apply the
backend-specific pytest conventions below.

## Core Practices

### 1. Observable Behavior and Vertical Slices

-   **Assert observable outcomes:** Check return values, state transitions,
    persisted SQLite rows, emitted events, or HTTP/WebSocket protobuf
    responses—not private helper calls or internal attributes.
-   **Pair unit tests with vertical slices:** Keep combinatorial edge cases in
    fast unit tests, and cover each user-facing backend capability with at
    least one end-to-end backend slice (e.g., HTTP/WS request → domain logic →
    SQLite persistence and emitted events) so unwired boundaries fail loudly.
-   **Arrange-Act-Assert & contract naming:** Test one logical scenario per
    function with descriptive names (`test_race_start_rejects_empty_heat`).

### 2. Pure Logic: Beyond 100% Coverage

Pure functions, deterministic data structures, and scoring/state logic must
maintain **100% statement and branch coverage** (`uv run pytest --cov`), but
coverage is only a floor. Systematically test:

-   **Boundaries & degenerate inputs:** Empty sequences, single elements,
    zero/negative numbers, exact thresholds (`<`, `==`, `>`), and out-of-range
    indices.
-   **Ties, duplicates, & ordering:** Equal scores, shared ranks, tiebreaker
    precedence, and out-of-order inputs.
-   **Feature interactions:** Flag/mode combinations (e.g., holeshot × main vs.
    overtime × primary vs. split timers).
-   **Mutation, removal, & cache invalidation:** Updating/removing entries
    (including the only or leading item) and verifying cached values recompute.
-   **Error contracts:** Out-of-domain inputs raising specific exceptions,
    asserted with `pytest.raises(ValueError, match="...")`.

Collapse repetitive cases with `@pytest.mark.parametrize` and explicit
`pytest.param(..., id=...)` labels:

```python
import pytest


@pytest.mark.parametrize(
    ("laps", "expected"),
    [
        pytest.param([], None, id="no-laps"),
        pytest.param([12.5, 11.8, 12.1], 11.8, id="fastest-of-three"),
    ],
)
def test_best_lap(laps: list[float], expected: float | None) -> None:
    """Return the shortest lap time, or None when no laps exist."""
    assert best_lap(laps) == expected
```

### 3. Reuse `tests/conftest.py` Fixtures & Know Repo Gotchas

Check `tests/conftest.py` before constructing app, database, or domain state:

-   **Context & DB setup:** `context_and_cleanup` (`autouse`) populates `ctx`
    (`evt_loop`, `event_broker`, `race_manager`, `timer_manager`, registries),
    resets `auth_rate_limiter`, awaits `background.shutdown(5)`, and clears
    `User.get_authentication_by_uuid`. `database_init` is opt-in (requested via
    `@pytest.mark.usefixtures("database_init")` or transitively through
    `client`, `authed_client`, and domain fixtures); it sets up in-memory
    SQLite for both `system` and `event` Tortoise apps and seeds default records
    via `setup_default_objects()` using a session-cached Argon2 hash.
-   **HTTP client base mount:** `client` mounts `generate_api_application()` at
    `/` (not `/api`), so test HTTP paths hit `/login`, `/pilots`, etc., with
    `headers={"Content-Type": "application/x-protobuf"}`.
-   **Authenticated client:** `authed_client` attaches a signed StarSessions
    cookie for the default admin user (exercising `SessionMiddleware`,
    `PulsarityAuthBackend`, and RBAC without repeating `POST /login`). Use
    `client` when testing unauthenticated routes or `/login` itself.
-   **Domain fixtures:** Reuse `basic_event`, `basic_raceclass`, `basic_round`,
    `basic_heat`, `basic_slot`, and `*_schedule` (`RaceFormat`) fixtures.

### 4. Fakes, Async, Free-Threading, and Static Checks

-   **Prefer real boundaries & small fakes:** Use the in-memory SQLite DB and
    minimal fakes instead of deep `unittest.mock.patch` chains; mock only at
    external edges (serial/hardware I/O, network, clocks, env vars).
-   **`asyncio_mode = "auto"`:** Write plain `async def test_*` functions
    without `@pytest.mark.asyncio`. Never synchronize with `asyncio.sleep(...)`;
    await an explicit `asyncio.Event`, queue, or task handle, and cancel/await
    spawned tasks before returning.
-   **Random order & free-threading (`3.14t`/`3.15t`):** `pytest-randomly`
    shuffles order every run and CI runs free-threaded Python. Keep tests free
    of cross-test globals or shared mutable state. Reproduce ordering bugs with:

    ```bash
    uv run pytest --randomly-seed=<seed> tests/path/to_test.py -k test_name
    ```

-   **`ruff` & `ty` test rules:** `tests/` enforces `D1` docstrings on test
    modules/functions, `PT` pytest rules, `TC` (`if TYPE_CHECKING:` for
    type-only fixture annotations), and `ty` (`all = "error"`). Compare Python
    `Enum`/`Flag` members by identity (`assert status is RaceStatus.READY`),
    except `IntEnum` which supports integer equality.

## Guardrails & Verification

-   Avoid implementation-mirroring assertions, coverage-only monolithic tests,
    over-mocked internals, `asyncio.sleep` waits, and bare truthiness checks
    (`assert result` instead of `assert result == expected`).
-   Verify `uv run ruff format --check --diff`, `uv run ruff check`,
    `uv run ty check`, and `uv run pytest` (plus `--cov` on pure modules).
