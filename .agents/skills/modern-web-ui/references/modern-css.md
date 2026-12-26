# Modern CSS Patterns

Maintainable, international-ready CSS built on Baseline Widely Available
features.

## 1. Cascade Layers and Design Tokens

Declare explicit cascade layers once at the entry stylesheet so reset, token,
component, and utility rules never fight over specificity. Because unlayered
styles always override `@layer` styles regardless of specificity, only place
component rules inside `@layer` once the global reset and base rules are also
layered:

```css
@layer reset, tokens, base, components, utilities;

@layer tokens {
	:root {
		color-scheme: light dark;
		--space-2: 0.5rem;
		--space-4: 1rem;
		--radius-md: 0.5rem;
		--focus-ring: 2px solid currentColor;
	}
}
```

## 2. Logical Properties and Resilient Layouts

Use logical properties so spacing, borders, and sizing adapt automatically to
both LTR and RTL writing modes. Combine CSS Grid with `minmax()` and `clamp()`
for fluid, breakpoint-light layouts:

```css
.card-grid {
	display: grid;
	grid-template-columns: repeat(auto-fit, minmax(min(18rem, 100%), 1fr));
	gap: var(--space-4);
	padding-inline: var(--space-4);
	padding-block: var(--space-4);
}

.page-shell {
	min-block-size: 100dvh;
	display: grid;
	grid-template-rows: auto 1fr auto;
}
```

## 3. Container Queries for Reusable Components

Prefer `@container` over `@media` for component-level responsiveness so a
component adapts to its parent slot (sidebar vs. main canvas) regardless of
viewport width:

```css
.panel-wrapper {
	container-type: inline-size;
}

.panel {
	display: grid;
	gap: var(--space-2);
}

@container (inline-size >= 36rem) {
	.panel {
		grid-template-columns: 1fr auto;
		align-items: center;
	}
}
```

## 4. Focus Visibility, Reduced Motion, and Forced Colors

Always style `:focus-visible`, honor reduced-motion preferences, and avoid
relying solely on box-shadows that disappear in Windows High Contrast Mode
(`forced-colors`):

```css
:where(a, button, input, select, textarea, [tabindex]):focus-visible {
	outline: var(--focus-ring);
	outline-offset: 2px;
}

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
```

## 5. Progressive Enhancement with `@supports`

Gate Newly Available or Limited Availability CSS features behind `@supports` so
Baseline Widely Available browsers get a clean, functional fallback:

```css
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
