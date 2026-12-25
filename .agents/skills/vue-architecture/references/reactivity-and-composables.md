# Reactivity and Composables

Keep reactive graphs minimal, explicit, and leak-free.

## 1. Prefer `computed` Over `watch`

Derive filtered, sorted, or formatted views with `computed()`. Never copy one
ref into another via `watch`:

```ts
import { computed, shallowRef } from "vue";

interface Item {
	readonly id: string;
	readonly name: string;
	readonly archived: boolean;
}

const items = shallowRef<readonly Item[]>([]);
const query = shallowRef("");

// Good: pure derived value, automatically cached and synchronous.
const visibleItems = computed(() => {
	const needle = query.value.trim().toLowerCase();
	return items.value.filter(
		(item) =>
			!item.archived &&
			(needle === "" || item.name.toLowerCase().includes(needle)),
	);
});
```

## 2. `shallowRef` for Large or Immutable Payloads

Vue's `ref()` recursively wraps nested objects in reactive proxies. For large
datasets, time-series arrays, or immutable domain records that are replaced as
a whole, use `shallowRef()` to avoid proxy overhead:

```ts
import { shallowRef } from "vue";

const records = shallowRef<readonly RecordRow[]>([]);

function replaceRecords(next: readonly RecordRow[]): void {
	records.value = next;
}
```

## 3. Cancellable Async Watchers with `onWatcherCleanup`

Always cancel superseded requests when a watched dependency changes or the
component unmounts. Vue 3.5+ provides `onWatcherCleanup()` directly inside
watchers:

```ts
import { onWatcherCleanup, shallowRef, toValue, watch } from "vue";
import type { MaybeRefOrGetter, ShallowRef } from "vue";

export type LoadState<T> =
	| { readonly status: "loading" }
	| { readonly status: "success"; readonly data: T }
	| { readonly status: "error"; readonly message: string };

export function useFetchResource<T>(
	url: MaybeRefOrGetter<string>,
	parse: (raw: unknown) => T,
): { readonly state: Readonly<ShallowRef<LoadState<T>>> } {
	const state = shallowRef<LoadState<T>>({ status: "loading" });

	watch(
		() => toValue(url),
		async (resolvedUrl) => {
			const controller = new AbortController();
			onWatcherCleanup(() => controller.abort());

			state.value = { status: "loading" };
			try {
				const res = await fetch(resolvedUrl, {
					signal: controller.signal,
				});
				if (!res.ok) {
					throw new Error(`HTTP ${res.status}`);
				}
				const json: unknown = await res.json();
				state.value = { status: "success", data: parse(json) };
			} catch (err) {
				if (controller.signal.aborted) {
					return;
				}
				state.value = {
					status: "error",
					message: err instanceof Error ? err.message : "Request failed",
				};
			}
		},
		{ immediate: true },
	);

	return { state };
}
```

## 4. Cleanup in Non-Component Scopes

When a composable registers event listeners, observers, or intervals, clean
them up with `onScopeDispose()` rather than only `onUnmounted()` so the
composable also works safely inside Pinia stores and `effectScope()`:

```ts
import { onScopeDispose, shallowRef } from "vue";

export function useMediaQuery(query: string) {
	const mql = window.matchMedia(query);
	const matches = shallowRef(mql.matches);

	const onChange = (event: MediaQueryListEvent): void => {
		matches.value = event.matches;
	};

	mql.addEventListener("change", onChange);
	onScopeDispose(() => mql.removeEventListener("change", onChange));

	return { matches };
}
```
