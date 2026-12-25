# Semantic HTML and Accessibility

Patterns for building WCAG 2.2 AA compliant interfaces using native HTML
primitives.

## 1. Landmarks, Skip Links, and Heading Hierarchy

Every page should provide clear landmarks and a keyboard-accessible skip link
so assistive technology users can jump directly to primary content:

```html
<a class="skip-link" href="#main-content">Skip to main content</a>

<header>
	<nav aria-label="Primary">
		<!-- Navigation links -->
	</nav>
</header>

<main id="main-content" tabindex="-1">
	<h1>Page Title</h1>
	<section aria-labelledby="section-overview">
		<h2 id="section-overview">Overview</h2>
	</section>
</main>
```

Keep one logical `<h1>` per page and never skip heading levels (`h1` to `h3`)
purely to achieve a smaller font size—use CSS classes for visual scale.

## 2. Native Modal Dialog (`<dialog>`)

Use `<dialog>` with `showModal()` for modal dialogs. The browser handles
top-layer stacking, Escape-to-close, `::backdrop`, and `inert` background
behavior:

```html
<dialog aria-labelledby="confirm-title" aria-describedby="confirm-desc">
	<h2 id="confirm-title">Delete item?</h2>
	<p id="confirm-desc">This action cannot be undone.</p>
	<form method="dialog">
		<button value="cancel">Cancel</button>
		<button value="confirm">Delete</button>
	</form>
</dialog>
```

When opening programmatically via `dialogEl.showModal()`, listen to the native
`close` event to inspect `dialogEl.returnValue` and ensure focus returns to the
triggering control.

## 3. Accessible Forms and Validation

-   Always pair inputs with an explicit `<label for="...">`. Never rely on
    `placeholder` as a label.
-   Use `type`, `inputmode`, and `autocomplete` attributes to improve mobile
    keyboards and password-manager / autofill usability.
-   Associate help text and error messages with `aria-describedby` and mark
    invalid inputs with `aria-invalid="true"`.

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

## 4. Accessible Icon-Only Buttons

Icon-only controls must expose an accessible name and hide decorative SVGs
from screen readers:

```html
<button type="button" aria-label="Close panel">
	<svg aria-hidden="true" focusable="false" viewBox="0 0 24 24">
		<!-- paths -->
	</svg>
</button>
```

## 5. Live Regions for Dynamic Status Updates

Keep the live-region container mounted in the DOM and update its text content
when status changes (such as "Saved" or "3 results found"):

```html
<p class="visually-hidden" role="status" aria-live="polite" aria-atomic="true">
	<!-- Updated dynamically -->
</p>
```
