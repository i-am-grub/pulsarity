# TypeScript Data Modeling Patterns

Concise, erasable idioms compatible with `frontend/tsconfig.app.json`
(`erasableSyntaxOnly`, `noUncheckedIndexedAccess`) and `strictTypeChecked`.

## 1. Immutable Records, Discriminated Unions, and `as const` Objects

```ts
export const ConnectionState = {
	DISCONNECTED: "disconnected",
	CONNECTING: "connecting",
	CONNECTED: "connected",
	RECONNECTING: "reconnecting",
} as const;

export type ConnectionState =
	(typeof ConnectionState)[keyof typeof ConnectionState];

export type AsyncState<T, E = string> =
	| { readonly status: "idle" }
	| { readonly status: "loading" }
	| { readonly status: "success"; readonly data: T }
	| { readonly status: "error"; readonly error: E };

export interface Entry {
	readonly id: string;
	readonly score: number;
	readonly active: boolean;
}

/**
 * Return active entries sorted from highest to lowest score without mutating
 * the input array.
 */
export function rankActiveEntries(
	entries: readonly Entry[],
): readonly Entry[] {
	return entries
		.filter((entry) => entry.active)
		.sort((a, b) => b.score - a.score);
}

export function bestScore(entries: readonly Entry[]): number | null {
	return rankActiveEntries(entries).at(0)?.score ?? null;
}
```

## 2. Boundary Type Guard, Exhaustive `never`, and `satisfies` Tables

```ts
export interface SavedPreferences {
	readonly theme: "system" | "light" | "dark";
	readonly compact: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
	return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isSavedPreferences(value: unknown): value is SavedPreferences {
	if (!isRecord(value)) {
		return false;
	}
	const validTheme =
		value.theme === "system" ||
		value.theme === "light" ||
		value.theme === "dark";
	return validTheme && typeof value.compact === "boolean";
}

export function assertNever(value: never): never {
	throw new Error(`Unhandled union member: ${String(value)}`);
}

export type Severity = "info" | "warning" | "error";

interface SeverityMeta {
	readonly ariaRole: "status" | "alert";
	readonly dismissible: boolean;
}

export const SEVERITY_META = {
	info: { ariaRole: "status", dismissible: true },
	warning: { ariaRole: "status", dismissible: true },
	error: { ariaRole: "alert", dismissible: false },
} as const satisfies Record<Severity, SeverityMeta>;
```

## 3. Declarative Transition Table & High-Signal TSDoc

```ts
export type JobPhase = "draft" | "running" | "paused" | "finished";

const ALLOWED_TRANSITIONS = {
	draft: new Set<JobPhase>(["running"]),
	running: new Set<JobPhase>(["paused", "finished"]),
	paused: new Set<JobPhase>(["running", "finished"]),
	finished: new Set<JobPhase>(),
} as const satisfies Record<JobPhase, ReadonlySet<JobPhase>>;

export function canTransition(from: JobPhase, to: JobPhase): boolean {
	return ALLOWED_TRANSITIONS[from].has(to);
}

/**
 * Clamp a retry delay to exponential backoff bounds.
 *
 * @param attempt - Zero-based retry attempt count.
 * @param baseDelayMs - Initial delay in milliseconds (must be positive).
 * @returns Bounded delay in milliseconds.
 * @throws {RangeError} When `attempt` is negative or `baseDelayMs <= 0`.
 */
export function computeBackoffMs(attempt: number, baseDelayMs: number): number {
	if (attempt < 0 || baseDelayMs <= 0) {
		throw new RangeError("Invalid backoff parameters");
	}
	return Math.min(baseDelayMs * 2 ** attempt, 30_000);
}
```
