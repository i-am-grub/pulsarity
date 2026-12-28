# Vue Architecture Patterns (Vue 3.5+ / Pulsarity)

Pulsarity-aligned SFC, store, composable, routing, and localization idioms.

## 1. Typed Props, `defineModel`, `useId`, and Sanitized Markdown

```vue
<script setup lang="ts">
import { useId } from "vue";

interface Props {
	label: string;
	hint?: string;
	required?: boolean;
}

const { label, hint = "", required } = defineProps<Props>();
const model = defineModel<string>({ required: true });

const inputId = useId();
const hintId = useId();
</script>

<template>
	<div class="field">
		<label :for="inputId">{{ label }}</label>
		<input
			:id="inputId"
			v-model="model"
			:required="required"
			:aria-describedby="hint ? hintId : undefined"
		/>
		<p v-if="hint" :id="hintId" class="field__hint">{{ hint }}</p>
	</div>
</template>
```

Always enable `sanitize` on `@crazydos/vue-markdown` (`sanitize` defaults to
`false` while `allowDangerousHtml` defaults to `true`):

```vue
<script setup lang="ts">
import { VueMarkdown } from "@crazydos/vue-markdown";

const { source } = defineProps<{
	source: string;
}>();
</script>

<template>
	<div class="prose">
		<VueMarkdown :markdown="source" sanitize />
	</div>
</template>
```

## 2. Domain-Only Pinia Setup Store + `useAsyncAction`

Stores hold domain state (`shallowRef` or `shallowReactive(new Map())` exposed
as `ReadonlyMap`), delegate decoding to `@/api/http`, ignore `AbortError`, and
expose `clear()`. Components wrap store actions with `useAsyncAction()` for
local `isLoading` and `errorMessage` state:

```ts
import { defineStore } from "pinia";
import { shallowReactive } from "vue";
import { isAbortError } from "@/composables/useAsyncAction";
import type { HttpRequestOptions } from "@/api/http";

export interface PilotSummary {
	readonly id: number;
	readonly callsign: string;
}

export const usePilotStore = defineStore("pilots", () => {
	const pilotsState = shallowReactive(new Map<number, PilotSummary>());
	const pilots: ReadonlyMap<number, PilotSummary> = pilotsState;

	async function load(
		fetchPilots: (
			options?: HttpRequestOptions,
		) => Promise<readonly PilotSummary[]>,
		options?: HttpRequestOptions,
	): Promise<void> {
		try {
			const records = await fetchPilots(options);
			pilotsState.clear();
			for (const pilot of records) {
				pilotsState.set(pilot.id, pilot);
			}
		} catch (error) {
			if (isAbortError(error)) {
				return;
			}
			throw error;
		}
	}

	function clear(): void {
		pilotsState.clear();
	}

	return { pilots, load, clear };
});
```

At call sites, destructure store state with `storeToRefs(store)` and actions
directly; wrap interactive calls with `useAsyncAction(() => store.load(...))`.

## 3. Cancellable Watchers & Non-Component Cleanup

Use `onWatcherCleanup()` inside watchers and `onScopeDispose()` for listeners
or observers so composables also work inside Pinia stores and `effectScope()`:

```ts
import {
	onScopeDispose,
	onWatcherCleanup,
	shallowRef,
	toValue,
	watch,
	type MaybeRefOrGetter,
	type ShallowRef,
} from "vue";

export function useMediaQuery(query: string): {
	readonly matches: Readonly<ShallowRef<boolean>>;
} {
	const mql = window.matchMedia(query);
	const matches = shallowRef(mql.matches);
	const onChange = (event: MediaQueryListEvent): void => {
		matches.value = event.matches;
	};
	mql.addEventListener("change", onChange);
	onScopeDispose(() => {
		mql.removeEventListener("change", onChange);
	});
	return { matches };
}

export function useWatchedLoad(
	id: MaybeRefOrGetter<number>,
	load: (targetId: number, signal: AbortSignal) => Promise<void>,
): void {
	watch(
		() => toValue(id),
		async (resolvedId) => {
			const controller = new AbortController();
			onWatcherCleanup(() => {
				controller.abort();
			});
			await load(resolvedId, controller.signal);
		},
		{ immediate: true },
	);
}
```

## 4. Vue Router 5 & Pulsarity Localization Keys

```ts
import "vue-router";
import type { RouteRecordRaw } from "vue-router";

declare module "vue-router" {
	interface RouteMeta {
		readonly titleKey?: string;
		readonly title?: string;
		readonly requiresAuth?: boolean;
	}
}

export const routes: readonly RouteRecordRaw[] = [
	{
		path: "/heats/:heatId",
		name: "heat-detail",
		component: () => import("@/views/home/HomeCurrentRaceView.vue"),
		props: true,
		meta: { titleKey: "messages.current_race" },
	},
];
```

In templates, use `useI18n()` with the `messages.*` / `pluralization.*` keys
from `localization/src/pulsarity_localization/locals/en-us.json`:

```vue
<script setup lang="ts">
import { useI18n } from "vue-i18n";

const { t } = useI18n();
const { pilotCount } = defineProps<{ pilotCount: number }>();
</script>

<template>
	<section :aria-label="t('messages.registered_pilots')">
		<p>{{ t("pluralization.pilot", { n: pilotCount }, pilotCount) }}</p>
	</section>
</template>
```
