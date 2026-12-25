# Data Modeling Patterns (Modern TypeScript)

Generic patterns for modeling domain data with erasable, immutable TypeScript
primitives.

## 1. Immutable Domain Records and Branded IDs

Prefer `readonly` properties and `readonly` collections by default. Use branded
types when multiple string or numeric identifiers could otherwise be swapped:

```ts
export type Brand<T, Name extends string> = T & { readonly __brand: Name };

export type SessionId = Brand<string, "SessionId">;
export type Milliseconds = Brand<number, "Milliseconds">;

export interface LapSample {
	readonly sessionId: SessionId;
	readonly lapNumber: number;
	readonly durationMs: Milliseconds;
	readonly splitTimesMs: readonly Milliseconds[];
}
```

## 2. Discriminated Unions Over Parallel Booleans

Replace combinations of nullable fields and booleans with a discriminated union
so TypeScript guarantees each branch only accesses valid fields:

```ts
export type AsyncState<T, E = string> =
	| { readonly status: "idle" }
	| { readonly status: "loading" }
	| { readonly status: "success"; readonly data: T }
	| { readonly status: "error"; readonly error: E };
```

Consumers narrow on `state.status` without defensive null checks on `data` or
`error`.

## 3. `as const` Objects Over TypeScript `enum`

Use `as const` objects with a derived union type. This compiles to a plain
object, works with `erasableSyntaxOnly`, and supports runtime iteration via
`Object.values`:

```ts
export const ConnectionState = {
	DISCONNECTED: "disconnected",
	CONNECTING: "connecting",
	CONNECTED: "connected",
	RECONNECTING: "reconnecting",
} as const;

export type ConnectionState =
	(typeof ConnectionState)[keyof typeof ConnectionState];
```

## 4. `ReadonlyMap` and `ReadonlySet` for Collections

Use `ReadonlyMap` and `ReadonlySet` when keys are dynamic or lookups happen
frequently. Unlike plain objects, `Map` avoids prototype-key collisions,
preserves insertion order, and exposes `.size` directly:

```ts
export interface RosterIndex {
	readonly byId: ReadonlyMap<string, Participant>;
	readonly activeIds: ReadonlySet<string>;
}

export function indexParticipants(
	items: readonly Participant[],
): RosterIndex {
	const byId = new Map<string, Participant>();
	const activeIds = new Set<string>();

	for (const item of items) {
		byId.set(item.id, item);
		if (item.active) {
			activeIds.add(item.id);
		}
	}

	return { byId, activeIds };
}
```

## 5. Separating Wire Shapes from Domain Models

Keep transport or generated wire shapes at the API boundary and map them into
clean, normalized domain models once:

```ts
export interface WireUser {
	id?: string | null;
	display_name?: string | null;
	created_at_ms?: number | null;
}

export interface User {
	readonly id: string;
	readonly displayName: string;
	readonly createdAt: Date;
}

export function toUser(wire: WireUser): User | null {
	if (!wire.id || !wire.display_name) {
		return null;
	}
	return {
		id: wire.id,
		displayName: wire.display_name.trim(),
		createdAt: new Date(wire.created_at_ms ?? 0),
	};
}
```
