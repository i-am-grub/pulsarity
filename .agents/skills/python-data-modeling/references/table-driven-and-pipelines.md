# Table-Driven Logic & Pure Pipelines (Modern Python 3.12+)

Generic patterns for replacing branching and inheritance with declarative tables
and pure functions.

## 1. Dispatch Tables Instead of `if/elif` Chains

Map keys (`Enum`, `str`, or types) to pure functions or configuration tuples:

```python
from collections.abc import Callable
from enum import Enum, auto, unique


@unique
class ExportFormat(Enum):
    CSV = auto()
    JSON = auto()
    NDJSON = auto()


type Row = dict[str, object]
type Serializer = Callable[[list[Row]], str]


def _to_csv(rows: list[Row]) -> str:
    if not rows:
        return ""
    headers = ",".join(rows[0].keys())
    body = "\n".join(",".join(str(v) for v in row.values()) for row in rows)
    return f"{headers}\n{body}"


def _to_json(rows: list[Row]) -> str:
    import json

    return json.dumps(rows)


def _to_ndjson(rows: list[Row]) -> str:
    import json

    return "\n".join(json.dumps(row) for row in rows)


SERIALIZERS: dict[ExportFormat, Serializer] = {
    ExportFormat.CSV: _to_csv,
    ExportFormat.JSON: _to_json,
    ExportFormat.NDJSON: _to_ndjson,
}


def export_rows(rows: list[Row], fmt: ExportFormat) -> str:
    """Serialize rows using the table-registered formatter."""
    return SERIALIZERS[fmt](rows)
```

## 2. Declarative State-Transition Tables

Model finite state machines as transition tables
`(current_state, event) -> next_state` rather than nested `if/elif` blocks:

```python
from enum import Enum, auto, unique


@unique
class State(Enum):
    IDLE = auto()
    RUNNING = auto()
    PAUSED = auto()
    STOPPED = auto()


@unique
class Trigger(Enum):
    START = auto()
    PAUSE = auto()
    RESUME = auto()
    STOP = auto()


TRANSITIONS: dict[tuple[State, Trigger], State] = {
    (State.IDLE, Trigger.START): State.RUNNING,
    (State.RUNNING, Trigger.PAUSE): State.PAUSED,
    (State.RUNNING, Trigger.STOP): State.STOPPED,
    (State.PAUSED, Trigger.RESUME): State.RUNNING,
    (State.PAUSED, Trigger.STOP): State.STOPPED,
}


def next_state(current: State, trigger: Trigger) -> State:
    """Return the next state or raise ValueError for invalid transitions."""
    target = TRANSITIONS.get((current, trigger))
    if target is None:
        msg = f"Invalid transition: {current.name} + {trigger.name}"
        raise ValueError(msg)
    return target
```

## 3. Decorator Registries with `@dataclass_transform`

When modules define typed message or command variants, use
`@dataclass_transform(frozen_default=True)` to automatically turn each variant
into a frozen slotted dataclass and register it in a central lookup table:

```python
from dataclasses import dataclass
from typing import ClassVar, dataclass_transform

COMMAND_REGISTRY: dict[str, type[BaseCommand]] = {}


@dataclass(frozen=True, slots=True, kw_only=True)
class BaseCommand:
    """Base data structure for registered commands."""

    command_name: ClassVar[str]


@dataclass_transform(frozen_default=True)
def register_command[T: BaseCommand](cls: type[T]) -> type[T]:
    """Convert a command class to a frozen slotted dataclass and register it."""
    if cls.command_name in COMMAND_REGISTRY:
        msg = f"Duplicate command_name: {cls.command_name}"
        raise ValueError(msg)
    wrapped = dataclass(cls, frozen=True, slots=True)
    COMMAND_REGISTRY[cls.command_name] = wrapped
    return wrapped


@register_command
class ResizeImage(BaseCommand):
    command_name: ClassVar[str] = "resize_image"
    width: int
    height: int
```

## 4. Pure Transformation Functions & Lazy Generator Pipelines

Keep calculations independent of classes and mutable state by accepting
`Sequence[T]` or `Iterable[T]` and returning plain values, `NamedTuple`s, or
lazy generators:

-   **Accept `Iterable[T]`** when a function only needs a single forward pass
    (`for` loop, `sum`, `min`, `max`, `any`, `all`).
-   **Accept `Sequence[T]`** when a function needs `len()`, indexing, slicing,
    or multiple passes.
-   **Return a generator (`Iterator[T]` / `Iterable[T]`)** with `yield` or
    `yield from` for single-pass filtering, chaining, or read-only views to
    avoid allocating intermediate `list`s or `tuple`s.
-   **Return `tuple[T, ...]`** instead of a generator when callers need to
    iterate multiple times, index into results, check `len()`, or cache the
    output.

```python
from collections import deque
from collections.abc import Iterable, Sequence
from typing import NamedTuple


class Sample(NamedTuple):
    timestamp_ms: int
    value: float


class WindowAverage(NamedTuple):
    window_size: int
    best_avg: float


def best_consecutive_average(
    samples: Sequence[Sample], window_size: int
) -> WindowAverage | None:
    """Compute the highest moving average over `window_size` consecutive samples."""
    if window_size <= 0 or len(samples) < window_size:
        return None

    window: deque[float] = deque(maxlen=window_size)
    running_sum = 0.0
    best: float | None = None

    for sample in samples:
        if len(window) == window_size:
            running_sum -= window[0]
        window.append(sample.value)
        running_sum += sample.value
        if len(window) == window_size:
            avg = running_sum / window_size
            best = avg if best is None else max(best, avg)

    return None if best is None else WindowAverage(window_size, best)


def total_positive(values: Iterable[float]) -> float:
    """Sum positive values from any iterable without mutating inputs."""
    return sum(v for v in values if v > 0.0)


def iter_valid_samples(
    primary: Iterable[Sample],
    secondary: Iterable[Sample],
    *,
    min_value: float = 0.0,
) -> Iterable[Sample]:
    """Lazily yield valid samples across sources without intermediate copies."""
    yield from (s for s in primary if s.value >= min_value)
    yield from (s for s in secondary if s.value >= min_value)
```
