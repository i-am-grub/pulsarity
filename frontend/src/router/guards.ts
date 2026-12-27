/**
 * Navigation guards, initial router bootstrap, document title synchronization,
 * and auth-driven dynamic route lifecycle hooks.
 */

import { watch } from "vue";
import type { RouteLocationNormalizedLoaded, Router } from "vue-router";
import { i18n as defaultI18n } from "@/i18n";
import { useAuthenticationStore } from "@/stores/auth";
import type { DynamicRouteManager } from "./dynamicRoutes";

const DEFAULT_DOCUMENT_TITLE = "Pulsarity";

/**
 * Minimal Vue I18n surface required for route title resolution and reactivity.
 */
export interface RouterI18n {
	readonly global: {
		readonly locale: { readonly value: string };
		readonly te: (key: string) => boolean;
		readonly t: (key: string) => string;
		readonly getLocaleMessage: (locale: string) => unknown;
	};
}

/**
 * Optional dependencies for {@link createRouterGuards}.
 */
export interface RouterGuardOptions {
	readonly i18n?: RouterI18n;
}

/**
 * Router initialization and guard registration helpers.
 */
export interface RouterGuards {
	/**
	 * Perform one-time authentication check and initial dynamic route loading.
	 * Safe to call multiple times; concurrent callers share the same promise.
	 */
	readonly initializeRouter: () => Promise<void>;
	/**
	 * Register navigation guards, document title synchronization, and
	 * auth-driven dynamic route updates. Must be called once after Pinia is
	 * installed.
	 */
	readonly setupRouter: () => void;
}

/**
 * Resolve the display title for a matched route using `titleKey` (when
 * available in the active localization pack) or falling back to `title`.
 */
export function resolveRouteTitle(
	route: RouteLocationNormalizedLoaded,
	i18nInstance: RouterI18n = defaultI18n,
): string {
	for (let i = route.matched.length - 1; i >= 0; i -= 1) {
		const meta = route.matched[i]?.meta;
		if (meta?.titleKey && i18nInstance.global.te(meta.titleKey)) {
			return i18nInstance.global.t(meta.titleKey);
		}
		if (meta?.title) {
			return meta.title;
		}
	}
	return DEFAULT_DOCUMENT_TITLE;
}

/**
 * Create navigation guard and bootstrap helpers bound to the given router and
 * dynamic route manager.
 */
export function createRouterGuards(
	router: Router,
	dynamicRoutes: DynamicRouteManager,
	options: RouterGuardOptions = {},
): RouterGuards {
	const i18nInstance = options.i18n ?? defaultI18n;
	let routerInitPromise: Promise<void> | null = null;
	let isRouterInitialized = false;
	let isRouterSetup = false;

	async function initializeRouter(): Promise<void> {
		if (isRouterInitialized) {
			return;
		}
		routerInitPromise ??= (async () => {
			const authStore = useAuthenticationStore();
			try {
				await authStore.checkUserAuthenticated();
			} catch (error) {
				console.warn("Initial authentication check failed:", error);
			}

			if (authStore.isAuthenticated) {
				try {
					await dynamicRoutes.loadDynamicRoutes();
				} catch (error) {
					console.warn("Initial dynamic route load failed:", error);
				}
			}

			isRouterInitialized = true;
		})();
		await routerInitPromise;
	}

	function setupRouter(): void {
		if (isRouterSetup) {
			return;
		}
		isRouterSetup = true;

		const authStore = useAuthenticationStore();

		router.beforeEach(async (to) => {
			const needsInit = !isRouterInitialized;
			if (needsInit) {
				await initializeRouter();

				// If the initial URL hit a catch-all redirect before dynamic routes were
				// loaded, re-resolve the original path now that dynamic routes exist.
				if (to.redirectedFrom) {
					const originalFullPath = to.redirectedFrom.fullPath;
					const resolved = router.resolve(originalFullPath);
					if (!resolved.redirectedFrom) {
						return { path: originalFullPath, replace: true };
					}
				}
			}

			const requiresAuth = to.matched.some(
				(record) => record.meta.requiresAuth,
			);
			if (requiresAuth && !authStore.isAuthenticated) {
				return { name: "home_overview" };
			}

			if (
				requiresAuth &&
				authStore.passwordResetRequired &&
				to.name !== "password_reset"
			) {
				return { name: "password_reset" };
			}

			return true;
		});

		router.afterEach((to) => {
			document.title = resolveRouteTitle(to, i18nInstance);
		});

		watch(
			() => [
				i18nInstance.global.locale.value,
				i18nInstance.global.getLocaleMessage(i18nInstance.global.locale.value),
			],
			() => {
				document.title = resolveRouteTitle(
					router.currentRoute.value,
					i18nInstance,
				);
			},
		);

		watch(
			() => authStore.isAuthenticated,
			(authenticated, wasAuthenticated) => {
				if (!isRouterInitialized || authenticated === wasAuthenticated) {
					return;
				}
				if (authenticated) {
					void dynamicRoutes.loadDynamicRoutes().catch((error: unknown) => {
						console.warn("Failed to load dynamic routes after login:", error);
					});
				} else {
					dynamicRoutes.clearDynamicRoutes();
					const current = router.currentRoute.value;
					const leavesProtectedRoute =
						current.matched.some((record) => record.meta.requiresAuth) ||
						current.meta.isDynamic === true;
					if (leavesProtectedRoute) {
						void router.replace({ name: "home_overview" });
					}
				}
			},
		);
	}

	return {
		initializeRouter,
		setupRouter,
	};
}
