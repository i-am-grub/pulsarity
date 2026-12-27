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
types**, keep stateless logic in **pure functions**, and use **declarative
lookup tables** over sprawling branch chains.

## Core Principles

### 1. Choose the Simplest Erasable Primitive

| Construct | Use When | Idioms |
| :--- | :--- | :--- |
| `interface` / `type` with `readonly` | Domain records, DTOs, configs | `readonly` fields and `readonly T[]` lists |
| Discriminated union | Async states, tagged messages, modes | Literal `kind` or `status` discriminant |
| `as const` object + union type | Finite states, closed option sets | Replaces TS `enum`; erasable at runtime |
| `ReadonlyMap` / `ReadonlySet` | Dynamic keyed lookups, deduplication | Avoids prototype collisions; O(1) `.get`/`.has` |
| Branded primitive (`T & { readonly __brand: ... }`) | Swappable IDs or units (`Ms`, `UserId`) | Zero runtime cost; use only when confusion is a real risk |
| `unknown` + type predicate | Untrusted JSON, storage, `postMessage` | Narrow once at the boundary into domain types |

**Simplicity threshold:** Only introduce branded primitives, custom type
guards, or `satisfies` tables when a real bug class or multiple call sites
justify them; keep single-use helpers plain and direct.

### 2. Pure, Non-Mutating Domain Helpers

-   **Keep domain logic framework-free:** Put sorting, formatting, filtering,
    and validation in plain `.ts` modules free of Vue reactivity, DOM globals,
    and network I/O. Pass non-deterministic inputs (`nowMs`, `locale`) as
    parameters.
-   **Do not mutate caller inputs:** Create fresh copies before sorting or
    updating (`entries.filter(...).sort(...)`, `[...items].sort(...)`, spread /
    `slice`) instead of mutating `readonly` inputs in place. Note that
    `@vue/tsconfig/tsconfig.dom.json` does not enable ES2023 `toSorted` /
    `toReversed` lib typings.
-   **Handle unchecked indexed access:** `frontend/tsconfig.app.json` enables
    `noUncheckedIndexedAccess`; handle `undefined` explicitly via `.at(0)`,
    bounds checks, or `Map.get()` fallbacks rather than `!`.

### 3. Narrow at Boundaries & Enforce Exhaustiveness

-   **Parse once at the edge:** Convert untrusted JSON, storage, or API wire
    shapes into strict `readonly` domain models at the transport boundary. For
    Protocol Buffer (`@bufbuild/protobuf`) boundary narrowing and the bulk
    hot-path exception (`ui.ts` / `ui_elements.ts`), see
    `.agents/skills/protobuf-contracts/SKILL.md`.
-   **Exhaustive `never` checks:** Finish `switch` blocks over discriminated
    unions with `assertNever(value)` so adding a variant fails compilation
    everywhere it must be handled.
-   **`satisfies` lookup tables:** Express status metadata, error maps, and
    state transitions as `as const satisfies Record<Key, Config>` objects.

### 4. Repo Type & Comment Hygiene

-   **Erasable syntax only (`erasableSyntaxOnly`):** Never use TS `enum`,
    `namespace`, or constructor parameter properties.
-   **Inline type imports:** Follow `frontend/eslint.config.mjs`
    (`@typescript-eslint/consistent-type-imports` with `inline-type-imports`),
    e.g., `import { foo, type FooOptions } from "./mod";`.
-   **Zero escape hatches:** Never use `any`, double casts (`as unknown as T`),
    or non-null assertions (`!`) to silence `vue-tsc` / `strictTypeChecked`.
-   **High-signal TSDoc:** Document exported APIs and boundary parsers with
    intent, units, `null` semantics, and `@throws`—never duplicate TS types in
    `{type}` tags or restate identifier names.

For concise, lint-clean examples, see
[TypeScript Data Modeling Patterns](./references/patterns.md).

## Guardrails & Verification

-   Avoid parallel boolean flags (`isLoading` + `isError` + `data`), TS
    `enum`s, anemic data classes, in-place argument mutation, and leaky raw
    wire types outside `frontend/src/api/`.
-   Verify `bun run type-check`, `bun run lint`, and `bun run test`.
