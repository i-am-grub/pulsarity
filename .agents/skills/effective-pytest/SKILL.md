---
name: effective-pytest
description: >-
  Write isolated, maintainable, high-signal Python tests with pytest. Covers
  requirement-driven verification, behavior-driven assertions, vertical-slice
  integration, parameterization, fixture design, async tests, test doubles,
  and debugging order-dependent failures. Use when writing, refactoring, or
  debugging tests in `tests/`.
---

# Effective Pytest Design

Write tests that prove **desired system behavior** is present and correct, run
**in any order**, and fail with **clear diagnostics**. Derive expectations from
requirements and contracts rather than existing code, and prefer real
lightweight boundaries and explicit data over brittle mocks or duplicated test
boilerplate.

## Core Principles

### 1. Derive Tests From Requirements, Not Existing Code

-   **Anchor expectations to the spec:** Define test cases from the developer's
    requirements, docs, protobuf schemas, and domain invariants—not by reading
    an existing function and encoding whatever it currently does as `expected`.
    When the implementation disagrees with the requirement, treat it as a
    product bug to fix or report rather than a test to weaken.
-   **Ask when requirements are ambiguous:** If the intended behavior or
    edge-case contract cannot be confidently determined from the prompt, docs,
    schemas, or domain invariants, ask the user what the intended design is
    instead of guessing or encoding the current implementation's behavior.
-   **Prove tests can fail (red-to-green):** For bugfixes, write a failing test
    that reproduces the defect before applying the fix. For new features,
    verify that the assertions fail when the requested capability is absent or
    broken.
-   **Cover every acceptance criterion, positive and negative:** Explicitly
    verify what the system must allow, reject, persist, and broadcast—not just
    the branches that happen to exist in the current implementation.

### 2. Test Observable Behavior and Vertical Slices

-   **Assert observable outcomes:** Verify return values, state transitions,
    persisted records, emitted events, or HTTP/WebSocket responses rather than
    private helper calls or internal attributes.
-   **Pair unit tests with vertical-slice integration tests:** Keep
    combinatorial edge cases in fast unit tests, but verify each user-facing
    backend capability with at least one end-to-end backend test (for example,
    HTTP/WebSocket request → domain logic → SQLite persistence and emitted
    events) so unwired code or boundary mismatches cannot slip through.
-   **Structure with Arrange-Act-Assert:** Keep setup, action, and assertions
    visually distinct and test one logical scenario per function.
-   **Name tests for the contract:** Use descriptive names such as
    `test_race_start_rejects_empty_heat` instead of `test_start_2`.

### 3. Test Pure Functions Thoroughly, Beyond 100% Coverage

Pure functions, deterministic data structures, and in-memory scoring/state
logic must maintain **100% statement and branch coverage** (`uv run pytest --cov`),
but coverage is a floor—not the finish line. A single happy-path test can hit
every line while missing real contract bugs. Systematically cover:

-   **Boundaries & degenerate inputs:** Empty collections, single-element
    inputs, zero/negative values, exact threshold boundaries (`<`, `==`, `>`),
    and out-of-range slices or indices.
-   **Ties, duplicates, and ordering:** Equal scores or duplicate values
    (insertion-order stability, shared ranks), tiebreaker precedence, and
    out-of-order inputs.
-   **Feature interactions:** Combinations of configuration flags or modes
    (e.g., holeshot on/off × main time vs. overtime × split vs. primary timers).
-   **Mutation, removal, and cache invalidation:** Updating existing keys,
    removing elements (including the only or winning element), and confirming
    cached values or completion flags recompute cleanly.
-   **Invalid inputs & error contracts:** Out-of-domain types or values that
    should raise specific exceptions or return sentinel/fallback results.

### 4. Parameterize Edge Cases

Use `@pytest.mark.parametrize` with explicit `pytest.param(..., id=...)` labels
to cover boundary conditions, invalid inputs, and state-machine transitions
without copy-pasting test functions:

```python
@pytest.mark.parametrize(
    ("laps", "expected"),
    [
        pytest.param([], None, id="no-laps"),
        pytest.param([12.5, 11.8, 12.1], 11.8, id="fastest-of-three"),
    ],
)
def test_best_lap(laps: list[float], expected: float | None) -> None:
    assert best_lap(laps) == expected
```

