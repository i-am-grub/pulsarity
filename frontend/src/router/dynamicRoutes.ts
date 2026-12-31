/**
 * Server-registered dynamic UI route lifecycle management.
 */

import { computed, shallowRef, type ComputedRef } from "vue";
import type { RouteRecordNormalized, Router } from "vue-router";
import { getPages, type HttpRequestOptions } from "@/api/http";
import { isAbortError } from "@/composables/useAsyncAction";

/**
 * Controller for loading, clearing, and observing dynamically registered routes.
 */
export interface DynamicRouteManager {
	/**
	 * Reactive list of currently registered routes, automatically updated
	 * whenever dynamic routes are added or cleared.
	 */
	readonly registeredRoutes: ComputedRef<readonly RouteRecordNormalized[]>;
	/**
	 * Fetch and register dynamic UI pages from the server, replacing any
	 * previously registered dynamic routes.
	 */
	readonly loadDynamicRoutes: (options?: HttpRequestOptions) => Promise<void>;
	/**
	 * Abort any in-flight dynamic route fetch and remove all dynamically added routes.
	 */
	readonly clearDynamicRoutes: () => void;
}

/**
 * Create a dynamic route manager bound to the given Vue Router instance.
 */
export function createDynamicRouteManager(router: Router): DynamicRouteManager {
	const dynamicRouteRemovers: (() => void)[] = [];
	const dynamicRoutesVersionState = shallowRef(0);
	let activeDynamicRouteController: AbortController | null = null;

	const registeredRoutes = computed<readonly RouteRecordNormalized[]>(() =>
		dynamicRoutesVersionState.value >= 0 ? router.getRoutes() : [],
	);

	function removeRegisteredDynamicRoutes(): void {
		if (dynamicRouteRemovers.length === 0) {
			return;
		}
		while (dynamicRouteRemovers.length > 0) {
			const remove = dynamicRouteRemovers.pop();
			remove?.();
		}
		dynamicRoutesVersionState.value += 1;
	}

	function clearDynamicRoutes(): void {
		activeDynamicRouteController?.abort();
		activeDynamicRouteController = null;
		removeRegisteredDynamicRoutes();
	}

	async function loadDynamicRoutes(
		options?: HttpRequestOptions,
	): Promise<void> {
		activeDynamicRouteController?.abort();
		const controller = new AbortController();
		activeDynamicRouteController = controller;

		const externalSignal = options?.signal;
		const onExternalAbort = (): void => {
			controller.abort();
		};
		if (externalSignal) {
			if (externalSignal.aborted) {
				controller.abort();
			} else {
				externalSignal.addEventListener("abort", onExternalAbort, {
					once: true,
				});
			}
		}

		try {
			const pages = await getPages({
				...options,
				signal: controller.signal,
			});

			if (activeDynamicRouteController !== controller) {
				return;
			}

			removeRegisteredDynamicRoutes();

			for (const page of pages) {
				if (!page.name || !page.parentName) {
					continue;
				}
				if (!router.hasRoute(page.parentName)) {
					console.warn(
						`Skipping dynamic route "${page.name}": parent route "${page.parentName}" does not exist.`,
					);
					continue;
				}
				if (router.hasRoute(page.name)) {
					console.warn(
						`Skipping dynamic route "${page.name}": route name already registered.`,
					);
					continue;
				}

				const titleMeta =
					page.title?.value.case === "key"
						? {
								title: page.name,
								titleKey: `messages.${page.title.value.value}`,
							}
						: page.title?.value.case === "literal"
							? { title: page.title.value.value }
							: { title: page.name };

				const remove = router.addRoute(page.parentName, {
					path: page.name,
					name: page.name,
					meta: { ...titleMeta, isDynamic: true },
					component: () => import("@/views/BlankView.vue"),
				});
				dynamicRouteRemovers.push(remove);
			}

			dynamicRoutesVersionState.value += 1;
		} catch (error) {
			if (isAbortError(error)) {
				return;
			}
			throw error;
		} finally {
			externalSignal?.removeEventListener("abort", onExternalAbort);
			if (activeDynamicRouteController === controller) {
				activeDynamicRouteController = null;
			}
		}
	}

	return {
		registeredRoutes,
		loadDynamicRoutes,
		clearDynamicRoutes,
	};
}
