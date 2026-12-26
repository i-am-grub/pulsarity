---
name: effective-vitest
description: >-
  Write isolated, maintainable, high-signal frontend unit and component tests
  with Vitest, @vue/test-utils, and happy-dom. Covers behavior-driven
  assertions, Vue 3.5/Pinia/Router/I18n setup, async flushing, test doubles,
  and test isolation. Use when writing, refactoring, or debugging Vitest tests.
---

# Effective Vitest Design

Write tests that verify **observable behavior**, run **in complete isolation**,
and fail with **clear diagnostics**. Test at the lowest layer that exercises
the contract, using real lightweight Vue/Pinia/Router instances instead of
brittle internal mocks.

## Core Principles

### 1. Test Behavior, Not Implementation

-   **Assert observable outcomes:** Verify return values, rendered DOM,
    emitted events (`wrapper.emitted()`), store state, or route navigation
    rather than `wrapper.vm` internals or private helper calls.
-   **Structure with Arrange-Act-Assert:** Keep setup, action, and assertions
    visually distinct, with one logical scenario per `it` / `test` block and
    contract-oriented names (such as `"rejects empty name before submitting"`).
-   **Query by user-facing semantics:** Prefer accessible attributes, roles,
    labels, and visible text (`[role="alert"]`, `aria-disabled`, button text)
    over brittle CSS utility classes or deep DOM structure selectors.

### 2. Pick the Lowest Effective Test Layer

-   **Pure TypeScript first:** Test domain logic, formatters, reducers, route
    guards, and Protobuf boundary mappers directly in plain `.test.ts`
    files without mounting Vue components or touching the DOM.
-   **Composables and stores:** Test Pinia 4 setup stores with a fresh
    `setActivePinia(createPinia())` per test. Test composables inside
    `effectScope()` (and call `scope.stop()` to verify `onScopeDispose()` /
    `onWatcherCleanup()`), or mount a minimal host component when component
    lifecycle hooks are needed.
-   **Components with `@vue/test-utils`:** Prefer `mount()` over
    `shallowMount()` so templates, slots, and child contracts are exercised
    together. Use targeted `global.stubs` only for heavy or external subtrees.

### 3. Test Pure Functions Thoroughly, Beyond 100% Coverage

Pure TypeScript helpers, data structures, boundary parsers/mappers, and
deterministic state/routing logic should maintain **100% statement and branch
coverage**, but coverage is a floor—not the finish line. A single happy-path
test can execute every branch while missing real contract bugs. Systematically
cover:

-   **Boundaries & degenerate inputs:** Empty arrays/maps/strings,
    single-element inputs, `null`/`undefined`/omitted optional fields,
    zero/negative numbers, exact threshold boundaries (`<`, `===`, `>`), and
    out-of-range indices or slices.
-   **Ties, duplicates, and ordering:** Equal sort keys or duplicate values
    (stability, shared ranks), tiebreaker precedence, and out-of-order inputs.
-   **Variant & flag interactions:** Combinations of discriminated union
    variants, permissions, feature flags, or option modes (e.g., authenticated
    × permission present/missing × dynamic route states).
-   **Mutation, removal, and immutability:** Updating existing keys, removing
    elements (including the only or winning entry), verifying caller inputs are
    not mutated, and confirming derived/cached state recomputes cleanly.
-   **Malformed & invalid boundary inputs:** Unexpected/missing protobuf
    submessages, invalid enum/discriminant values, or out-of-domain inputs
    that must throw typed errors or return safe fallbacks.

### 4. Wire Vue 3.5 Ecosystem Boundaries Cleanly

-   **Fresh plugins per test:** Pass fresh instances in `global.plugins`—never
    reuse a shared Pinia, Vue Router, or Vue I18n instance across tests.
-   **Use real lightweight routers and i18n:** Create a memory-history Vue
    Router 5 instance (`createMemoryHistory()`) when testing route props or
    return-based guards, and a minimal `createI18n({ legacy: false, ... })`
    instance rather than mocking `useRoute()` or `useI18n()` globally.
-   **Verify modern SFC contracts:** Exercise `defineModel()` updates
    (`"update:modelValue"`), typed `defineEmits`, scoped slots, and accessible
    `useId()` label associations directly through the mounted wrapper:

