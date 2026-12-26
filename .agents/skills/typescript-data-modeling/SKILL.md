---
name: typescript-data-modeling
description: >-
  Model TypeScript domain data and stateless transformations using erasable
  type-level primitives (readonly interfaces, discriminated unions, as const
  objects, ReadonlyMap/ReadonlySet), type narrowing, lookup tables, and pure
  functions. Use when designing, refactoring, typing, or reviewing TypeScript
  domain models, state shapes, boundary parsers, or stateless helpers.
---

# TypeScript Data Modeling

Model frontend domain data with **explicit, immutable, erasable TypeScript
types**, keep stateless calculations in **pure functions**, and use
**declarative lookup tables** for dispatch and transitions. Prefer built-in
TypeScript and standard Web/ECMAScript primitives over heavy runtime validation
frameworks or ad-hoc mutable objects.

## Core Principles

### 1. Choose the Right TypeScript Primitive

Pick the simplest erasable construct that makes invalid states unrepresentable:

| Construct | Use When | Key Defaults / Idioms |
| :--- | :--- | :--- |
| `interface` / `type` with `readonly` | Primary domain records, DTOs, configs | Mark fields `readonly`; use `readonly T[]` for lists |
| Discriminated union | Async states, modal modes, tagged events | Common literal `kind` or `status` discriminant |
| `as const` object + union type | Finite states, closed option sets | Replaces TS `enum`; compatible with erasable syntax |
| `ReadonlyMap` / `ReadonlySet` | Keyed lookups, deduplication, O(1) access | Prefer over dynamic plain-object dictionaries |
| Branded primitive (`string & ...`) | Distinct IDs or units (`UserId`, `Ms`) | Prevents accidental argument swapping at zero cost |
| `unknown` + type guard | Untrusted JSON, storage, wire boundaries | Narrow and convert at the boundary into domain types |

For detailed examples, see
[Data Modeling Patterns](./references/data-modeling.md).

### 2. Keep Stateless Logic Pure and Non-Mutating

-   **Extract pure calculations:** Write formatting, filtering, sorting,
    aggregation, and validation logic as **pure functions** over `readonly`
    inputs that return new values without mutating caller data or performing
    I/O.
-   **Use non-mutating collection methods:** Prefer Baseline modern array
    methods (`toSorted`, `toReversed`, `toSpliced`, `with`) and spread/copy
    updates over in-place mutators (`sort`, `reverse`, `splice`, `push`) on
    caller-owned arrays.
-   **Handle indexed access safely:** Treat array/record lookups as potentially
    `undefined` (matching `noUncheckedIndexedAccess`), checking bounds or using
    `Map.get` with explicit fallbacks instead of non-null assertions (`!`).
-   **Separate domain logic from framework state:** Keep domain calculations in
    plain `.ts` modules free of Vue reactivity, DOM globals, or network calls so
    they are trivially readable, reusable, and unit-testable.

For detailed examples, see
[Pure vs. Impure Function Design](./references/pure-vs-impure.md).

### 3. Narrow at Boundaries and Prefer Lookup Tables

-   **Parse, don't validate repeatedly:** Convert untrusted external inputs
    (API payloads, `localStorage`, URL params) into strict domain records at
    the boundary, returning explicit result unions or throwing early.
-   **Narrow Protocol Buffer messages at the edge:** Treat generated
    Protobuf-ES (`@bufbuild/protobuf`) message types as wire input shapes. For
    `fromBinary()` outputs, narrow optional nested submessages, open proto3
    enums (handling `0` / `UnknownEnum` values explicitly), `bigint` timestamps,
    and discriminated-union `oneof` branches into `readonly` domain models once
    at the transport boundary, while avoiding redundant runtime checks on
    proto3 scalars that `fromBinary()` already populates.
-   **Enforce exhaustiveness:** Handle every variant of a discriminated union
    using an exhaustive `never` check (`assertNever`) so adding a new variant
    triggers a compile-time error everywhere it must be handled.
-   **Use `satisfies` for lookup tables:** Express status labels, badge
    variants, state transitions, and handler maps as `as const satisfies
    Record<Key, Value>` objects instead of long `if/else` or `switch` chains.

For detailed examples, see
[Narrowing and Table-Driven Logic](./references/narrowing-and-tables.md).

### 4. Modern TypeScript Type Hygiene

-   **Stick to erasable syntax:** Avoid TypeScript `enum`, `namespace`, and
    constructor parameter properties so code remains valid with
    `erasableSyntaxOnly` and direct type stripping.
-   **Use `import type`:** Explicitly separate type-only imports from runtime
    imports to keep bundles lean and prevent circular runtime dependencies.
-   **Avoid escape hatches:** Do not use `any`, double casts
    (`as unknown as T`), or non-null assertions (`!`) to silence the type
    checker; narrow with `unknown`, type predicates, or runtime checks instead.
-   **Write high-signal TSDoc/JSDoc:** Document exported types, public helpers,
    and boundary parsers with concise TSDoc focusing on intent, units,
    invariants, `null` semantics, and `@throws`. Never repeat TypeScript types
    in `{type}` tags or add boilerplate comments that restate the identifier.

## Anti-Patterns to Avoid

-   **Parallel boolean flags:** Replace
    `isLoading: boolean; isError: boolean; data: T | null` with a single
    discriminated union (`idle` | `loading` | `success` | `error`).
-   **TypeScript `enum`s:** Prefer `as const` objects paired with a derived
    union type.
-   **Anemic data classes:** Avoid classes that only wrap plain fields with
    getters/setters when a `readonly` interface and pure functions suffice.
-   **Hidden mutation:** Never mutate arguments passed into helper functions;
    return new arrays, maps, or record objects.
-   **Leaky wire types:** Do not thread raw transport/protobuf/nullable API
    shapes through UI components; map them into clean domain models at the edge.
    *Exception:* Passing decoded Protobuf-ES message objects directly into
    stores/UI is acceptable when (1) frontend and backend `.proto` definitions
    live in the same repo and are kept in sync, (2) the payload is large or
    high-frequency (for example, bulk UI snapshots or WebSocket updates) where
    per-item copying is measurable overhead, and (3) decoded messages are
    treated as immutable (`readonly` views and `shallowRef` / `shallowReactive`
    in Vue) with non-JS-native fields (`Timestamp`, etc.) still normalized
    where needed.

## Design Checklist

Before finalizing TypeScript models or helpers, verify:

1.  Are domain records immutable (`readonly` fields and `readonly` collections)
    with mutually exclusive states modeled as discriminated unions?
2.  Is all syntax erasable (no TS `enum`, `namespace`, or parameter properties)
    and free of `any` or unsafe `as` casts?
3.  Are external payloads narrowed and converted at the boundary, with
    exhaustive `never` checks on union branches?
4.  Are stateless calculations pure, non-mutating, and independent of UI or
    framework reactivity?
5.  Are multi-branch mappings expressed as `satisfies`-checked lookup tables?
