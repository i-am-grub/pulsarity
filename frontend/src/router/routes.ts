/**
 * Static route definitions and Vue Router `RouteMeta` module augmentation.
 */

import type { RouteRecordRaw } from "vue-router";
import HomeView from "@/views/home/HomeView.vue";

declare module "vue-router" {
	interface RouteMeta {
		/** Fallback display title when no localization key is defined. */
		readonly title?: string;
		/** Vue I18n message key for the localized page title. */
		readonly titleKey?: string;
		/** Whether navigating to this route requires an authenticated session. */
		readonly requiresAuth?: boolean;
		/** Marks routes registered dynamically from `/api/ui-pages`. */
		readonly isDynamic?: boolean;
		/** When true, the route view renders its own ElementTreeContainer. */
		readonly ownsElementTrees?: boolean;
	}
}

export const routes: readonly RouteRecordRaw[] = [
	{
		path: "/",
		component: HomeView,
		children: [
			{
				path: "",
				name: "home_overview",
				meta: { titleKey: "messages.overview" },
				component: () => import("@/views/home/HomeOverviewView.vue"),
			},
			{
				path: "current",
				name: "home_current_race",
				meta: { titleKey: "messages.current_race" },
				component: () => import("@/views/home/HomeCurrentRaceView.vue"),
			},
			{
				path: "results",
				name: "home_results",
				meta: { titleKey: "messages.results" },
				component: () => import("@/views/home/HomeResultsView.vue"),
			},
		],
	},
	{
		path: "/reset-password",
		name: "password_reset",
		meta: { title: "Reset Password" },
		component: () => import("@/views/PasswordResetView.vue"),
	},
	{
		path: "/admin",
		name: "admin",
		meta: { title: "Admin", requiresAuth: true },
		component: () => import("@/views/admin/AdminView.vue"),
		children: [
			{
				path: "admin_overview",
				name: "admin_overview",
				meta: { title: "Admin Overview" },
				component: () => import("@/views/admin/AdminOverviewView.vue"),
			},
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
			{
				path: "timers",
				name: "timers",
				meta: { title: "Timers", ownsElementTrees: true },
				component: () => import("@/views/admin/AdminTimerSettingsView.vue"),
			},
			{
				path: "event-setup",
				name: "event_setup",
				meta: { title: "Event Setup" },
				component: () => import("@/views/admin/AdminEventSetupView.vue"),
			},
		],
	},
	// Admin route fallback for unknown or unavailable admin pages
	{
		path: "/admin/:pathMatch(.*)*",
		name: "admin_fallback",
		redirect: "/admin",
	},
	// General default route fallback
	{
		path: "/:pathMatch(.*)*",
		name: "not_found_fallback",
		redirect: "/",
	},
];
