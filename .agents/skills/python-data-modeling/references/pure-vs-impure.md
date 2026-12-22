# Pure vs. Impure Function Design (Modern Python 3.12+)

Pair immutable data structures with **Functional Core, Imperative Shell**: keep
domain logic in pure functions and isolate I/O, state mutation, and
non-determinism at the application boundary.

## 1. Pure vs. Impure at a Glance

| Property | Pure Function | Impure Shell |
| :--- | :--- | :--- |
| **Inputs** | Explicit arguments only (no `os.getenv`, `datetime.now`, globals) | Reads config, environment, clocks, files, network, DB |
| **Outputs** | Return value only (new records/values) | Writes to DB/files, sends messages, logs, mutates state |
| **Determinism** | Same inputs always produce identical output | Depends on external state or timing |
| **Testing** | Direct assertions + `parametrize`; zero mocks | Thin integration tests or boundary fakes |

## 2. Extracting a Pure Core from an Impure Shell

Pass non-deterministic values (like timestamps or loaded config) **into** pure
functions as plain data rather than reading them inside domain logic.

```python
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True, slots=True, kw_only=True)
class Subscription:
    account_id: str
    expires_at: datetime
    grace_days: int = 3


@dataclass(frozen=True, slots=True)
class RenewalNotice:
    account_id: str
    days_remaining: int


# Pure core: deterministic, no I/O, no clock reads, no mutation
def find_expiring_notices(
    subscriptions: Sequence[Subscription],
    *,
    now: datetime,
    horizon_days: int = 7,
) -> tuple[RenewalNotice, ...]:
    """Return notices for subscriptions expiring within `horizon_days`."""
    cutoff = now + timedelta(days=horizon_days)
    notices: list[RenewalNotice] = []
    for sub in subscriptions:
        if now <= sub.expires_at <= cutoff:
            days_left = (sub.expires_at - now).days
            notices.append(RenewalNotice(sub.account_id, days_left))
    return tuple(notices)


# Impure shell: fetches data, reads clock, performs side effects
def send_daily_renewal_notices(repo: object, mailer: object) -> int:
    """Load active subscriptions, compute notices, and dispatch emails."""
    now = datetime.now(tz=UTC)
    subscriptions = repo.fetch_active_subscriptions()  # type: ignore[attr-defined]
    notices = find_expiring_notices(subscriptions, now=now)
    for notice in notices:
        mailer.send_renewal(notice)  # type: ignore[attr-defined]
    return len(notices)
```

## 3. Why Pure Functions Transform Testing

Because `find_expiring_notices` depends only on its arguments and returns
immutable data:

1.  **No mocking or time-freezing:** Pass
    `now=datetime(2026, 1, 10, tzinfo=UTC)` directly—no `unittest.mock.patch` or
    `freezegun` needed.
2.  **Trivial parameterization:** Edge cases (boundary timestamps, empty inputs,
    zero-day horizon) are plain data tuples in `@pytest.mark.parametrize`.
3.  **Order-independent & parallel-safe:** No shared mutable fixtures or global
    state, so randomized test order (`pytest-randomly`) and concurrent
    execution never flake.
4.  **Refactors don't break test doubles:** Tests assert on domain data
    (`RenewalNotice`), not on how internal helpers or mocks were called.

```python
from datetime import UTC, datetime

import pytest


@pytest.mark.parametrize(
    ("expires_at", "horizon_days", "expected_ids"),
    [
        (datetime(2026, 1, 10, tzinfo=UTC), 7, ("acct-1",)),  # expires today
        (datetime(2026, 1, 17, tzinfo=UTC), 7, ("acct-1",)),  # exact horizon
        (datetime(2026, 1, 18, tzinfo=UTC), 7, ()),  # beyond horizon
        (datetime(2026, 1, 9, tzinfo=UTC), 7, ()),  # already expired
    ],
)
def test_find_expiring_notices(
    expires_at: datetime,
    horizon_days: int,
    expected_ids: tuple[str, ...],
) -> None:
    now = datetime(2026, 1, 10, tzinfo=UTC)
    subs = (Subscription(account_id="acct-1", expires_at=expires_at),)

    result = find_expiring_notices(subs, now=now, horizon_days=horizon_days)

    assert tuple(n.account_id for n in result) == expected_ids
```

## 4. Practical Guidelines for Keeping Functions Pure

-   **Return new values instead of mutating arguments:** Accept `Sequence[T]` or
    `Mapping[K, V]` rather than `list[T]` or `dict[K, V]` when the function
    shouldn't mutate inputs.
-   **Keep I/O out of loops over domain logic:** Batch-read inputs in the impure
    shell, transform them in a pure pipeline, then batch-write or emit side
    effects in the shell.
-   **Inject randomness and IDs:** Pass `rng: random.Random` or pre-generated
    IDs/UUIDs as parameters when deterministic testing matters.
-   **Separate validation from persistence:** Parse raw payloads into frozen
    dataclasses first; only persist after pure validation succeeds.
