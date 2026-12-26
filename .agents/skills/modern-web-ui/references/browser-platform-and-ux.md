# Browser Platform and UX Patterns

Patterns for deployed usability, runtime performance, and modern Web APIs under
the Baseline Widely Available policy.

## 1. Locale-Aware Formatting with `Intl`

Use the built-in `Intl` APIs instead of hand-rolled string formatting or heavy
formatting libraries. Pass the app's active locale (rather than `undefined`,
which falls back to the browser's default) whenever the app supports runtime
locale switching, and cache formatter instances keyed by locale when formatting
inside loops:

```ts
const numberFormatters = new Map<string, Intl.NumberFormat>();
const relativeFormatters = new Map<string, Intl.RelativeTimeFormat>();

function getNumberFormatter(locale: string): Intl.NumberFormat {
	let formatter = numberFormatters.get(locale);
	if (!formatter) {
		formatter = new Intl.NumberFormat(locale, {
			maximumFractionDigits: 2,
		});
		numberFormatters.set(locale, formatter);
	}
	return formatter;
}

function getRelativeFormatter(locale: string): Intl.RelativeTimeFormat {
	let formatter = relativeFormatters.get(locale);
	if (!formatter) {
		formatter = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
		relativeFormatters.set(locale, formatter);
	}
	return formatter;
}

export function formatMetric(value: number, locale: string): string {
	return getNumberFormatter(locale).format(value);
}

export function formatMinutesAgo(minutes: number, locale: string): string {
	return getRelativeFormatter(locale).format(-Math.round(minutes), "minute");
}
```

## 2. Preventing Layout Shift and Rendering Off-Screen Work Lazily

-   Always provide `width` and `height` (or CSS `aspect-ratio`) on images,
    videos, and chart containers so the browser reserves space before load.
-   Add `loading="lazy"` and `decoding="async"` to below-the-fold images.
-   Use `content-visibility: auto` paired with `contain-intrinsic-size` on long
    scrollable lists or documentation sections to skip off-screen layout cost:

```css
.heavy-section {
	content-visibility: auto;
	contain-intrinsic-size: auto 24rem;
}
```

## 3. Event-Driven Observers Over Polling

Use `ResizeObserver` and `IntersectionObserver` instead of attaching expensive
`scroll` or `resize` listeners, and always disconnect them on cleanup:

```ts
export function observeElementWidth(
	el: Element,
	onWidth: (width: number) => void,
): () => void {
	const observer = new ResizeObserver((entries) => {
		const entry = entries[0];
		if (entry) {
			onWidth(entry.contentRect.width);
		}
	});
	observer.observe(el);
	return () => observer.disconnect();
}
```

## 4. Timeout-Safe Network Requests

Combine `AbortController` with `AbortSignal.timeout()` (and `AbortSignal.any()`
where feature-detected) so requests never hang indefinitely on flaky networks:

```ts
export async function fetchWithTimeout(
	url: string,
	timeoutMs = 10_000,
): Promise<Response> {
	const signal =
		typeof AbortSignal.timeout === "function"
			? AbortSignal.timeout(timeoutMs)
			: undefined;
	return fetch(url, { signal });
}
```

## 5. Progressive Enhancement for Newly Available APIs

When adopting a Newly Available capability such as the View Transitions API,
feature-detect and fall back seamlessly to the immediate update:

```ts
export function runWithViewTransition(update: () => void): void {
	const prefersReducedMotion = window.matchMedia(
		"(prefers-reduced-motion: reduce)",
	).matches;

	if (
		!prefersReducedMotion &&
		"startViewTransition" in document &&
		typeof document.startViewTransition === "function"
	) {
		document.startViewTransition(update);
		return;
	}
	update();
}
```
