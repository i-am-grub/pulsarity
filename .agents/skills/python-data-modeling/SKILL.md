---
name: python-data-modeling
description: >-
  Model Python 3.14+ data structures and stateless transformations using
  standard library primitives (dataclass, NamedTuple, TypedDict, Enum/Flag,
  Protocol), lookup tables, and pure functions instead of third-party
  validation libraries or ad-hoc dicts. Use when designing, refactoring, or
  reviewing Python data models, configs, state enums, interfaces, or stateless
  computation helpers.
---

# Python Data Modeling (Python 3.14–3.15)

Model domain records with **explicit, immutable standard library data
structures**, keep stateless calculations in **pure functions**, and prefer
**declarative tables** over sprawling branch chains. Never add Pydantic,
`attrs`, or third-party validation libraries.

> [!NOTE]
> Use `ABC` for nominal, extensible plugin boundaries that share base behavior
> or enforce `issubclass` registration (such as `pulsarity.api.ruleset`). Use
> `typing.Protocol` for structural typing across decoupled internal seams,
> duck-typed collaborators, or lightweight test fakes without inheritance
> coupling.

## Core Principles

### 1. Choose the Simplest Stdlib Primitive

| Structure | Use When | Defaults / Idioms |
| :--- | :--- | :--- |
| `@dataclass(frozen=True, slots=True)` | Primary domain records, events, configs | `frozen=True`, `slots=True`, `kw_only=True` for >3 fields |
| `NamedTuple` | Compact fixed records, multi-value returns | Unpackable, hashable, minimal memory overhead |
| `TypedDict` | Unparsed JSON/dict boundaries | Parse into a frozen `dataclass` at the edge |
| `@unique class ...(Enum)` / `Flag` | Finite states or composite bitmask sets | Always use `auto()` for values; use `IntEnum` or `StrEnum` explicitly when `int` or `str` values are required; composite aliases on `Flag`; compare by `is` / `is not` (except `IntEnum` / `StrEnum`, which support `==`) |
| `dict` / `set` / `tuple` | Lookups, deduplication, immutable sequences | Accept `Sequence[T]` / `Mapping[K, V]` in signatures |
| Generators (`Iterator[T]` / `Iterable[T]`) | Single-pass streams, lazy read-only views | `yield` / `yield from` / generator expressions |
| `typing.Protocol` | Structural interfaces, decoupled seams, test fakes | Keep narrow and consumer-defined; avoid `@runtime_checkable` unless `isinstance()` is truly needed (checks attribute presence only, not signatures) |

**Simplicity threshold:** Earn every abstraction. Only introduce
`@dataclass_transform` registries, `Flag` masks, custom containers, or
`Protocol`s when multiple variants, collaborators, or test boundaries genuinely
benefit; otherwise prefer a plain function, concrete type, `Callable`,
`dataclass`, or typed `dict[K, V]` lookup.

### 2. Pure Core, Slotted Imperative Shell

-   **Extract pure calculations:** Write metrics, scoring, parsing, and
    filtering as pure functions over `Sequence`/`Iterable`/`Mapping` inputs
    returning new values or immutable records—no I/O, no ambient clock/env
    reads, no mutating caller inputs. Pass timestamps, RNGs, or config as
    explicit arguments.
-   **Stream when memory matters:** Accept `Iterable[T]` for single-pass
    functions and `Sequence[T]` when `len()`, indexing, or multiple passes are
    needed. Return an `Iterator[T]` / `Iterable[T]` for single-pass streams and
    `tuple[T, ...]` when callers reuse, index, or cache results.
-   **Keep stateful classes slotted and lean:** Declare `__slots__` (and
    `@final` where inheritance is unintended), keep mutable state minimal, and
    store history entries as immutable records.
-   **Group cohesive sub-state instead of bloating records:** When a core
    dataclass starts accumulating fields for a secondary concern (such as UI
    bindings, sync tasks, or retry metadata), group those fields into a
    dedicated slotted record or collaborator rather than letting the parent
    dataclass grow wide.
-   **Name and document non-obvious state flags:** Avoid vague boolean names
    like `dirty` or `flag`. Prefer intent-revealing names (e.g.,
    `_node_rebuild_pending`) paired with a brief one-line docstring directly
    beneath the attribute definition (so Sphinx and IDEs render it) stating
    what sets the flag and what consumes it.

### 3. Tables Over Branch Chains

-   Replace multi-branch `if/elif` chains with `dict` dispatch or
    `(state, trigger) -> next_state` transition tables where adding cases
    should be a data edit rather than control-flow surgery.
-   Use `@dataclass_transform(frozen_default=True)` registries when modules or
    plugins register many typed event or command classes.

### 4. Python 3.14–3.15 Type Hygiene

-   Use PEP 695 generics (`class Result[T]:`, `def index_by[K, V](...)`) and
    `type` aliases (`type Handler = Callable[[Request], Response]`).
-   Use `Self`, `@override`, and `Protocol` (never `object` + `# type: ignore`).
-   Python 3.14 defers annotations natively (PEP 649); place type-only imports
    (`collections.abc`, `typing` protocols, type-only module imports) under
    `if TYPE_CHECKING:` to satisfy `ruff` (`TC001`–`TC003`) and minimize
    runtime imports.
-   Use `auto()` for `Enum` / `Flag` values; when explicit `int` or `str` values are required, subclass `IntEnum` or `StrEnum` explicitly.
-   Compare `Enum` / `Flag` members with `is` / `is not` (except `IntEnum` / `StrEnum`).

For verified Python 3.14 code examples, see
[Data Modeling & Pipeline Patterns](./references/patterns.md).

## Guardrails & Verification

-   Avoid third-party validation libraries, parallel boolean flags (replace with
    `Enum`/`Flag`), anemic dict-wrapper classes, mutating caller arguments, and
    `# type: ignore` workarounds.
-   Verify `uv run ruff format --check --diff`, `uv run ruff check`, and
    `uv run ty check`.
