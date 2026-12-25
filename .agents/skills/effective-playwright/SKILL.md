---
name: effective-playwright
description: >-
  Write reliable, isolated, maintainable end-to-end and browser integration
  tests with TypeScript Playwright (@playwright/test). Covers accessible
  locators, web-first assertions, composable fixtures, network/WebSocket
  control, and flake prevention. Use when writing, refactoring, or debugging
  Playwright tests.
---

# Effective Playwright Design

Write browser tests that verify **real user journeys**, rely on **accessible
user-facing locators** and **auto-retrying assertions**, and run **independently
in parallel** without flakes. Reserve Playwright for behavior that requires a
real browser; keep pure logic and exhaustive unit edge cases in Vitest.

## Core Principles

### 1. Test User Journeys, Not Unit Details

-   **Focus on real-browser guarantees:** Use Playwright for multi-step user
    flows, Vue Router navigation and reloads, authentication, responsive
    layouts, keyboard focus and native `<dialog>` behavior, and live
    WebSocket/worker integration.
-   **Avoid duplicating unit coverage:** Do not re-test pure calculation tables
    or component prop permutations that belong in Vitest.
-   **Structure long flows with `test.step()`:** Wrap logical phases of a
    multi-step journey in `await test.step("...", async () => { ... })` so
    reports and traces pinpoint failures immediately.

### 2. Use Accessible, User-Facing Locators

-   **Follow locator priority:** Prefer `getByRole()`, `getByLabel()`,
    `getByPlaceholder()`, and `getByText()` in that order. Good locators
    simultaneously verify semantic HTML and WCAG accessibility contracts.
-   **Compose and filter instead of indexing:** Narrow repeated elements with
    scoped container locators and `.filter({ hasText })` rather than `.nth()`,
    XPath, or CSS class/structure chains.
-   **Treat `getByTestId()` as a last resort:** Use `data-testid` only when no
    accessible role, label, or text can uniquely identify an element.

### 3. Rely on Web-First Auto-Retrying Assertions

-   **Always use async web-first assertions:** Write
    `await expect(locator).toBeVisible()`, `toHaveText()`, `toHaveURL()`, and
    `toHaveAccessibleName()` so Playwright retries until the UI settles.
-   **Never use arbitrary sleeps or snapshot booleans:** Avoid
    `page.waitForTimeout()` and non-retrying checks like
    `expect(await locator.isVisible()).toBe(true)`.
-   **Never wait for `networkidle` on realtime apps:** Persistent WebSockets,
    SSE streams, or background polling prevent `networkidle` from settling.
    Wait for a concrete, visible UI state instead:

```ts
import { expect, test } from "@playwright/test";

test("opens a heat and announces the active status", async ({ page }) => {
	await page.goto("/heats");

	const heatRow = page
		.getByRole("row")
		.filter({ hasText: "Heat 1" });
	await heatRow.getByRole("button", { name: "Open" }).click();

	await expect(page).toHaveURL(/\/heats\/\d+$/);
	await expect(
		page.getByRole("heading", { level: 1, name: "Heat 1" }),
	).toBeVisible();
	await expect(page.getByRole("status")).toContainText("Ready");
});
```

### 4. Enforce Strict Isolation and Composable Fixtures

-   **Keep every test independent:** Rely on Playwright's fresh
    `BrowserContext` per test so cookies, storage, and route state never leak.
    Create unique, parallel-safe data per test and avoid
    `test.describe.serial()` unless a workflow genuinely cannot be isolated.
-   **Share setup with `test.extend()`:** Build typed custom fixtures for
    authenticated sessions (`storageState`), seeded backend entities, or shared
    test helpers instead of mutable `beforeAll` globals.
-   **Keep Page Object Models thin:** When multiple specs share a complex page
    flow, encapsulate locators and user actions in a small POM class, but keep
    `expect(...)` assertions inside the test body so failures remain readable.

### 5. Control Network, Realtime, and Clock Boundaries Selectively

-   **Prefer the real app stack for critical paths:** Exercise the real Vite
    frontend and local backend for core journeys so transport, serialization,
    and routing bugs are caught end to end.
-   **Intercept only when needed:** Use `page.route()` and
    `page.routeWebSocket()` selectively to test error states, offline/slow
    networks, third-party APIs, or deterministic binary/protobuf payloads.
    Register routes before triggering the navigation or action.
-   **Control time deterministically:** Use `page.clock` (`install()`,
    `setFixedTime()`, `fastForward()`) for countdowns, timers, or date-sensitive
    UI instead of waiting on real wall-clock time.

### 6. Verify Accessibility, Resilience, and Diagnose Flakes

-   **Test keyboard and user-preference flows:** Exercise `Tab`, `Enter`,
    `Space`, and `Escape` (including focus return when closing `<dialog>`s),
    check responsive viewports, and test `page.emulateMedia()`
    (`reducedMotion`, `colorScheme`) on motion- or theme-sensitive views.
-   **Fix root causes of flakes:** Diagnose intermittent failures with
    Playwright traces (`trace: "on-first-retry"`), screenshots, and videos
    rather than masking races with sleeps or inflated timeouts.
-   **Keep specs strictly typed:** Use erasable TypeScript (`import type`, no
    `any`, explicit fixture types) so E2E specs pass type-checking and linting
    cleanly alongside application code.

## Anti-Patterns to Avoid

-   **Arbitrary sleeps (`page.waitForTimeout`) or `networkidle`:** Both create
    slow, race-prone tests—especially with live WebSockets or SPA transitions.
-   **Brittle CSS/XPath selectors or `.nth()` lookups:** Styling or markup
    refactors break tests that do not query by user-facing semantics.
-   **Non-retrying assertions:** Calling `await locator.textContent()` or
    `await locator.isVisible()` and passing the value to `expect()` skips
    Playwright's auto-wait and causes flakes.
-   **Cross-test state coupling:** Sharing records, browser tabs, or
    `test.describe.serial()` chains breaks parallel execution and hides
    setup bugs.
-   **Fat Page Object Models:** Hiding assertions or mirroring internal Vue
    component hierarchy inside POMs obscures test intent and increases churn.

## Test Checklist

Before finalizing new or updated Playwright tests, verify:

1.  Each spec tests a real-browser user journey that belongs in E2E rather than
    Vitest.
2.  All locators are user-facing (`getByRole`, `getByLabel`, `getByText`,
    `.filter()`) with no brittle CSS/XPath selectors or unnecessary `.nth()`.
3.  All checks use async web-first assertions with zero `page.waitForTimeout()`
    calls or `networkidle` waits.
4.  Tests are fully isolated, parallel-safe, and share setup via typed
    `test.extend()` fixtures rather than mutable shared state.
5.  Relevant keyboard/focus flows, error states, and strict TypeScript types
    are verified cleanly.
