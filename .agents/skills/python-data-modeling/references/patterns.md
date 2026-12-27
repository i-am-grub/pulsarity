# Python Data Modeling & Pipeline Patterns (Python 3.14–3.15)

Concise, `ruff`- and `ty`-clean reference idioms matching Pulsarity's strict
backend lint and type-checking rules.

## 1. Frozen Slotted Dataclass, `NamedTuple`, and `Flag`

```python
from dataclasses import dataclass
from enum import Flag, auto, unique
from typing import NamedTuple, Self, final, override


@dataclass(frozen=True, slots=True)
class RankedEntry[T]:
    """Generic ranked item ordered by its numeric rank."""

    rank: int
    item_ids: tuple[str, ...]
    payload: T | None = None

    @override
    def __eq__(self, other: object) -> bool:
        """Compare ranked entries by rank."""
        if isinstance(other, RankedEntry):
            return self.rank == other.rank
        return NotImplemented

    @override
    def __hash__(self) -> int:
        """Hash ranked entries consistently with rank equality."""
        return hash(self.rank)

    def __lt__(self, other: Self) -> bool:
        """Order ranked entries by ascending rank."""
        return self.rank < other.rank


class StateRecord(NamedTuple):
    """Immutable audit entry for a state transition."""

    state: str
    timestamp: float


@unique
class TaskStatus(Flag):
    """Lifecycle states with named composite masks."""

    PENDING = auto()
    RUNNING = auto()
    GRACE_PERIOD = auto()
    COMPLETED = auto()
    FAILED = auto()

    ACTIVE = RUNNING | GRACE_PERIOD
    TERMINAL = COMPLETED | FAILED


@final
class SessionTracker:
    """Slotted stateful manager storing immutable transition records."""

    __slots__ = ("_records", "_status")

    def __init__(self) -> None:
        """Initialize an empty pending tracker."""
        self._records: list[StateRecord] = []
        self._status: TaskStatus = TaskStatus.PENDING
```

## 2. `TypedDict` Boundary Parsing and Pure Core / Protocol Shell

```python
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, NotRequired, Protocol, TypedDict

if TYPE_CHECKING:
    from collections.abc import Sequence


class RawSubscription(TypedDict):
    """Unparsed boundary payload."""

    account_id: str
    expires_at: datetime
    grace_days: NotRequired[int]


@dataclass(frozen=True, slots=True, kw_only=True)
class Subscription:
    """Validated internal domain record."""

    account_id: str
    expires_at: datetime
    grace_days: int = 3


def parse_subscription(raw: RawSubscription) -> Subscription:
    """Validate and convert a raw dictionary into a frozen record."""
    grace_days = raw.get("grace_days", 3)
    if grace_days < 0:
        msg = f"grace_days must be non-negative: {grace_days}"
        raise ValueError(msg)
    return Subscription(
        account_id=raw["account_id"],
        expires_at=raw["expires_at"],
        grace_days=grace_days,
    )


def find_expiring_ids(
    subscriptions: Sequence[Subscription],
    *,
    now: datetime,
    horizon_days: int = 7,
) -> tuple[str, ...]:
    """Pure calculation: deterministic, no I/O, no ambient clock reads."""
    cutoff = now + timedelta(days=horizon_days)
    return tuple(
        sub.account_id
        for sub in subscriptions
        if now <= sub.expires_at <= cutoff
    )


class SubscriptionRepo(Protocol):
    """Boundary protocol for fetching persisted subscriptions."""

    def fetch_active(self) -> Sequence[Subscription]:
        """Return active subscriptions."""
        ...


def collect_daily_expiring(repo: SubscriptionRepo) -> tuple[str, ...]:
    """Impure shell: reads the clock and repository, delegates to pure core."""
    now = datetime.now(tz=UTC)
    return find_expiring_ids(repo.fetch_active(), now=now)
```

## 3. Dispatch Tables, Transition Tables, and Lazy Pipelines

```python
import json
from dataclasses import dataclass
from enum import Enum, auto, unique
from typing import TYPE_CHECKING, ClassVar, dataclass_transform

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence


@unique
class ExportFormat(Enum):
    """Supported serialization formats."""

    CSV = auto()
    JSON = auto()


type Row = Mapping[str, object]
type Serializer = Callable[[Sequence[Row]], str]


def _to_csv(rows: Sequence[Row]) -> str:
    if not rows:
        return ""
    headers = ",".join(rows[0].keys())
    body = "\n".join(",".join(str(v) for v in row.values()) for row in rows)
    return f"{headers}\n{body}"


def _to_json(rows: Sequence[Row]) -> str:
    return json.dumps([dict(row) for row in rows])


SERIALIZERS: dict[ExportFormat, Serializer] = {
    ExportFormat.CSV: _to_csv,
    ExportFormat.JSON: _to_json,
}


def iter_above_threshold(
    primary: Iterable[float],
    secondary: Iterable[float],
    *,
    minimum: float = 0.0,
) -> Iterator[float]:
    """Lazily yield qualifying values without intermediate copies."""
    yield from (v for v in primary if v >= minimum)
    yield from (v for v in secondary if v >= minimum)


@dataclass(frozen=True, slots=True, kw_only=True)
class BaseCommand:
    """Base record for registry-managed commands."""

    command_name: ClassVar[str]


COMMAND_REGISTRY: dict[str, type[BaseCommand]] = {}


@dataclass_transform(frozen_default=True)
def register_command[T: BaseCommand](cls: type[T]) -> type[T]:
    """Convert a command subclass into a frozen slotted dataclass and register."""
    if cls.command_name in COMMAND_REGISTRY:
        msg = f"Duplicate command_name: {cls.command_name}"
        raise ValueError(msg)
    wrapped = dataclass(cls, frozen=True, slots=True)
    COMMAND_REGISTRY[cls.command_name] = wrapped
    return wrapped  # ty: ignore[unsound-return]
```
