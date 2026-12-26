/**
 * Application router instance and public router module exports.
 */

import { createRouter, createWebHistory } from "vue-router";
import { createDynamicRouteManager } from "./dynamicRoutes";
import { createRouterGuards } from "./guards";
import { routes } from "./routes";

const router = createRouter({
	history: createWebHistory(),
	routes,
});

const dynamicRoutes = createDynamicRouteManager(router);
const { initializeRouter, setupRouter } = createRouterGuards(
	router,
	dynamicRoutes,
);

const { clearDynamicRoutes, loadDynamicRoutes, registeredRoutes } =
	dynamicRoutes;

export {
	clearDynamicRoutes,
	initializeRouter,
	loadDynamicRoutes,
	registeredRoutes,
	router,
	setupRouter,
};
