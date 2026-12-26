# Ecosystem and State Patterns (Pinia, Vue Router, Vue I18n)

Modern conventions for state management, routing, and internationalization.

## 1. Pinia Setup Stores and On-Demand Lifecycle

Use Pinia setup stores (`defineStore("id", () => { ... })`) for full TypeScript
inference and composability. Keep stores focused, delegate transformations to
pure `.ts` helpers, and provide an explicit `clear()` / unload action for
data that should not stay resident in memory:

```ts
import { defineStore } from "pinia";
import { computed, shallowRef } from "vue";

export interface SessionSummary {
	readonly id: string;
	readonly title: string;
}

export const useSessionStore = defineStore("session", () => {
	const items = shallowRef<readonly SessionSummary[]>([]);
	const isLoading = shallowRef(false);

	const count = computed(() => items.value.length);

	async function load(signal?: AbortSignal): Promise<void> {
		isLoading.value = true;
		try {
			const res = await fetch("/api/sessions", { signal });
			if (!res.ok) {
				throw new Error(`HTTP ${res.status}`);
			}
			items.value = (await res.json()) as readonly SessionSummary[];
		} finally {
			isLoading.value = false;
		}
	}

	function clear(): void {
		items.value = [];
	}

	return { items, isLoading, count, load, clear };
});
```

At call sites, always preserve reactivity with `storeToRefs()` for state and
getters while destructuring actions directly:

```ts
import { storeToRefs } from "pinia";
import { useSessionStore } from "@/stores/session";

const store = useSessionStore();
const { items, isLoading, count } = storeToRefs(store);
const { load, clear } = store;
```

## 2. Vue Router: Lazy Views, Props Decoupling, and Typed Meta

-   Lazy-load route components so initial bundles stay small.
-   Enable `props: true` (or a prop mapper) so page components receive typed
    props instead of coupling directly to `useRoute()`.
-   Augment `vue-router`'s `RouteMeta` interface for type-safe auth, titles,
    and layout flags.
-   Use return-based navigation guards (never legacy `next()`).

```ts
import "vue-router";
import type { RouteRecordRaw } from "vue-router";

declare module "vue-router" {
	interface RouteMeta {
		readonly titleKey: string;
		readonly requiresAuth?: boolean;
	}
}

export const routes: readonly RouteRecordRaw[] = [
	{
		path: "/sessions/:sessionId",
		name: "session-detail",
		component: () => import("@/views/SessionDetailView.vue"),
		props: true,
		meta: { titleKey: "routes.sessionDetail", requiresAuth: true },
	},
];
```

```ts
router.beforeEach((to) => {
	if (to.meta.requiresAuth && !isAuthenticated()) {
		return { name: "login", query: { redirect: to.fullPath } };
	}
	return true;
});
```

Update `document.title` in `router.afterEach` using localized titles, and
configure `scrollBehavior` to restore saved positions or scroll to hash
targets cleanly.

## 3. Vue I18n: Composition API and `Intl` Formatting

Always configure `vue-i18n` in Composition API mode (`legacy: false`) and use
`useI18n()` inside `<script setup>`:

```vue
<script setup lang="ts">
import { useI18n } from "vue-i18n";

const { t, n, d } = useI18n();

const { count, updatedAt } = defineProps<{
	count: number;
	updatedAt: Date;
}>();
</script>

<template>
	<section :aria-label="t('sessions.summaryRegion')">
		<p>{{ t("sessions.resultCount", { count }, count) }}</p>
		<p>{{ t("sessions.updatedAt", { date: d(updatedAt, "short") }) }}</p>
		<p>{{ t("sessions.totalFormatted", { total: n(count) }) }}</p>
	</section>
</template>
```

Key localization rules:

-   Never concatenate translated fragments (`t('a') + ' ' + t('b')`); word
    order differs across languages—use named placeholders in one message key.
-   Use ICU / Vue I18n pluralization rules instead of `count === 1 ? ... : ...`
    in templates.
-   Prefer `d()` and `n()` from `useI18n()` for dates and numbers in
    components. For `Intl` APIs that Vue I18n does not wrap (such as
    `Intl.RelativeTimeFormat`, `Intl.ListFormat`, or `Intl.Collator`), pass
    `locale.value` from `useI18n()` instead of `undefined` so formatting tracks
    runtime locale switches.
-   Localize non-visual strings too: `aria-label`, `title`, `placeholder`,
    page titles, and status announcements.