### 5. Isolate State and Reuse Fixtures

-   **Expect random execution order:** `pytest-randomly` shuffles test order on
    every run. Never rely on side effects, module globals, or database rows
    left behind by an earlier test.
-   **Keep fixtures narrow:** Prefer local setup or small, composable fixtures
    over `autouse` fixtures unless cleanup is truly global.
-   **Reuse repository fixtures:** Check `tests/conftest.py` before building
    app or database state. The suite provides `autouse` context/database setup
    (`context_and_cleanup`, `database_init`), HTTP clients (`client`,
    `authed_client`), and domain fixtures (`basic_event`, `basic_heat`, etc.).

### 6. Prefer Fakes Over Heavy Mocking

-   **Use real lightweight boundaries:** Prefer in-memory SQLite (already wired
    by `database_init`) or small fake implementations over deep
    `unittest.mock.patch` chains that mirror internal wiring.
-   **Mock only at external edges:** Restrict `monkeypatch` or mocks to true
    external boundaries (hardware/serial I/O, network calls, system clocks, or
    OS environment variables).
-   **Avoid asserting mock call internals** unless the external call itself is
    the contract under test.

### 7. Async and Resource Hygiene

-   **Use `asyncio_mode = "auto"`:** Write plain `async def test_*` functions
    without `@pytest.mark.asyncio` or manual event-loop setup.
-   **Clean up background work:** Await or cancel spawned `asyncio.Task`s and
    close resources before returning so teardown does not hang or leak across
    tests.

### 8. Clear Failure Signals and Debugging

-   **Assert expected errors precisely:** Use
    `with pytest.raises(ValueError, match="..."):` rather than bare
    `pytest.raises(Exception)`.
-   **Use built-in diagnostics:** `pyproject.toml` enables `--showlocals` and
    `--strict-markers`. To reproduce an order-dependent failure, rerun with the
    failing seed:

    ```bash
    uv run pytest --randomly-seed=<seed> tests/path/to_test.py -k test_name
    ```

## Anti-Patterns to Avoid

-   **Implementation-mirroring ("rubber-stamp") tests:** Reading existing code
    and copying its current behavior or formula into `expected` without
    checking requirements, or testing only isolated helpers without proving
    the feature is wired end-to-end.
-   **Coverage-only tests for pure logic:** Writing one monolithic test per
    function just to reach 100% line/branch coverage while skipping ties,
    duplicates, flag interactions, or removal/out-of-order cases.
-   **Over-mocking internals:** Patching three internal functions to test a
    fourth makes tests brittle during refactors and hides integration bugs.
-   **Sleep-based synchronization:** Avoid `asyncio.sleep(...)` to wait for
    background work; await an explicit `asyncio.Event`, queue, or task handle.
-   **Broad exception or truthiness checks:** Prefer `assert result == expected`
    over `assert result` so failure diffs show exact mismatches. For Python
    `Enum` / `Flag` members, compare by identity (`assert status is RaceStatus.READY`)
    rather than `==`, except for `IntEnum` (which supports integer equality).

## Test Checklist

Before finalizing new or updated tests, verify:

1.  Every requested requirement and acceptance criterion (both allowed and
    rejected paths) maps to an explicit test derived from the spec—not copied
    from existing code—and any ambiguous requirements were clarified with the
    user.
2.  Bugfix and new-feature tests were verified to fail when the desired
    behavior is missing or broken.
3.  Each test verifies observable behavior, and user-facing capabilities have
    at least one vertical-slice integration test alongside focused unit tests.
4.  Pure functions and deterministic logic have 100% statement and branch
    coverage (`uv run pytest --cov`) **and** cover boundaries, ties/duplicates,
    flag interactions, and removal/invalidation edge cases.
5.  Repeated input/output cases are collapsed into `@pytest.mark.parametrize`.
6.  Tests pass under `uv run pytest` with randomized execution order and clean
    up any background tasks or mutated state.
7.  Existing fixtures in `tests/conftest.py` are reused instead of duplicated.
