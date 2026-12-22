# Data Modeling Patterns (Modern Python 3.12+)

Generic patterns for modeling domain data with Python standard library
primitives.

## 1. Frozen Slotted Dataclasses with PEP 695 Generics

Use `@dataclass(frozen=True, slots=True)` as the default for domain records.
Use `kw_only=True` when a record has several fields or optional defaults, and
PEP 695 syntax for generic containers:

```python
from dataclasses import dataclass, field
from typing import Self, override


@dataclass(frozen=True, slots=True)
class RankedEntry[T]:
    """Generic ranked item ordered by its numeric rank."""

    rank: int
    item_ids: tuple[str, ...]
    payload: T | None = None

    @override
    def __eq__(self, other: object) -> bool:
        if isinstance(other, RankedEntry):
            return self.rank == other.rank
        return NotImplemented

    def __lt__(self, other: Self) -> bool:
        return self.rank < other.rank
```

## 2. `NamedTuple` for Lightweight Fixed Records

Use `NamedTuple` for compact, unpackable records such as time-series samples,
metric summaries, or event log entries:

```python
from typing import NamedTuple


class WindowMetric(NamedTuple):
    """Aggregated count and total duration over a sliding window."""

    sample_count: int
    total_ms: int


class StateRecord(NamedTuple):
    """Immutable audit entry for a state transition."""

    state: str
    timestamp: float
```

## 3. `Flag` and `Enum` for States and Composite Categories

Replace combinations of boolean flags with `@unique` `Enum` or `Flag` types.
`Flag` lets you define named composite masks so callers write
`status in TaskStatus.ACTIVE` instead of compound `or` checks:

```python
from enum import Flag, auto, unique


@unique
class TaskStatus(Flag):
    """Lifecycle states of a background job."""

    PENDING = auto()
    QUEUED = auto()
    RUNNING = auto()
    GRACE_PERIOD = auto()
    PAUSED = auto()
    COMPLETED = auto()
    FAILED = auto()

    # Composite masks
    ACTIVE = RUNNING | GRACE_PERIOD
    TERMINAL = COMPLETED | FAILED
    NOT_RUNNING = PENDING | QUEUED | PAUSED | COMPLETED | FAILED
```

## 4. `TypedDict` at Unparsed Dict Boundaries

Use `TypedDict` to type raw JSON or external dictionary payloads at the system
boundary, then convert them into frozen dataclasses for internal use:

```python
from dataclasses import dataclass
from typing import NotRequired, TypedDict


class RawWebhookPayload(TypedDict):
    """Shape of incoming JSON webhook data."""

    event_id: str
    attempt: int
    source: NotRequired[str]


@dataclass(frozen=True, slots=True, kw_only=True)
class WebhookEvent:
    """Validated internal representation of a webhook."""

    event_id: str
    attempt: int
    source: str = "unknown"


def parse_webhook(raw: RawWebhookPayload) -> WebhookEvent:
    """Convert raw boundary dictionary into a frozen domain record."""
    if raw["attempt"] < 1:
        msg = f"Invalid attempt count: {raw['attempt']}"
        raise ValueError(msg)
    return WebhookEvent(
        event_id=raw["event_id"],
        attempt=raw["attempt"],
        source=raw.get("source", "unknown"),
    )
```

## 5. Thin Stateful Managers with `__slots__`

When a class must hold mutable state (e.g., caches, handles, or transition
history), declare `__slots__` and derive values from immutable records:

```python
from typing import final


@final
class SessionTracker:
    """Tracks active session duration from immutable state records."""

    __slots__ = ("_elapsed_cache", "_records", "_status")

    def __init__(self) -> None:
        self._elapsed_cache: float = 0.0
        self._records: list[StateRecord] = []
        self._status: TaskStatus = TaskStatus.PENDING
```
