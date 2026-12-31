<!-- Admin/RD base view -->

<script setup lang="ts">
	import RaceControl from "@/components/race/RaceControl.vue";
	import RaceClock from "@/components/race/RaceClock.vue";
	import RaceState from "@/components/race/RaceState.vue";

	import rhLogo from "@/assets/icons/RotorHazard_Logo.svg";
	import ElementTreeContainer from "@/components/elements/ElementTreeContainer.vue";
	import { computed } from "vue";
	import { useRoute } from "vue-router";
	import { DEFAULT_LOCALE, i18n } from "@/i18n";
	import { registeredRoutes } from "@/router";

	const route = useRoute();
	const currentElementKey = computed(() =>
		typeof route.name === "string" ? route.name : undefined,
	);

	interface AdminNavItem {
		readonly path: string;
		readonly title: string | undefined;
		readonly titleKey: string | undefined;
		readonly name: string;
	}

	function resolveNavTitle(item: AdminNavItem): string {
		if (
			item.titleKey &&
			(i18n.global.te(item.titleKey) ||
				i18n.global.te(item.titleKey, DEFAULT_LOCALE))
		) {
			return i18n.global.t(item.titleKey);
		}
		return item.title ?? item.name;
	}

	// Derive parent and child route data for admin navigation reactively
	const adminNav = computed(() => {
		const parentRoutes: AdminNavItem[] = [];
		const childRoutes = new Map<string, AdminNavItem[]>();

		for (const route of registeredRoutes.value) {
			const split = route.path.split("/");
			if (split.length < 3 || split[1] !== "admin") {
				continue;
			}

			// Skip wildcards
			const last = split[split.length - 1];
			if (last === undefined || last.endsWith("*")) {
				continue;
			}

			if (typeof route.name !== "string") {
				continue;
			}

			const item: AdminNavItem = {
				path: route.path,
				title: route.meta.title,
				titleKey: route.meta.titleKey,
				name: route.name,
			};

			// Register admin parent routes
			if (split.length === 3) {
				parentRoutes.push(item);
			} else if (split.length === 4) {
				const key = split[2];
				if (key === undefined) {
					continue;
				}
				const siblings = childRoutes.get(key);
				if (siblings) {
					siblings.push(item);
				} else {
					childRoutes.set(key, [item]);
				}
			}
		}

		return { parentRoutes, childRoutes };
	});
</script>

<template>
	<div class="temp-wrapper">
		<header>
			<RaceControl />
			<RaceClock />
			<RaceState />
		</header>
		<nav>
			<RouterLink to="/admin"
				><img :src="rhLogo" alt="RotorHazard Admin"
			/></RouterLink>
			<ul>
				<li v-for="item in adminNav.parentRoutes" :key="item.name">
					<RouterLink :to="item.path">{{ resolveNavTitle(item) }}</RouterLink>
					<ul v-if="adminNav.childRoutes.has(item.name)">
						<li
							v-for="sub_item in adminNav.childRoutes.get(item.name)"
							:key="sub_item.name"
						>
							<RouterLink :to="sub_item.path">{{
								resolveNavTitle(sub_item)
							}}</RouterLink>
						</li>
					</ul>
				</li>
			</ul>
			<RouterLink to="/">Public View</RouterLink>
		</nav>
		<main>
			<!-- Route view -->
			<RouterView />
			<!-- Tack on dynamic rendering to admin paths that do not own their own container -->
			<ElementTreeContainer
				v-if="!route.meta.ownsElementTrees"
				:element-key="currentElementKey"
			/>
		</main>
	</div>
</template>

<style scoped>
	.temp-wrapper {
		display: grid;
		grid-template-areas:
			"nav header"
			"nav main";
		grid-template-columns: 16em 1fr;
		grid-template-rows: auto 1fr;
		min-height: 100vh;
	}

	header {
		grid-area: header;
		display: flex;
		gap: 1rem;
		padding: 0.25rem 0.5rem;
	}

	.race-state {
		margin-inline-start: auto;
	}

	.race-clock {
		order: 10;
		flex-basis: 10rem;
		font-size: 2rem;
	}

	nav {
		grid-area: nav;
		border-inline-end: solid thin
			light-dark(
				hsl(var(--hue_0), var(--sat_0), var(--lum_0_high)),
				hsl(var(--hue_0), var(--sat_0), var(--lum_0_low))
			);
		display: flex;
		flex-direction: column;
	}

	nav > a:first-child {
		padding: 0.5rem 1rem;
		display: block;
	}

	nav ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	nav > ul > li {
		list-style: none;
		padding: 0;
	}

	nav > ul > li + li {
		margin-top: 1rem;
	}

	nav a {
		display: block;
		padding: 0.5rem;
		text-decoration: none;
		font-weight: 600;
		color: light-dark(var(--ui-black), var(--ui-white));
		transition:
			background-color 0.2s,
			color 0.2s;
	}

	nav a:hover {
		background: light-dark(
			hsla(var(--hue_0), var(--sat_0), var(--lum_0_high), 15%),
			hsla(var(--hue_0), var(--sat_0), var(--lum_0_low), 40%)
		);
	}

	nav ul a.router-link-active {
		background: light-dark(
			hsl(var(--hue_0), var(--sat_0), var(--lum_0_high)),
			hsl(var(--hue_0), var(--sat_0), var(--lum_0_low))
		);
		color: light-dark(var(--contrast_0_high), var(--contrast_0_low));
	}

	nav > ul > li > ul > li a {
		font-weight: 300;
		margin-inline-start: 1rem;
	}

	nav ul a.router-link-exact-active,
	nav ul > li > ul > li a.router-link-active {
		background: light-dark(
			hsl(var(--hue_0), var(--sat_0), var(--lum_0_low)),
			hsl(var(--hue_0), var(--sat_0), var(--lum_0_high))
		);
		color: light-dark(var(--contrast_0_low), var(--contrast_0_high));
	}

	nav > :last-child {
		margin-block-start: auto;
		display: block;
		padding: 0.5rem;
	}

	main {
		grid-area: main;
		padding: 1rem;
	}
</style>
