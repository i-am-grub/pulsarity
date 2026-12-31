import { createPinia, setActivePinia } from "pinia";
import { defineComponent, effectScope, nextTick, type EffectScope } from "vue";
import { createI18n } from "vue-i18n";
import {
	createMemoryHistory,
	createRouter,
	type RouteLocationNormalizedLoaded,
	type Router,
} from "vue-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type * as HttpApi from "@/api/http";
import {
	authCheck,
	getPages,
	loginUser,
	logoutUser,
	type UserInfo,
} from "@/api/http";
import { useAuthenticationStore } from "@/stores/auth";
import { createDynamicRouteManager } from "./dynamicRoutes";
import { createRouterGuards, resolveRouteTitle } from "./guards";

vi.mock("@/api/http", async (importOriginal) => {
	const actual = await importOriginal<typeof HttpApi>();
	return {
		...actual,
		authCheck: vi.fn(),
		getPages: vi.fn(),
		loginUser: vi.fn(),
		logoutUser: vi.fn(),
	};
});

vi.mock("@/api/ws/client", () => ({
	setWebsocketMode: vi.fn(),
}));

const mockedAuthCheck = vi.mocked(authCheck);
const mockedGetPages = vi.mocked(getPages);
const mockedLoginUser = vi.mocked(loginUser);
const mockedLogoutUser = vi.mocked(logoutUser);

const DummyView = defineComponent({ template: "<div />" });

function makeUser(overrides: Partial<UserInfo> = {}): UserInfo {
	return {
		authenticated: true,
		authId: "user-1",
		username: "pilot",
		displayName: "Pilot",
		permissions: ["events:read"],
		websocketAccess: "simplex",
		...overrides,
	};
}

function createTestRouter(): Router {
	return createRouter({
		history: createMemoryHistory(),
		routes: [
			{
				path: "/",
				name: "home",
				component: DummyView,
				meta: { title: "Home" },
				children: [
					{
						path: "overview",
						name: "home_overview",
						component: DummyView,
						meta: { title: "Overview", titleKey: "messages.overview_title" },
					},
				],
			},
			{
				path: "/admin",
				name: "admin",
				component: DummyView,
				meta: { title: "Admin", requiresAuth: true },
				children: [
					{
						path: "overview",
						name: "admin_overview",
						component: DummyView,
						meta: { title: "Admin Overview" },
					},
				],
			},
			{
				path: "/password-reset",
				name: "password_reset",
				component: DummyView,
				meta: { title: "Password Reset", requiresAuth: true },
			},
			{
				path: "/:pathMatch(.*)*",
				redirect: "/overview",
			},
		],
	});
}

function createTestI18n(
	locale = "en-us",
	messages: Record<string, Record<string, Record<string, string>>> = {},
) {
	return createI18n({
		legacy: false,
		locale,
		fallbackLocale: "en-us",
		missingWarn: false,
		fallbackWarn: false,
		messages,
	});
}

