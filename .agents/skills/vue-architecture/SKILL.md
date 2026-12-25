---
name: vue-architecture
description: >-
  Write readable, maintainable, performant Vue 3.5+ applications using
  Composition API (<script setup lang="ts">), Pinia setup stores, Vue Router,
  Vue I18n, and safe Markdown rendering. Use when creating, refactoring, or
  reviewing Vue components, composables, stores, routes, or i18n usage.
---

# Vue Architecture

Build Vue 3.5+ interfaces with **explicit typed component contracts**,
**minimal reactive surfaces**, and **clean separation between UI and pure
TypeScript logic**. Favor modern Composition API primitives and disciplined
lifecycle cleanup so the deployed app stays fast, predictable, and easy to
maintain.

## Core Principles

### 1. Modern `<script setup lang="ts">` Component Contracts

-   **Use type-based macros:** Declare `defineProps<Props>()` (with reactive
    props destructuring for defaults), `defineEmits<Emits>()`,
    `defineModel<T>()`, and `defineSlots<Slots>()` instead of runtime prop
    objects or manual `modelValue` boilerplate.
-   **Use Vue 3.5+ DOM & ID helpers:** Use `useTemplateRef("key")` for typed
    template refs and `useId()` for unique, collision-free `id` / `for` /
    `aria-describedby` associations across component instances.
-   **Keep components focused:** Split large views into small presentational
    components (props in, events/slots out) and thin container views that wire
    up stores, routes, and async boundaries.
-   **Render Markdown safely:** Never pass untrusted or dynamic content to
    `v-html`. Render Markdown through a safe component renderer (such as
    `@crazydos/vue-markdown`) with raw HTML disabled or strictly sanitized.
-   **Document non-obvious contracts:** Add concise TSDoc/JSDoc comments on
    exported composables, store actions, and non-obvious `defineProps` fields
    (documenting intent, units, or edge cases without repeating TS types).

For detailed examples, see
[Component Patterns](./references/component-patterns.md).

### 2. Reactivity Hygiene and Composables

-   **Derive with `computed`, not `watch`:** Compute derived values with
    `computed()`. Reserve `watch` / `watchEffect` strictly for external side
    effects (network calls, timers, DOM APIs, storage).
-   **Avoid deep reactivity overhead:** Use `shallowRef` / `shallowReactive`
    for large immutable payloads, lists, or external class instances; expose
    store or composable state via `readonly()` when callers should not mutate
    it.
-   **Always clean up side effects:** Cancel in-flight fetches, timers, and
    listeners using `onWatcherCleanup()`, `onScopeDispose()`, and
    `AbortController`.
-   **Design flexible composables:** Name composables `use*`, accept
    `MaybeRefOrGetter<T>` inputs (read via `toValue()`), keep responsibilities
    narrow, and return a plain object of `Ref`s and functions so callers can
    destructure safely.

For detailed examples, see
[Reactivity and Composables](./references/reactivity-and-composables.md).

### 3. Ecosystem Best Practices (Pinia, Vue Router, Vue I18n)

-   **Pinia setup stores:** Write stores with setup syntax
    (`defineStore("id", () => { ... })`), keep business logic in pure `.ts`
    modules, destructure with `storeToRefs()`, load data on demand, and
    explicitly clear/unload large data when no longer needed.
-   **Vue Router:** Lazy-load route views (`() => import(...)`), pass route
    params as component props (`props: true`) to decouple views from
    `useRoute()`, augment `RouteMeta` for typed metadata, and return booleans
    or route locations from navigation guards instead of calling `next()`.
-   **Vue I18n:** Use Composition API `useI18n()` (avoid legacy `$t` Options
    API mode). Use named interpolation, ICU pluralization, and `Intl`-backed
    `d()` / `n()` formatters. Localize all user-facing text, including
    `aria-label`s, placeholders, and error messages—never concatenate
    translated fragments.

For detailed examples, see
[Ecosystem and State Patterns](./references/ecosystem-and-state.md).

### 4. Runtime Performance and UX Resilience

-   **Key lists stably:** Always use a stable domain ID for `:key` in `v-for`,
    never the array index on lists that can reorder, filter, or mutate.
-   **Handle all UI states:** Explicitly render loading, empty, and error
    states (using discriminated union state types) rather than flashing blank
    containers or stale data.
-   **Defer heavy subtrees:** Use lazy routes, `defineAsyncComponent()`, and
    `v-memo` (only where measured) for heavy panels or large grids.

## Anti-Patterns to Avoid

-   **Mutating props directly:** Emit an event or use `defineModel()` instead.
-   **`watch` chains synchronizing state:** Replace with `computed()` to avoid
    redundant renders and stale intermediate states.
-   **God stores and unbounded caches:** Do not dump unrelated slices or large
    datasets permanently into a global store.
-   **Legacy Options API or `next()` guards:** Use `<script setup lang="ts">`,
    setup stores, `useI18n()`, and return-based router guards.
-   **Unsanitized `v-html`:** Avoid `v-html` for user or external content; use
    a safe Markdown component renderer.

## Design Checklist

Before finalizing Vue code, verify:

1.  Do components use `<script setup lang="ts">` with typed `defineProps`,
    `defineEmits`, `defineModel`, `useTemplateRef`, and `useId` where relevant?
2.  Is derived state expressed with `computed()` and are side effects cleaned
    up via `onWatcherCleanup()` / `AbortController`?
3.  Are Pinia stores thin setup stores that load on demand and release unused
    data, with `storeToRefs()` used at call sites?
4.  Are routes lazy-loaded, typed via `RouteMeta`, decoupled with props, and
    using return-based navigation guards?
5.  Are all user-facing strings (including accessible labels) localized via
    `useI18n()` without string concatenation?
