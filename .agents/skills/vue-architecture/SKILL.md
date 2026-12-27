---
name: vue-architecture
description: >-
  Write readable, maintainable, performant Vue 3.5+ applications in Pulsarity
  using Composition API (<script setup lang="ts">), domain-only Pinia setup
  stores, `useAsyncAction`, Vue Router 5, Vue I18n (`en-us.json` packs), and
  sanitized Markdown rendering. Use when creating, refactoring, or reviewing
  Vue components, composables, stores, routes, or i18n usage.
---

# Vue Architecture (Pulsarity Frontend)

Build Vue 3.5+ interfaces with **explicit typed contracts**, **lean reactive
surfaces**, and **clean separation between UI, domain stores, and transport**
(see `docs/project_dev/frontend/index.md` and `data_flow.md`).

## Core Principles

### 1. Modern `<script setup lang="ts">` Components

-   **Type-based macros:** Use `defineProps<Props>()` (with reactive props
    destructuring for defaults), `defineEmits<Emits>()`, `defineModel<T>()`,
    `defineSlots<Slots>()`, and `defineOptions({ name: "..." })` when a
    component needs an explicit multi-word name.
-   **Vue 3.5+ DOM & ID helpers:** Use `useTemplateRef<El>("key")` for typed
    template refs and `useId()` for unique `id` / `for` / `aria-describedby`
    associations across repeated instances.
-   **Focused components:** Keep leaf components presentational (props in,
    events/slots out) and thin container views wired to stores and routes.
-   **Sanitized Markdown only:** Never render untrusted/dynamic content with
    `v-html`. With `@crazydos/vue-markdown`, **always pass the `sanitize`
    prop** (`<VueMarkdown :markdown="source" sanitize />`)—its `sanitize` prop
    defaults to `false` while `allowDangerousHtml` defaults to `true`.

### 2. Reactivity Hygiene, `useAsyncAction`, and Cleanup

-   **`computed` over `watch`:** Derive state with `computed()`; reserve
    `watch` / `watchEffect` strictly for external side effects.
-   **Shallow containers:** Use `shallowRef` for replaced domain records and
    `shallowReactive(new Map())` exposed as `ReadonlyMap` for keyed collections
    (O(1) updates, per-key tracking, zero deep-proxy overhead).
-   **Component-local async state:** Manage per-form/per-action `isLoading` and
    `errorMessage` via `useAsyncAction()`
    (`frontend/src/composables/useAsyncAction.ts`), not inside shared Pinia
    stores.
-   **Deterministic cleanup:** Cancel superseded requests, listeners, and
    observers with `onWatcherCleanup()`, `onScopeDispose()`, and
    `AbortController`.
-   **Simplicity threshold:** Do not create single-use composables or Pinia
    stores when local component state or a plain `.ts` helper suffices. Name
    shared composables `use*`, accept `MaybeRefOrGetter<T>` (`toValue()`), and
    return a plain object of refs and functions.

### 3. Pinia, Vue Router 5, and Pulsarity Localization

-   **Domain-only Pinia setup stores:** Write `defineStore("id", () => ...)`,
    delegate parsing/fetch to `frontend/src/api/http/` (never raw `fetch` +
    unsafe `as` casts inside stores), ignore `AbortError` (`isAbortError`),
    expose an explicit `clear()` action to unload unused data, and destructure
    reactive state with `storeToRefs()`.
-   **Vue Router 5:** Lazy-load route views (`() => import(...)`), prefer
    `props: true` where helpful, augment `RouteMeta` for typed metadata, and
    use return-based navigation guards (never legacy `next()`). Register
    `setupRouter()` after `app.use(pinia)` and before `app.use(router)` (see
    `docs/project_dev/frontend/routing.md`).
-   **Pulsarity Vue I18n (`frontend/src/i18n/`):**
    -   Packs load dynamically from `/api/localization-pack/{key}` into two
        top-level maps: `messages.<key>` and `pluralization.<key>` (using `{n}`
        for plural counts, e.g., `"no pilots | one pilot | {n} pilots"`).
    -   Prefer `const { t, locale } = useI18n()` over `$t` for explicitness and
        type safety. Never concatenate translated fragments; localize
        `aria-label`, placeholders, titles, and status messages.
    -   **Mandatory fallback sync:** Every new `messages` or `pluralization`
        key **must** have an entry in
        `localization/src/pulsarity_localization/locals/en-us.json`.
    -   For locale-aware numbers/dates/relative times, see `Intl.*` guidance in
        `.agents/skills/modern-web-ui/SKILL.md` (passing `locale.value`).

### 4. Runtime Performance & List Stability

-   Always use a stable domain ID for `:key` in `v-for`, never array indices on
    mutable/reorderable lists.
-   Explicitly render loading, empty, and error states. Defer heavy subtrees
    with lazy routes or `defineAsyncComponent()` (and `v-memo` only when
    measured).

For verified Pulsarity-aligned examples, see
[Vue Architecture Patterns](./references/patterns.md).

## Guardrails & Verification

-   Never mutate props directly, omit `sanitize` on `<VueMarkdown>`, store
    UI form `isLoading`/`errorMessage` inside Pinia stores, use `next()` router
    guards, or leave unbounded data in memory without `clear()`.
-   Verify `bun run format:check`, `bun run lint`, `bun run type-check`,
    `bun run test`, and `bun run build`.
