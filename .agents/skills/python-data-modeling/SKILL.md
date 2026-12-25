---
name: python-data-modeling
description: >-
  Model Python data structures and stateless transformations using standard
  library primitives (dataclass, NamedTuple, TypedDict, Enum/Flag), lookup
  tables, and pure calculation functions instead of third-party validation
  libraries or ad-hoc dicts. Use when designing, refactoring, testing, or
  reviewing Python data models, configuration schemas, state enums, or
  stateless computation helpers.
---

# Python Data Modeling

Model Python domain records with **explicit, immutable standard library data
structures**, keep stateless calculations in **pure functions**, and use
**declarative tables** for dispatch and transitions. Prefer standard library
primitives (`dataclass`, `NamedTuple`, `TypedDict`, `Enum`, `Flag`, `dict`,
`tuple`) over third-party validation libraries (such as Pydantic) or ad-hoc
untyped dictionaries.

> [!NOTE]
> Use `ABC`s, Strategy, or Template Method patterns when designing extensible
> plugin or API boundaries (such as rulesets or command/event interfaces). Apply
> the guidelines below to the data structures, state representations, and
> stateless helpers within and around those boundaries.

## Core Principles

### 1. Choose the Right Stdlib Data Structure

Pick the simplest standard library container that expresses the shape and
constraints of your data:

| Structure | Use When | Key Defaults / Idioms |
| :--- | :--- | :--- |
| `@dataclass(frozen=True, slots=True)` | Primary domain records, events, configs | `frozen=True`, `slots=True`, `kw_only=True` for >3 fields |
| `NamedTuple` | Lightweight fixed-shape tuples, multi-value returns, log entries | Unpackable, hashable, minimal memory overhead |
| `TypedDict` | Unparsed JSON/dict boundaries, external payloads | Validate/convert at the boundary into `dataclass` |
| `@unique class ...(Enum)` / `Flag` | Finite states, modes, composite bitmask states | Composite aliases on `Flag` (e.g., `ACTIVE = RUNNING \| GRACE`); compare by identity (`is` / `is not`), except `IntEnum` which supports integer equality (`==` / `!=`) |
| `dict` / `set` / `tuple` | Lookups, registries, deduplication, immutable sequences | Prefer `Sequence[T]` / `Mapping[K, V]` in function signatures |
| Generators (`Iterator[T]` / `Iterable[T]`) | Single-pass streams, lazy filtering/mapping, read-only views | Use `yield` / `yield from` / generator expressions to conserve memory |

For detailed examples, see
[Data Modeling Patterns](./references/data-modeling.md).

### 2. Keep Stateless Logic Pure and Stateful Classes Slotted

-   **Extract pure calculations:** Write stateless domain calculations and
    transformations (metrics, scoring helpers, parsers, filters) as **pure
    functions** over `Sequence`/`Iterable`/`Mapping` inputs that return new
    values or `NamedTuple`/`dataclass` records without mutating caller inputs or
    performing I/O.
-   **Design for effortless testing:** Pure functions require no mocks or
    monkeypatching, run instantaneously, and support clean
    `pytest.mark.parametrize` cases and order-independent execution.
-   **Keep stateful classes lean:** When a component genuinely owns mutable
    state (e.g., a cache, connection tracker, or state machine), declare
    `__slots__`, keep the mutable surface small, and store history or entries
    using immutable records.
-   **Stream with generators to conserve memory:** Use `yield`, `yield from`,
    and generator expressions for single-pass pipelines and read-only collection
    views instead of allocating intermediate `list`s or `tuple`s. Accept
    `Iterable[T]` when a function only needs one forward pass, `Sequence[T]` when
    it needs `len()`, indexing, or multiple passes, and return `tuple[T, ...]`
    when callers must reuse, index, or cache the result.

For detailed examples and testing patterns, see
[Pure vs. Impure Function Design](./references/pure-vs-impure.md).

### 3. Prefer Tables for Dispatch and Transitions

-   **Dispatch tables:** Map keys (`Enum`, `str`, `type`) to callables or
    handler configs in a `dict` instead of long `if/elif` chains.
-   **Rule & transition tables:** Express state transitions, tier rules, or
    validation mappings as data (dicts or tuples) so new cases require adding
    data rather than control-flow branches.
-   **Decorator registries:** Use `@dataclass_transform(frozen_default=True)`
    with a registry `dict` when modules or plugins declare typed message,
    event, or command variants.

For detailed examples, see
[Table-Driven Logic & Pure Pipelines](./references/table-driven-and-pipelines.md).

### 4. Modern Python 3.12+ Type Hygiene

-   Use PEP 695 type parameter syntax (`class Result[T]:`,
    `def index_by[K, V](...)`) and `type` statements
    (`type Handler = Callable[[Request], Response]`).
-   Use `Self` for comparison/factory methods and `@override` on overridden
    methods.
-   Compare Python `Enum` and `Flag` members by identity (`is` / `is not`)
    instead of equality (`==` / `!=`), except for `IntEnum` (which supports
    integer equality).
-   Guard type-only imports (`collections.abc`, `typing` protocols) under
    `if TYPE_CHECKING:` to keep runtime imports minimal.

## Anti-Patterns to Avoid

-   **Third-party schema bloat:** Do not add Pydantic, `attrs`, or custom
    validation frameworks when stdlib `dataclass` + explicit boundary parsing
    suffice.
-   **Parallel boolean flags:** Replace
    `is_running: bool, is_paused: bool, is_overtime: bool` with a single `Enum`
    or `Flag`.
-   **Anemic OOP wrappers:** Avoid classes that only wrap a `dict` with trivial
    getters/setters when a `dataclass`, `NamedTuple`, or `TypedDict` works.
-   **Hidden mutation:** Avoid mutating caller-owned lists/dicts inside helper
    functions; return new tuples/lists or explicit result records.

## Design Checklist

Before finalizing Python code, verify:

1.  Are domain records modeled with `dataclass(frozen=True, slots=True)`,
    `NamedTuple`, `TypedDict`, or `Enum`/`Flag`?
2.  Are stateless calculations written as pure functions over
    `Sequence`/`Iterable`/`Mapping` without hidden mutation or I/O, using
    generators for single-pass streams where memory conservation matters?
3.  Are multi-branch `if/elif` blocks replaced by lookup/dispatch tables or
    registries where appropriate?
4.  Do stateful classes define `__slots__` and keep their mutable surface
    minimal?
