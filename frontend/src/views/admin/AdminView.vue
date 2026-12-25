<!-- Admin/RD base view -->

<script setup lang="ts">
	import RaceControl from "@/components/race/RaceControl.vue";
	import RaceClock from "@/components/race/RaceClock.vue";
	import RaceState from "@/components/race/RaceState.vue";

	import rhLogo from "@/assets/icons/RotorHazard_Logo.svg";
	import ElementTreeContainer from "@/components/elements/ElementTreeContainer.vue";
	import { router } from "@/router";
	import { reactive } from "vue";

	interface RouteData {
		path: string;
		title: string | undefined | null;
		name: string;
	}

	const parentRoutes = reactive<RouteData[]>([]);
	const childRoutes = reactive(new Map<string, RouteData[]>());

	// Populate parent and child route data for admin navigation
	router.getRoutes().forEach((r) => {
		const split = r.path.split("/");
		const len = split.length;
		if (len < 3) return;

		// Skip wildcards
		const last = split[len - 1];
		if (last === undefined || last.endsWith("*")) return;

		// Skip non-admin routes
		if (split[1] !== "admin") return;

		// Register admin parent routes
		if (split.length === 3) {
			parentRoutes.push({
				path: r.path,
				title: r.meta.title as string | undefined,
				name: r.name as string,
			});
		}

		// Register admin child routes
		if (split.length === 4) {
			const key = split[2];
			if (key === undefined) return;

			// Create a mapping for the parent if it doesn't exist
			if (!childRoutes.has(key)) {
				childRoutes.set(key, []);
			}

			// Map the child under the parent
			childRoutes.get(key)?.push({
				path: r.path,
				title: r.meta.title as string | undefined,
				name: r.name as string,
			});
		}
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
				<li v-for="item in parentRoutes" :key="item.name">
					<RouterLink :to="item.path">{{ item.title || item.name }}</RouterLink>
					<ul v-if="childRoutes.has(item.name)">
						<li
							v-for="sub_item in childRoutes.get(item.name)"
							:key="sub_item.name"
						>
							<RouterLink :to="sub_item.path">{{
								sub_item.title || sub_item.name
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
			<!-- Tack on dynamic rendering to every admin path -->
			<ElementTreeContainer :element-key="$route.name as string" />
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
