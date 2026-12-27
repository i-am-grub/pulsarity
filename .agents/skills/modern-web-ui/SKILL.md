---
name: modern-web-ui
description: >-
  Build accessible, usable, maintainable web interfaces using semantic HTML,
  WCAG 2.2 AA accessibility practices, modern CSS (`light-dark()`, logical
  properties, Grid/Container Queries), and Baseline Widely Available browser
  APIs. Use when authoring or reviewing HTML templates, CSS styles, layouts,
  forms, modals, popovers, navigation, animations, or browser-facing UX.
---

# Modern Web UI

Design web interfaces that are **accessible by default**, **resilient once
deployed**, and built on **native browser primitives** rather than fragile
JavaScript reimplementations.

> [!IMPORTANT]
> **Browser Support Policy:** Default to **Baseline Widely Available** web
> platform features without polyfills. Gate Newly Available or Limited
> Availability features behind CSS `@supports` or type-safe runtime feature
> detection with graceful degradation.

## Core Principles

### 1. Semantic HTML & Native Interactive Primitives

-   **Use the right element:** `<button type="button">` for actions,
    `<a href>` for navigation, `<header>`/`<nav>`/`<main>`/`<aside>`/`<footer>`
    landmarks, and an unbroken heading hierarchy (`<h1>`–`<h6>`) without
    skipping levels for visual scale.
-   **Prefer native widgets:** Use `<dialog>` (`showModal()` for modals), the
    Popover API (`popover`, `popovertarget`, `popovertargetaction` for
    light-dismiss menus/panels, as in `HomeView.vue`), `<details>`/`<summary>`,
    and native `<form>` controls (`type`, `inputmode`, `autocomplete`,
    Constraint Validation) over custom `<div>` widgets.
-   **First Rule of ARIA:** Native semantics beat ARIA. Add ARIA only where
    no native element expresses the pattern (tabs, disclosure states,
    `aria-live` / `role="status"` / `role="alert"`).

### 2. Accessibility (WCAG 2.2 AA) by Default

-   **Full keyboard operability:** Every interactive control must be reachable
    via `Tab`, operable via `Enter`/`Space` (plus arrows for composite
    widgets), and show a visible `:focus-visible` indicator.
-   **Intentional focus & announcements:** Return focus to the trigger when
    closing dialogs/drawers, use `scroll-margin-top` with sticky headers, and
    keep live-region containers mounted (`role="status"` / `aria-live="polite"`
    for non-blocking updates, `role="alert"` sparingly for urgent errors).
-   **User preferences & contrast:** Honor `prefers-reduced-motion`,
    `prefers-color-scheme`, and `forced-colors`. Keep ≥4.5:1 text contrast
    (≥3:1 for large text and UI controls) and never convey state by color
    alone.

### 3. Modern CSS & Pulsarity Styling Conventions

-   **Theming & tokens:** Reuse `:root` design tokens in
    `frontend/src/style.css` (`--hue_0`, `--sat_0`, `--lum_*`, `--contrast_*`,
    `--ui-white`, `--ui-black`). `frontend/vite.config.ts` configures
    LightningCSS with `exclude: Features.LightDark`, so `color-scheme: light
    dark` with `light-dark(...)` is the repo's standard theming mechanism.
-   **Cascade layers caveat:** Unlayered rules always beat `@layer` rules
    regardless of specificity. Because `frontend/src/style.css` is currently
    unlayered, **do not wrap isolated component styles in `@layer`** until the
    base stylesheet is migrated to `@layer reset, tokens, base, components,
    utilities`.
-   **International-ready & fluid layouts:** Prefer logical properties
    (`inline-size`, `block-size`, `margin-block`, `padding-inline`,
    `inset-inline`), CSS Grid/Flexbox + `gap`, `@container` queries, `:has()`,
    `clamp()`, and dynamic viewport units (`min-block-size: 100dvh` over
    `100vh`). Keep selectors flat and avoid `!important` (except the narrow
    `prefers-reduced-motion` global animation reset).
-   **Simplicity threshold:** Avoid extra wrapper `<div>`s, custom utility
    layers, or JavaScript helpers when native HTML elements or a few lines of
    direct CSS solve the problem. When refactoring UI, delete obsolete markup,
    unused styles, and dead selectors rather than layering overrides on top.

### 4. Deployed Usability & Browser Platform APIs

-   **Real-world resilience:** Verify layouts at 200% zoom, narrow viewports,
    and long localized strings. Keep hit targets ≥24×24 CSS px (prefer 44×44
    CSS px for primary touch targets).
-   **Prevent CLS & unnecessary work:** Reserve media/async space with
    `aspect-ratio` or explicit dimensions; use `loading="lazy"`,
    `decoding="async"`, and `content-visibility: auto` +
    `contain-intrinsic-size` on long off-screen sections.
-   **Standard Web APIs:** Use cached `Intl.*` formatters (passing active
    `locale.value` from `useI18n()`), `ResizeObserver` /
    `IntersectionObserver` instead of scroll/resize polling, and
    `AbortSignal.timeout()` / `AbortController` for request cancellation. Gate
    Newly Available APIs (e.g., View Transitions) with `strictTypeChecked`-safe
    feature checks.

For concise HTML, CSS, and Web API examples, see
[Modern Web UI Patterns](./references/patterns.md).

## Guardrails & Verification

-   Never attach click handlers to `<div>`/`<span>`, strip focus outlines
    without replacement, lock containers to fixed pixel heights or `100vh`,
    poll `scroll`/`resize`, or hand-roll locale date/number formatting.
-   Verify semantic HTML, keyboard/focus behavior, 200% zoom, `light-dark()` /
    contrast, and `@supports` / runtime gates for non-Baseline features.
