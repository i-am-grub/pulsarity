---
name: modern-web-ui
description: >-
  Build accessible, usable, maintainable web interfaces using semantic HTML,
  WCAG 2.2 AA accessibility practices, modern CSS, and Baseline Widely
  Available browser APIs. Use when authoring or reviewing HTML templates, CSS
  styles, layouts, forms, modals, navigation, animations, or browser-facing UX.
---

# Modern Web UI

Design web interfaces that are **accessible by default**, **resilient once
deployed**, and built on **native browser capabilities** rather than fragile
JavaScript reimplementations.

> [!IMPORTANT]
> **Browser Support Policy:** Default to **Baseline Widely Available** web
> platform features without polyfills. Any Newly Available or Limited
> Availability feature must be gated behind CSS `@supports` or runtime feature
> detection with clean graceful degradation.

## Core Principles

### 1. Semantic HTML and Native Primitives First

-   **Use the right element:** Use `<button type="button">` for actions,
    `<a href>` for navigation, `<header>`, `<nav>`, `<main>`, `<aside>`, and
    `<footer>` for landmarks, and an unbroken heading hierarchy (`<h1>`–`<h6>`)
    without skipping levels for visual sizing.
-   **Leverage native widgets:** Prefer `<dialog>` (`showModal()`),
    `<details>` / `<summary>`, native `<form>` controls with `type`,
    `inputmode`, `autocomplete`, and Constraint Validation over custom `<div>`
    reimplementations.
-   **Follow the First Rule of ARIA:** Native HTML semantics always beat ARIA.
    Add ARIA attributes only when no native element expresses the pattern (such
    as tabs, disclosure states, or `aria-live` status announcements).

For detailed examples, see
[Semantic HTML and Accessibility](./references/semantic-html-and-a11y.md).

### 2. Accessibility (WCAG 2.2 AA) by Default

-   **Full keyboard operability:** Every interactive control must be reachable
    via `Tab`, operable with `Enter` / `Space` (and arrow keys for composite
    widgets), and display a clear `:focus-visible` indicator. Never remove
    focus outlines without providing a high-contrast replacement.
-   **Manage focus intentionally:** Return focus to the trigger when closing
    dialogs or drawers, and ensure programmatic focus targets remain visible
    (`scroll-margin-top` for sticky headers).
-   **Respect user preferences:** Honor `prefers-reduced-motion`,
    `prefers-color-scheme`, and `forced-colors` / `prefers-contrast`. Maintain
    at least 4.5:1 text contrast (3:1 for large text and UI controls) and never
    convey state through color alone.
-   **Announce dynamic changes:** Use `aria-live="polite"` (or `role="status"`)
    for non-blocking updates and `role="alert"` sparingly for urgent errors.

### 3. Modern CSS Architecture

-   **Structure the cascade:** Organize styles with CSS custom properties
    (design tokens) and `@layer` (`reset`, `tokens`, `base`, `components`,
    `utilities`) to eliminate specificity wars and `!important`.
-   **Write international-ready CSS:** Use CSS logical properties
    (`inline-size`, `block-size`, `margin-block`, `padding-inline`,
    `inset-inline`) instead of physical `left` / `right` / `top` / `bottom`
    so layouts adapt cleanly to RTL locales.
-   **Use modern layout primitives:** Build page and component layouts with CSS
    Grid, Flexbox, `gap`, container queries (`@container`), `:has()`, fluid
    sizing (`clamp()`), and dynamic viewport units (`dvh` / `svh`).
-   **Scope and style cleanly:** Avoid deep descendant selectors or styling on
    HTML structure alone; keep selectors flat, readable, and resilient to DOM
    changes.

For detailed examples, see
[Modern CSS Patterns](./references/modern-css.md).

### 4. Deployed Usability and Browser Platform APIs

-   **Design for real-world conditions:** Verify layouts hold up at 200% browser
    zoom, on narrow mobile screens, and with long localized strings. Keep
    interactive hit targets at least 24×24 CSS px (prefer 44×44 CSS px for
    primary touch targets).
-   **Protect perceived performance:** Reserve space for media and async
    content (`aspect-ratio`, explicit dimensions) to prevent Cumulative Layout
    Shift (CLS). Use native lazy loading (`loading="lazy"`),
    `decoding="async"`, and `content-visibility: auto` for long off-screen
    sections.
-   **Use standard browser APIs:** Prefer `Intl.*` for dates/numbers/lists,
    `ResizeObserver` and `IntersectionObserver` over scroll/resize polling, and
    `AbortSignal.timeout()` / `AbortController` for request cancellation. Gate
    progressive enhancements (such as View Transitions) behind feature checks.

For detailed examples, see
[Browser Platform and UX Patterns](./references/browser-platform-and-ux.md).

## Anti-Patterns to Avoid

-   **Clickable `<div>`s or `<span>`s:** Never attach click handlers to
    non-interactive elements when `<button>` or `<a>` applies.
-   **`outline: none` without replacement:** Breaks keyboard navigation.
-   **Color-only status indicators:** Always pair color with text, icons, or
    patterns.
-   **Fixed pixel layouts and `100vh` traps:** Avoid fixed heights that clip
    text at 200% zoom or `100vh` that overflows mobile browser chrome (use
    `min-block-size: 100dvh`).
-   **Polling layout or reinventing `Intl`:** Never poll `window.onscroll` /
    `onresize` or hand-roll locale date/number formatting.

## Design Checklist

Before finalizing UI templates or styles, verify:

1.  Are native semantic elements (`<button>`, `<a>`, `<dialog>`, `<label>`,
    landmarks) used with a valid heading hierarchy?
2.  Is the entire flow operable by keyboard with clear `:focus-visible` states,
    sufficient contrast, and `prefers-reduced-motion` support?
3.  Do styles use custom properties, logical properties, and modern layout
    primitives without `!important` hacks?
4.  Does the UI handle 200% zoom, narrow viewports, long localized labels, and
    clear hover/focus/active/disabled states without layout shift?
5.  Are all platform features Baseline Widely Available, or explicitly gated
    with `@supports` / feature detection and graceful fallbacks?
