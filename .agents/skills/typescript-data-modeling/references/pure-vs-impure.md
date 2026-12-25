# Pure vs. Impure Function Design

Separate stateless calculations from reactive state, DOM access, and network
I/O.

## 1. Pure Functions Over `readonly` Inputs

Pure functions take immutable inputs and return new values. They never mutate
arguments, read ambient clock/DOM state, or trigger side effects:

```ts
export interface Entry {
	readonly id: string;
	readonly score: number;
	readonly active: boolean;
}

/**
 * Return active entries sorted from highest to lowest score.
 */
export function rankActiveEntries(
	entries: readonly Entry[],
): readonly Entry[] {
	return entries
		.filter((entry) => entry.active)
		.toSorted((a, b) => b.score - a.score);
}
```

Notice `toSorted` instead of `sort`: `sort` mutates the array in place, which
breaks `readonly` guarantees and causes subtle reactivity bugs when passed
store-owned arrays.

## 2. Inject Non-Deterministic Dependencies

When logic depends on the current time, randomness, or locale, pass those
values as explicit parameters (with sensible defaults at the edge) instead of
reading globals inside deep helpers:

```ts
export function isExpired(
	expiresAtMs: number,
	nowMs: number,
): boolean {
	return nowMs >= expiresAtMs;
}
```

## 3. Safe Indexed Access

With `noUncheckedIndexedAccess`, indexing an array or record yields
`T | undefined`. Handle absence explicitly instead of asserting `!`:

```ts
export function bestScore(entries: readonly Entry[]): number | null {
	const leader = rankActiveEntries(entries).at(0);
	return leader ? leader.score : null;
}
```

## 4. Keep Stateful Controllers Thin

When a module genuinely owns mutable state (for example, a cache, WebSocket
manager, or Pinia store), delegate all calculation and transition rules to pure
functions:

```ts
export interface Pagination {
	readonly page: number;
	readonly pageSize: number;
	readonly totalItems: number;
}

export function clampPage(pagination: Pagination, nextPage: number): number {
	const maxPage = Math.max(
		1,
		Math.ceil(pagination.totalItems / pagination.pageSize),
	);
	return Math.min(Math.max(1, nextPage), maxPage);
}
```

The stateful store or composable simply calls `clampPage` and assigns the
result, keeping edge-case logic isolated and easy to test.