describe("resolveRouteTitle", () => {
	it.each<{
		label: string;
		path: string;
		locale?: string;
		enMessages?: Record<string, Record<string, string>>;
		frMessages?: Record<string, Record<string, string>>;
		expected: string;
	}>([
		{
			label: "translated titleKey when present in active locale",
			path: "/root/child-with-key",
			enMessages: { messages: { child_key: "Translated Child" } },
			expected: "Translated Child",
		},
		{
			label: "static title fallback when titleKey is missing from locale",
			path: "/root/child-with-key",
			expected: "Child Static",
		},
		{
			label: "child static title wins over parent translated titleKey",
			path: "/root/child-with-key",
			enMessages: { messages: { root_key: "Translated Root" } },
			expected: "Child Static",
		},
		{
			label: "nested child without title falls back to parent translated key",
			path: "/root/nested/leaf",
			enMessages: { messages: { root_key: "Translated Root" } },
			expected: "Translated Root",
		},
		{
			label: "empty title and empty titleKey fall through to parent title",
			path: "/root/empty-meta",
			expected: "Root Static",
		},
		{
			label: "fallback locale translates titleKey when active locale lacks it",
			path: "/root/child-with-key",
			locale: "fr-fr",
			enMessages: { messages: { child_key: "English Fallback" } },
			expected: "English Fallback",
		},
		{
			label: "untitled route falls back to Pulsarity",
			path: "/untitled",
			expected: "Pulsarity",
		},
	])(
		"resolves $label",
		({ path, locale, enMessages, frMessages, expected }) => {
			const testI18n = createTestI18n(locale ?? "en-us", {
				"en-us": enMessages ?? {},
				"fr-fr": frMessages ?? {},
			});

			const router = createRouter({
				history: createMemoryHistory(),
				routes: [
					{
						path: "/root",
						component: DummyView,
						meta: { title: "Root Static", titleKey: "messages.root_key" },
						children: [
							{
								path: "child-with-key",
								component: DummyView,
								meta: { title: "Child Static", titleKey: "messages.child_key" },
							},
							{
								path: "nested",
								component: DummyView,
								children: [
									{
										path: "leaf",
										component: DummyView,
										meta: { titleKey: "messages.missing_leaf_key" },
									},
								],
							},
							{
								path: "empty-meta",
								component: DummyView,
								meta: { title: "", titleKey: "" },
							},
						],
					},
					{
						path: "/untitled",
						component: DummyView,
					},
				],
			});

			const route = router.resolve(
				path,
			) as unknown as RouteLocationNormalizedLoaded;

			expect(resolveRouteTitle(route, testI18n)).toBe(expected);
		},
	);

	it("returns Pulsarity when matched array is empty", () => {
		const testI18n = createTestI18n();
		const emptyRoute = {
			matched: [],
		} as unknown as RouteLocationNormalizedLoaded;

		expect(resolveRouteTitle(emptyRoute, testI18n)).toBe("Pulsarity");
	});
});

