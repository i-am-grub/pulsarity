---
name: effective-vitest
description: >-
  Write isolated, maintainable, high-signal frontend unit and component tests
  with Vitest, @vue/test-utils, and happy-dom (`frontend/src/**/*.test.ts`).
  Covers wired Vue 3.5/Pinia/Router/I18n setup, Protobuf-ES test data,
  `useAsyncAction`, async flushing, and test isolation. Use when writing,
  refactoring, or debugging frontend tests.
---

# Effective Vitest Design

Follow the universal requirement-driven testing rules in `AGENTS.md` (derive
cases from specs/contracts rather than existing code, ask on ambiguity, verify
red-to-green failures, and cover positive, negative, empty, and error paths).
Apply the frontend-specific Vitest conventions below.

## Core Practices

### 1. Pick the Lowest Effective Layer Without Skipping Wiring

-   **Pure TypeScript first:** Test domain helpers, formatters, reducers, route
    guards, and Protobuf boundary mappers directly in plain `.test.ts` files
    without mounting Vue components or touching the DOM.
-   **Thorough edge-case coverage on pure logic:** Even though no Vitest
    coverage plugin is installed in `package.json`, systematically exercise
    boundaries (empty collections/strings, `null`/`undefined`/omitted optional
    protobuf submessages, `<`/`===`/`>` thresholds), ties/ordering, variant and
    permission combinations, caller-input immutability, and invalid/malformed
    boundary payloads. Collapse repetitive cases with `it.each([...])`.
-   **Stores & composables:** Test Pinia setup stores with a fresh
    `setActivePinia(createPinia())` per test. Test composables inside
    `effectScope()` (calling `scope.stop()` to verify `onScopeDispose()` /
    `onWatcherCleanup()`), or mount a minimal host component when component
    lifecycle hooks are needed.
-   **Wired components via `mount()`:** Prefer `mount()` over `shallowMount()`
    so templates, slots, stores, routers, and child contracts are verified
    together. Assert observable DOM, `wrapper.emitted()`, store state, or route
    changes—never `wrapper.vm` internals. Query by user-facing semantics
    (`[role="alert"]`, `aria-disabled`, labels, button text) over utility
    classes. Use targeted `global.stubs` only for heavy subtrees.

### 2. Wire Vue 3.5, Protobuf-ES, and Repo Idioms Cleanly

-   **Fresh plugins per test:** Pass fresh `createPinia()`, memory-history Vue
    Router (`createMemoryHistory()`), and minimal
    `createI18n({ legacy: false, locale: "en-us", messages: ... })` instances
    in `global.plugins` instead of reusing globals or mocking `useRoute()` /
    `useI18n()`.
-   **Protobuf-ES payloads:** Construct typed wire messages with
    `create(Schema, { ... })` (and `toBinary`/`fromBinary` when testing wire
    decoding) from `@bufbuild/protobuf` and `@/protobuf/*_pb`.
-   **`useAsyncAction` & aborts:** Verify loading disable states, local
    `errorMessage` rendering, and silent preservation of store state on
    `new DOMException("Aborted", "AbortError")`.
-   **Typed wrappers & factories:** Type component wrappers as
    `VueWrapper | undefined` and build domain records with small `make*`
    factories accepting `Partial<T>` overrides:

```ts
import { create } from "@bufbuild/protobuf";
import { mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, describe, expect, it } from "vitest";
import { UIButtonFieldSchema } from "@/protobuf/ui_pb";
import ButtonField from "./ButtonField.vue";

describe("ButtonField.vue", () => {
	let wrapper: VueWrapper | undefined;

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("renders the button text and disables when requested", () => {
		const field = create(UIButtonFieldSchema, {
			elementId: 1,
			visible: true,
			text: "Start Heat",
		});

		wrapper = mount(ButtonField, { props: { field, disabled: true } });

		const button = wrapper.get('button[type="button"]');
		expect(button.text()).toBe("Start Heat");
		expect(button.attributes("disabled")).toBeDefined();
	});
});
```

### 3. Boundaries, Cleanup, and `happy-dom` Limits

-   **Mock only at external edges:** Restrict `vi.spyOn()`, `vi.stubGlobal()`,
    or narrow `vi.mock()` overrides to external boundaries (`@/api/http`,
    `@/api/ws/client`, `fetch`, `WebSocket`/`SharedWorker`/`MessagePort`,
    storage, and `vi.useFakeTimers()`). Avoid deep internal `vi.mock()` chains.
-   **Respect `vite.config.ts` auto-cleanup:** `frontend/vite.config.ts`
    already configures `restoreMocks: true`, `clearMocks: true`, and
    `unstubGlobals: true` globally. In `afterEach`, focus on cleaning up what
    Vitest does not auto-reset: `wrapper?.unmount()`, `vi.useRealTimers()`, and
    `scope.stop()`.
-   **Deterministic async flushing:** Await `flushPromises()` from
    `@vue/test-utils` and `nextTick()` after triggering async actions, and use
    `await vi.advanceTimersByTimeAsync(...)` with fake timers. Never sleep with
    `setTimeout`.
-   **Respect `happy-dom` limits:** `happy-dom` does not implement real CSS
    layout geometry, native `<dialog>.showModal()` top-layer focus trapping, or
    browser-managed `SharedWorker` lifecycles. Stub small missing Web APIs only
    at the boundary and avoid asserting computed pixel geometry.

## Guardrails & Verification

-   Avoid implementation-mirroring assertions, inspecting `wrapper.vm`, shared
    mutable Pinia/router instances across tests, `setTimeout` waits, broad
    `toBeTruthy()` checks (prefer `toStrictEqual`/`toEqual`/`toThrowError`),
    and `any` or non-null (`!`) escape hatches.
-   Colocate tests next to source files (`frontend/src/**/*.test.ts`) and keep
    them clean under `frontend/tsconfig.vitest.json`.
-   Iterate with `bun run test <path>` or `bun run test:watch`, and verify
    `bun run test`, `bun run type-check`, and `bun run lint` (zero warnings).
