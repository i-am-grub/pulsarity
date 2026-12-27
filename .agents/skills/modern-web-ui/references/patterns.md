# Modern Web UI Patterns

Concise HTML, CSS, and Web API patterns aligned with WCAG 2.2 AA, Baseline
Widely Available support, and TypeScript 6 `strictTypeChecked`.

## 1. Landmarks, Native Dialog/Popover, Accessible Forms, and Icons

```html
<a class="skip-link" href="#main-content">Skip to main content</a>

<header>
	<nav aria-label="Primary">...</nav>
	<button type="button" popovertarget="system-menu" aria-label="System menu">
		<svg aria-hidden="true" focusable="false" viewBox="0 0 24 24">...</svg>
	</button>
</header>

<main id="main-content" tabindex="-1">
	<h1>Page Title</h1>
</main>

<!-- Light-dismiss popover panel -->
<dialog id="system-menu" popover>
	<button
		type="button"
		popovertarget="system-menu"
		popovertargetaction="hide"
	>
		Close
	</button>
</dialog>

<!-- Blocking modal dialog (open via dialogEl.showModal()) -->
<dialog aria-labelledby="confirm-title" aria-describedby="confirm-desc">
	<h2 id="confirm-title">Delete item?</h2>
	<p id="confirm-desc">This action cannot be undone.</p>
	<form method="dialog">
		<button value="cancel">Cancel</button>
		<button value="confirm">Delete</button>
	</form>
</dialog>
```

Pair every input with `<label for>`, `autocomplete`, and error association:

```html
<div class="field">
	<label for="email">Email address</label>
	<input
		id="email"
		name="email"
		type="email"
		autocomplete="email"
		required
		aria-describedby="email-error"
		aria-invalid="true"
	/>
	<p id="email-error" role="alert">Enter a valid email address.</p>
</div>
```

## 2. Logical Properties, Container Queries, Focus, and `@supports`

```css
.card-grid {
	display: grid;
	grid-template-columns: repeat(auto-fit, minmax(min(18rem, 100%), 1fr));
	gap: 1rem;
	padding-inline: 1rem;
	padding-block: 1rem;
}

.panel-wrapper {
	container-type: inline-size;
}

@container (inline-size >= 36rem) {
	.panel {
		grid-template-columns: 1fr auto;
		align-items: center;
	}
}

:where(a, button, input, select, textarea, [tabindex]):focus-visible {
	outline: 2px solid currentColor;
	outline-offset: 2px;
}

/* Narrow valid exception to avoiding !important */
@media (prefers-reduced-motion: reduce) {
	*,
	*::before,
	*::after {
		animation-duration: 0.01ms !important;
		animation-iteration-count: 1 !important;
		transition-duration: 0.01ms !important;
		scroll-behavior: auto !important;
	}
}

@media (forced-colors: active) {
	.card {
		border: 1px solid CanvasText;
	}
}

.auto-textarea {
	min-block-size: 5rem;
	resize: vertical;
}

@supports (field-sizing: content) {
	.auto-textarea {
		field-sizing: content;
		max-block-size: 16rem;
	}
}
```

## 3. Cached `Intl`, `AbortSignal.timeout()`, and Progressive Enhancement

Pass the app's active `locale` (not `undefined`) and cache formatter instances:

```ts
const numberFormatters = new Map<string, Intl.NumberFormat>();

export function formatMetric(value: number, locale: string): string {
	let formatter = numberFormatters.get(locale);
	if (!formatter) {
		formatter = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 });
		numberFormatters.set(locale, formatter);
	}
	return formatter.format(value);
}

export async function fetchWithTimeout(
	url: string,
	timeoutMs = 10_000,
): Promise<Response> {
	return fetch(url, { signal: AbortSignal.timeout(timeoutMs) });
}

interface ViewTransitionDocument {
	readonly startViewTransition?: (update: () => void) => unknown;
}

export function runWithViewTransition(update: () => void): void {
	const prefersReducedMotion = window.matchMedia(
		"(prefers-reduced-motion: reduce)",
	).matches;
	const doc: ViewTransitionDocument = document;

	if (
		!prefersReducedMotion &&
		typeof doc.startViewTransition === "function"
	) {
		doc.startViewTransition(update);
		return;
	}
	update();
}
```