```ts
import { mount } from "@vue/test-utils";
import { createPinia } from "pinia";
import { afterEach, describe, expect, it } from "vitest";

import HeatBanner from "./HeatBanner.vue";

describe("HeatBanner", () => {
	let wrapper: ReturnType<typeof mount> | undefined;

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("emits start when the operator activates the start button", async () => {
		wrapper = mount(HeatBanner, {
			props: { heatName: "Heat 1", canStart: true },
			global: { plugins: [createPinia()] },
		});

		await wrapper.get('button[type="button"]').trigger("click");

		expect(wrapper.emitted("start")).toHaveLength(1);
	});
});
```

### 5. Parameterize Edge Cases and Use Typed Factories

-   **Collapse repetitive cases with `it.each`:** Cover boundary inputs, error
    variants, and state transitions with `it.each([...])` and descriptive case
    names instead of copy-pasting test blocks.
-   **Use typed fixture factories:** Build domain records with small
    `make*` factory helpers that accept `Partial<T>` overrides. Keep tests
    strictly typed (`frontend/tsconfig.vitest.json`, `eslint --max-warnings 0`) with
    `import type`, no `any`, and no non-null assertions (`!`).

### 6. Prefer Fakes and Narrow Stubs Over Deep Mocks

-   **Mock only at external edges:** Restrict `vi.spyOn()`, `vi.stubGlobal()`,
    or fakes to true external boundaries—HTTP/`fetch` clients, WebSocket or
    `SharedWorker` connections, browser storage, and clocks
    (`vi.useFakeTimers()`).
-   **Avoid broad `vi.mock()` chains:** Mocking several internal modules to
    test another makes tests brittle during refactors and hides integration
    bugs. Prefer dependency injection or small typed fakes.
-   **Clean up every side effect:** Restore spies, globals, and fake timers in
    `afterEach` (`vi.restoreAllMocks()`, `vi.unstubAllGlobals()`,
    `vi.useRealTimers()`) and unmount wrappers so listeners never leak.

### 7. Handle Async Work and `happy-dom` Limits Explicitly

-   **Flush async boundaries deterministically:** Await `flushPromises()` from
    `@vue/test-utils` and `nextTick()` after triggering async actions, and use
    `await vi.advanceTimersByTimeAsync(...)` with fake timers. Never synchronize
    with `setTimeout` sleeps.
-   **Respect `happy-dom` boundaries:** `happy-dom` does not perform real CSS
    layout/geometry, full `<dialog>.showModal()` top-layer focus trapping, or
    real browser worker/network stacks. Stub small missing Web APIs only at the
    boundary; move real layout, keyboard focus, and multi-step browser flows to
    Playwright.
-   **Run targeted checks fast:** Iterate with `bun run test <path>` or
    `bun run test:watch`, and verify with `bun run type-check` and
    `bun run lint`.

## Anti-Patterns to Avoid

-   **Coverage-only tests for pure logic:** Writing one monolithic test per
    helper or mapper just to reach 100% branch coverage while skipping
    nullish/empty inputs, ties/duplicates, variant interactions, or
    removal/immutability edge cases.
-   **Inspecting `wrapper.vm` internals:** Reading or mutating internal refs or
    calling private component methods couples tests to implementation details.
-   **Shared mutable state across tests:** Reusing a module-level Pinia store,
    router, or mutable fixture object causes order-dependent failures.
-   **Sleep-based waits:** Using `new Promise((r) => setTimeout(r, 50))` makes
    tests slow and flaky; await `flushPromises()`, `nextTick()`, or explicit
    resolved promises instead.
-   **Over-mocking internal modules:** Deep `vi.mock()` hierarchies hide broken
    contracts between pure modules, stores, and components.
-   **Broad truthiness checks:** Prefer `toStrictEqual`, `toEqual`, or
    `toThrowError(/pattern/)` over `toBeTruthy()` so failure diffs are exact.

## Test Checklist

Before finalizing new or updated Vitest tests, verify:

1.  Each test asserts observable behavior at the lowest effective layer (pure
    TS, composable/store, or mounted component).
2.  Pure TypeScript helpers, mappers, and deterministic logic achieve 100%
    statement and branch coverage **and** cover boundaries/nullish inputs,
    ties/duplicates, variant interactions, and mutation/error contracts.
3.  Repeated boundary or error cases are parameterized with `it.each` /
    `test.each`.
4.  Every test uses fresh Pinia/Router/I18n instances and cleans up wrappers,
    mocks, globals, timers, and `effectScope`s in `afterEach`.
5.  Async updates use `flushPromises()`, `nextTick()`, or fake-timer helpers
    with no `setTimeout` sleeps.
6.  Test code passes `bun run test`, `bun run type-check`, and `bun run lint`
    with zero warnings or `any` escape hatches.
