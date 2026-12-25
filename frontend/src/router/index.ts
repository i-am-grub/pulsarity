/**
 * Routes specific views to paths
 */

import { createWebHistory, createRouter } from "vue-router";

import { getPages } from "@/api/http";
import HomeView from "@/views/home/HomeView.vue";

const routes = [
	{
		path: "/",
		component: HomeView,
		children: [
			{
				path: "",
				component: () => import("@/views/home/HomeOverviewView.vue"),
			},
			{
				path: "current",
				component: () => import("@/views/home/HomeCurrentRaceView.vue"),
			},
			{
				path: "results",
				component: () => import("@/views/home/HomeResultsView.vue"),
			},
		],
	},
	{
		path: "/reset-password",
		component: () => import("@/views/PasswordResetView.vue"),
	},
	{
		path: "/admin",
		name: "admin",
		component: () => import("@/views/admin/AdminView.vue"),
		children: [
			{
				path: "admin_overview",
				name: "admin_overview",
				component: () => import("@/views/admin/AdminOverviewView.vue"),
				meta: { title: "Admin Overview" },
			},
			// {
			// 	path: "event",
			// 	name: "event_setup",
			// 	meta: { title: "Event Setup" },
			// 	children: [],
			// },
			{
				path: "plugins",
				name: "plugins",
				meta: { title: "Plugins" },
				component: () => import("@/views/admin/AdminPluginManagerView.vue"),
				children: [
					{
						path: "add",
						name: "add_plugin",
						meta: { title: "Add Plugin" },
						component: () => import("@/views/admin/AdminPluginAddView.vue"),
					},
				],
			},
			{
				path: "marshal",
				name: "marshal",
				meta: { title: "Marshal" },
				component: () => import("@/views/admin/AdminMarshalView.vue"),
			},
			{
				path: "results",
				name: "results",
				meta: { title: "Results" },
				component: () => import("@/views/admin/AdminResultsEditorView.vue"),
			},
			{
				path: "race",
				name: "race",
				meta: { title: "Race" },
				component: () => import("@/views/admin/AdminRunRaceView.vue"),
			},
			// {
			// 	path: "settings",
			// 	name: "settings",
			// 	meta: { title: "Settings" },
			// 	children: [],
			// },
		],
	},
	// Admin route fallback for dynamic admin pages
	{
		path: "/admin/:pathMatch(.*)*",
		redirect: "/admin",
	},
	// General default route fallback
	{
		path: "/:pathMatch(.*)*",
		redirect: "/",
	},
];

const router = createRouter({
	history: createWebHistory(),
	routes,
});

/**
 * Dynamically load routes from the server
 *
 * Logic for updating accessible routes after signing in/out
 * not currently implemented
 */
async function loadDynamicRoutes() {
	const pages = await getPages();

	pages.pages.forEach((val) => {
		if (
			val.name !== null &&
			val.name !== undefined &&
			val.parentName !== null &&
			val.parentName !== undefined
		) {
			router.addRoute(val.parentName, {
				path: val.name,
				name: val.name,
				meta: { title: val.name },
				component: () => import("@/views/BlankView.vue"),
			});
		}
	});
}

export { router, loadDynamicRoutes };