describe("createRouterGuards", () => {
	let scope: EffectScope;
	let testI18n: ReturnType<typeof createTestI18n>;

	beforeEach(() => {
		setActivePinia(createPinia());
		testI18n = createTestI18n();
		document.title = "";
		scope = effectScope();
	});

	afterEach(() => {
		scope.stop();
		document.title = "";
	});

	it("deduplicates concurrent initializeRouter calls and loads dynamic routes when authenticated", async () => {
		const router = createTestRouter();
		const dynamicRoutes = createDynamicRouteManager(router);
		const guards = createRouterGuards(router, dynamicRoutes, {
			i18n: testI18n,
		});

		mockedAuthCheck.mockResolvedValue({ status: true, user: makeUser() });
		mockedGetPages.mockResolvedValue([
			{ elementId: 1, parentName: "home", name: "dyn_page" },
		]);

		await Promise.all([guards.initializeRouter(), guards.initializeRouter()]);
		await guards.initializeRouter();

		expect(mockedAuthCheck).toHaveBeenCalledTimes(1);
		expect(mockedGetPages).toHaveBeenCalledTimes(1);
		expect(router.hasRoute("dyn_page")).toBe(true);
	});

	it("catches initialization failures gracefully and skips dynamic routes when unauthenticated", async () => {
		const warnSpy = vi
			.spyOn(console, "warn")
			.mockImplementation(() => undefined);
		const router = createTestRouter();
		const dynamicRoutes = createDynamicRouteManager(router);
		const guards = createRouterGuards(router, dynamicRoutes, {
			i18n: testI18n,
		});

		mockedAuthCheck.mockRejectedValueOnce(new Error("network down"));

		await expect(guards.initializeRouter()).resolves.toBeUndefined();
		expect(warnSpy).toHaveBeenCalled();
		expect(mockedGetPages).not.toHaveBeenCalled();
	});

	it("re-resolves an initial catch-all redirect once dynamic routes load", async () => {
		const router = createTestRouter();
		const dynamicRoutes = createDynamicRouteManager(router);
		const guards = createRouterGuards(router, dynamicRoutes, {
			i18n: testI18n,
		});

		mockedAuthCheck.mockResolvedValue({ status: true, user: makeUser() });
		mockedGetPages.mockResolvedValue([
			{ elementId: 1, parentName: "home", name: "plugin_page" },
		]);

		scope.run(() => {
			guards.setupRouter();
		});

		await router.push("/plugin_page");
		await router.isReady();

		expect(router.currentRoute.value.name).toBe("plugin_page");
		expect(document.title).toBe("plugin_page");
	});

	it("keeps catch-all redirect on home_overview when initial path stays unknown after dynamic load", async () => {
		const router = createTestRouter();
		const dynamicRoutes = createDynamicRouteManager(router);
		const guards = createRouterGuards(router, dynamicRoutes, {
			i18n: testI18n,
		});

		mockedAuthCheck.mockResolvedValue({ status: true, user: makeUser() });
		mockedGetPages.mockResolvedValue([
			{ elementId: 1, parentName: "home", name: "plugin_page" },
		]);

		scope.run(() => {
			guards.setupRouter();
		});

		await router.push("/still-does-not-exist");
		await router.isReady();

		expect(router.currentRoute.value.name).toBe("home_overview");
	});

	it.each<{
		label: string;
		authenticated: boolean;
		passwordResetRequired: boolean;
		targetPath: string;
		expectedRouteName: string;
	}>([
		{
			label: "unauthenticated -> public route allowed",
			authenticated: false,
			passwordResetRequired: false,
			targetPath: "/overview",
			expectedRouteName: "home_overview",
		},
		{
			label: "unauthenticated -> protected route redirects to home_overview",
			authenticated: false,
			passwordResetRequired: false,
			targetPath: "/admin/overview",
			expectedRouteName: "home_overview",
		},
		{
			label: "authenticated without reset -> protected route allowed",
			authenticated: true,
			passwordResetRequired: false,
			targetPath: "/admin/overview",
			expectedRouteName: "admin_overview",
		},
		{
			label: "authenticated with reset -> public route allowed",
			authenticated: true,
			passwordResetRequired: true,
			targetPath: "/overview",
			expectedRouteName: "home_overview",
		},
		{
			label:
				"authenticated with reset -> protected route redirects to password_reset",
			authenticated: true,
			passwordResetRequired: true,
			targetPath: "/admin/overview",
			expectedRouteName: "password_reset",
		},
		{
			label: "authenticated with reset -> password_reset itself does not loop",
			authenticated: true,
			passwordResetRequired: true,
			targetPath: "/password-reset",
			expectedRouteName: "password_reset",
		},
	])(
		"enforces navigation guard matrix: $label",
		async ({
			authenticated,
			passwordResetRequired,
			targetPath,
			expectedRouteName,
		}) => {
			const router = createTestRouter();
			const dynamicRoutes = createDynamicRouteManager(router);
			const guards = createRouterGuards(router, dynamicRoutes, {
				i18n: testI18n,
			});

			mockedAuthCheck.mockResolvedValue({ status: false, user: null });
			mockedGetPages.mockResolvedValue([]);

			scope.run(() => {
				guards.setupRouter();
			});

			await router.push("/overview");
			await router.isReady();

			if (authenticated) {
				mockedLoginUser.mockResolvedValueOnce({
					passwordResetRequired,
					user: makeUser(),
				});
				const authStore = useAuthenticationStore();
				await authStore.runLoginUser("pilot", "secret");
			}

			await router.push(targetPath);

			expect(router.currentRoute.value.name).toBe(expectedRouteName);
		},
	);

	it("loads dynamic routes on login and clears/redirects away from dynamic routes on logout", async () => {
		const router = createTestRouter();
		const dynamicRoutes = createDynamicRouteManager(router);
		const guards = createRouterGuards(router, dynamicRoutes, {
			i18n: testI18n,
		});

		mockedAuthCheck.mockResolvedValueOnce({ status: false, user: null });
		mockedLoginUser.mockResolvedValueOnce({
			passwordResetRequired: false,
			user: makeUser(),
		});
		mockedGetPages.mockResolvedValueOnce([
			{ elementId: 1, parentName: "home", name: "dyn_panel" },
		]);
		mockedLogoutUser.mockResolvedValueOnce(undefined);
		mockedAuthCheck.mockResolvedValueOnce({ status: false, user: null });

		scope.run(() => {
			guards.setupRouter();
		});

		await router.push("/overview");
		await router.isReady();

		const authStore = useAuthenticationStore();
		await authStore.runLoginUser("pilot", "secret");
		await nextTick();
		await vi.waitFor(() => {
			expect(router.hasRoute("dyn_panel")).toBe(true);
		});

		await router.push("/dyn_panel");
		expect(router.currentRoute.value.name).toBe("dyn_panel");

		await authStore.runLogoutClient();
		await nextTick();
		await vi.waitFor(() => {
			expect(router.hasRoute("dyn_panel")).toBe(false);
			expect(router.currentRoute.value.name).toBe("home_overview");
		});
	});

	it("redirects away from a protected static route on logout", async () => {
		const router = createTestRouter();
		const dynamicRoutes = createDynamicRouteManager(router);
		const guards = createRouterGuards(router, dynamicRoutes, {
			i18n: testI18n,
		});

		mockedAuthCheck.mockResolvedValueOnce({ status: true, user: makeUser() });
		mockedGetPages.mockResolvedValueOnce([]);
		mockedLogoutUser.mockResolvedValueOnce(undefined);
		mockedAuthCheck.mockResolvedValueOnce({ status: false, user: null });

		scope.run(() => {
			guards.setupRouter();
		});

		await router.push("/admin/overview");
		await router.isReady();
		expect(router.currentRoute.value.name).toBe("admin_overview");

		const authStore = useAuthenticationStore();
		await authStore.runLogoutClient();
		await nextTick();
		await vi.waitFor(() => {
			expect(router.currentRoute.value.name).toBe("home_overview");
		});
	});

	it("does not trigger a redirect on logout when already on a public route", async () => {
		const router = createTestRouter();
		const dynamicRoutes = createDynamicRouteManager(router);
		const guards = createRouterGuards(router, dynamicRoutes, {
			i18n: testI18n,
		});

		mockedAuthCheck.mockResolvedValueOnce({ status: true, user: makeUser() });
		mockedGetPages.mockResolvedValueOnce([]);
		mockedLogoutUser.mockResolvedValueOnce(undefined);
		mockedAuthCheck.mockResolvedValueOnce({ status: false, user: null });

		scope.run(() => {
			guards.setupRouter();
		});

		await router.push("/overview");
		await router.isReady();
		const replaceSpy = vi.spyOn(router, "replace");

		const authStore = useAuthenticationStore();
		await authStore.runLogoutClient();
		await nextTick();

		expect(replaceSpy).not.toHaveBeenCalled();
		expect(router.currentRoute.value.name).toBe("home_overview");
	});

	it("syncs document.title on navigation and locale message updates", async () => {
		const router = createTestRouter();
		const dynamicRoutes = createDynamicRouteManager(router);
		const guards = createRouterGuards(router, dynamicRoutes, {
			i18n: testI18n,
		});

		mockedAuthCheck.mockResolvedValue({ status: false, user: null });

		scope.run(() => {
			guards.setupRouter();
		});

		await router.push("/overview");
		await router.isReady();
		expect(document.title).toBe("Overview");

		testI18n.global.setLocaleMessage("en-us", {
			messages: { overview_title: "Updated Overview" },
		});
		await nextTick();
		expect(document.title).toBe("Updated Overview");
	});

	it("ignores duplicate setupRouter calls", async () => {
		const router = createTestRouter();
		const beforeEachSpy = vi.spyOn(router, "beforeEach");
		const dynamicRoutes = createDynamicRouteManager(router);
		const guards = createRouterGuards(router, dynamicRoutes, {
			i18n: testI18n,
		});

		mockedAuthCheck.mockResolvedValue({ status: false, user: null });

		scope.run(() => {
			guards.setupRouter();
			guards.setupRouter();
		});

		await router.push("/overview");
		await router.isReady();

		expect(beforeEachSpy).toHaveBeenCalledTimes(1);
	});
});
