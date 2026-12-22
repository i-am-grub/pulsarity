---
name: effective-pytest
description: >-
  Write isolated, maintainable, high-signal Python tests with pytest. Covers
  behavior-driven assertions, parameterization, fixture design, async tests,
  test doubles, and debugging order-dependent failures. Use when writing,
  refactoring, or debugging tests in `tests/`.
---

# Effective Pytest Design

Write tests that verify **observable behavior**, run **in any order**, and fail
with **clear diagnostics**. Prefer real lightweight boundaries and explicit
data over brittle mocks or duplicated test boilerplate.

## Core Principles

### 1. Test Behavior, Not Implementation

-   **Assert observable outcomes:** Verify return values, state transitions,
    persisted records, emitted events, or HTTP/WebSocket responses rather than
    private helper calls or internal attributes.
-   **Structure with Arrange-Act-Assert:** Keep setup, action, and assertions
    visually distinct and test one logical scenario per function.
-   **Name tests for the contract:** Use descriptive names such as
    `test_race_start_rejects_empty_heat` instead of `test_start_2`.

### 2. Parameterize Edge Cases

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

### 3. Isolate State and Reuse Fixtures

-   **Expect random execution order:** `pytest-randomly` shuffles test order on
    every run. Never rely on side effects, module globals, or database rows
    left behind by an earlier test.
-   **Keep fixtures narrow:** Prefer local setup or small, composable fixtures
    over `autouse` fixtures unless cleanup is truly global.
-   **Reuse repository fixtures:** Check `tests/conftest.py` before building
    app or database state. The suite provides `autouse` context/database setup
    (`context_and_cleanup`, `database_init`), HTTP clients (`client`,
    `authed_client`), and domain fixtures (`basic_event`, `basic_heat`, etc.).

### 4. Prefer Fakes Over Heavy Mocking

-   **Use real lightweight boundaries:** Prefer in-memory SQLite (already wired
    by `database_init`) or small fake implementations over deep
    `unittest.mock.patch` chains that mirror internal wiring.
-   **Mock only at external edges:** Restrict `monkeypatch` or mocks to true
    external boundaries (hardware/serial I/O, network calls, system clocks, or
    OS environment variables).
-   **Avoid asserting mock call internals** unless the external call itself is
    the contract under test.

### 5. Async and Resource Hygiene

-   **Use `asyncio_mode = "auto"`:** Write plain `async def test_*` functions
    without `@pytest.mark.asyncio` or manual event-loop setup.
-   **Clean up background work:** Await or cancel spawned `asyncio.Task`s and
    close resources before returning so teardown does not hang or leak across
    tests.

### 6. Clear Failure Signals and Debugging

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

-   **Over-mocking internals:** Patching three internal functions to test a
    fourth makes tests brittle during refactors and hides integration bugs.
-   **Sleep-based synchronization:** Avoid `asyncio.sleep(...)` to wait for
    background work; await an explicit `asyncio.Event`, queue, or task handle.
-   **Broad exception or truthiness checks:** Prefer `assert result == expected`
    over `assert result` so failure diffs show exact mismatches.

## Test Checklist

Before finalizing new or updated tests, verify:

1.  Each test verifies observable behavior, not private implementation details.
2.  Repeated input/output cases are collapsed into `@pytest.mark.parametrize`.
3.  Tests pass under `uv run pytest` with randomized execution order and clean
    up any background tasks or mutated state.
4.  Existing fixtures in `tests/conftest.py` are reused instead of duplicated.
