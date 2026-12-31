import { defineComponent } from "vue";
import { createMemoryHistory, createRouter, type Router } from "vue-router";
import { describe, expect, it, vi } from "vitest";
import { getPages, type UIPage } from "@/api/http";
import { createDynamicRouteManager } from "./dynamicRoutes";

vi.mock("@/api/http", () => ({
	getPages: vi.fn(),
}));

const mockedGetPages = vi.mocked(getPages);

const DummyView = defineComponent({ template: "<div />" });

function makePage(overrides: Partial<UIPage> = {}): UIPage {
	return {
		elementId: 1,
		parentName: "home",
		name: "custom_page",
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
				children: [
					{
						path: "overview",
						name: "home_overview",
						component: DummyView,
					},
				],
			},
			{
				path: "/admin",
				name: "admin",
				component: DummyView,
			},
		],
	});
}

function createAbortError(): DOMException {
	return new DOMException("The operation was aborted.", "AbortError");
}

describe("createDynamicRouteManager", () => {
	it("registers valid dynamic pages under their parent and updates registeredRoutes", async () => {
		const router = createTestRouter();
		const manager = createDynamicRouteManager(router);
		const initialCount = manager.registeredRoutes.value.length;

		mockedGetPages.mockResolvedValueOnce([
			makePage({ elementId: 1, parentName: "home", name: "custom_home_page" }),
			makePage({
				elementId: 2,
				parentName: "admin",
				name: "custom_admin_page",
			}),
		]);

		await manager.loadDynamicRoutes();

		expect(router.hasRoute("custom_home_page")).toBe(true);
		expect(router.hasRoute("custom_admin_page")).toBe(true);
		expect(manager.registeredRoutes.value.length).toBe(initialCount + 2);

		const resolved = router.resolve("/custom_home_page");
		expect(resolved.name).toBe("custom_home_page");
		expect(resolved.meta.title).toBe("custom_home_page");
		expect(resolved.meta.isDynamic).toBe(true);
	});

	it("skips pages with empty fields, missing parent routes, or duplicate names", async () => {
		const warnSpy = vi
			.spyOn(console, "warn")
			.mockImplementation(() => undefined);
		const router = createTestRouter();
		const manager = createDynamicRouteManager(router);

		mockedGetPages.mockResolvedValueOnce([
			makePage({ elementId: 1, name: "" }),
			makePage({ elementId: 2, parentName: "", name: "orphan" }),
			makePage({
				elementId: 3,
				parentName: "nonexistent_parent",
				name: "missing_parent",
			}),
			makePage({ elementId: 4, name: "home_overview" }),
			makePage({ elementId: 5, name: "valid_page" }),
		]);

		await manager.loadDynamicRoutes();

		expect(router.hasRoute("orphan")).toBe(false);
		expect(router.hasRoute("missing_parent")).toBe(false);
		expect(router.hasRoute("valid_page")).toBe(true);
		expect(warnSpy).toHaveBeenCalledTimes(2);
	});

	it("replaces dynamic routes on reload and clears only dynamic routes on clearDynamicRoutes", async () => {
		const router = createTestRouter();
		const manager = createDynamicRouteManager(router);

		mockedGetPages.mockResolvedValueOnce([makePage({ name: "page_a" })]);
		await manager.loadDynamicRoutes();
		expect(router.hasRoute("page_a")).toBe(true);

		mockedGetPages.mockResolvedValueOnce([
			makePage({ elementId: 2, name: "page_b" }),
		]);
		await manager.loadDynamicRoutes();
		expect(router.hasRoute("page_a")).toBe(false);
		expect(router.hasRoute("page_b")).toBe(true);

		manager.clearDynamicRoutes();
		expect(router.hasRoute("page_b")).toBe(false);
		expect(router.hasRoute("home")).toBe(true);
		expect(router.hasRoute("home_overview")).toBe(true);
		expect(router.hasRoute("admin")).toBe(true);
	});

	it("aborts a superseded in-flight load and ignores its late resolution", async () => {
		const router = createTestRouter();
		const manager = createDynamicRouteManager(router);

		let firstSignal: AbortSignal | undefined;
		let resolveFirst: ((pages: readonly UIPage[]) => void) | undefined;
		mockedGetPages.mockImplementationOnce((options) => {
			firstSignal = options?.signal;
			return new Promise((resolve) => {
				resolveFirst = resolve;
			});
		});

		mockedGetPages.mockResolvedValueOnce([
			makePage({ elementId: 2, name: "newer_page" }),
		]);

		const firstLoad = manager.loadDynamicRoutes();
		const secondLoad = manager.loadDynamicRoutes();

		expect(firstSignal?.aborted).toBe(true);

		await secondLoad;
		resolveFirst?.([makePage({ elementId: 1, name: "stale_page" })]);
		await firstLoad;

		expect(router.hasRoute("newer_page")).toBe(true);
		expect(router.hasRoute("stale_page")).toBe(false);
	});

	it("forwards an already-aborted external AbortSignal and swallows AbortError", async () => {
		const router = createTestRouter();
		const manager = createDynamicRouteManager(router);
		const abortedController = new AbortController();
		abortedController.abort();

		let observedSignal: AbortSignal | undefined;
		mockedGetPages.mockImplementationOnce((options) => {
			observedSignal = options?.signal;
			return Promise.reject(createAbortError());
		});

		await expect(
			manager.loadDynamicRoutes({ signal: abortedController.signal }),
		).resolves.toBeUndefined();
		expect(observedSignal?.aborted).toBe(true);
	});

	it("forwards a mid-flight external AbortSignal and swallows AbortError", async () => {
		const router = createTestRouter();
		const manager = createDynamicRouteManager(router);
		const controller = new AbortController();

		let observedSignal: AbortSignal | undefined;
		mockedGetPages.mockImplementationOnce((options) => {
			observedSignal = options?.signal;
			return new Promise((_resolve, reject) => {
				options?.signal?.addEventListener("abort", () => {
					reject(createAbortError());
				});
			});
		});

		const pending = manager.loadDynamicRoutes({ signal: controller.signal });
		controller.abort();

		await expect(pending).resolves.toBeUndefined();
		expect(observedSignal?.aborted).toBe(true);
	});

	it("rethrows non-abort errors from getPages", async () => {
		const router = createTestRouter();
		const manager = createDynamicRouteManager(router);
		mockedGetPages.mockRejectedValueOnce(new Error("server unavailable"));

		await expect(manager.loadDynamicRoutes()).rejects.toThrow(
			"server unavailable",
		);
	});

	it("clears previously loaded dynamic routes when reloading with an empty page list", async () => {
		const router = createTestRouter();
		const manager = createDynamicRouteManager(router);

		mockedGetPages.mockResolvedValueOnce([makePage({ name: "temp_page" })]);
		await manager.loadDynamicRoutes();
		expect(router.hasRoute("temp_page")).toBe(true);

		mockedGetPages.mockResolvedValueOnce([]);
		await manager.loadDynamicRoutes();

		expect(router.hasRoute("temp_page")).toBe(false);
	});

	it("maps UIPage.title key and literal onto dynamic route meta", async () => {
		const { create } = await import("@bufbuild/protobuf");
		const { LocalizedTextSchema } = await import("@/protobuf/ui_pb");
		const router = createTestRouter();
		const manager = createDynamicRouteManager(router);

		mockedGetPages.mockResolvedValueOnce([
			makePage({
				name: "keyed_page",
				title: create(LocalizedTextSchema, {
					value: { case: "key", value: "ext:title" },
				}),
			}),
			makePage({
				name: "lit_page",
				title: create(LocalizedTextSchema, {
					value: { case: "literal", value: "Literal Title" },
				}),
			}),
		]);

		await manager.loadDynamicRoutes();

		const keyed = router.getRoutes().find((r) => r.name === "keyed_page");
		const lit = router.getRoutes().find((r) => r.name === "lit_page");
		expect(keyed?.meta.titleKey).toBe("messages.ext:title");
		expect(lit?.meta.title).toBe("Literal Title");
		expect(router.hasRoute("home")).toBe(true);
		expect(router.hasRoute("home_overview")).toBe(true);
	});

	it("registers the first entry and skips subsequent duplicate names within the same payload", async () => {
		const warnSpy = vi
			.spyOn(console, "warn")
			.mockImplementation(() => undefined);
		const router = createTestRouter();
		const manager = createDynamicRouteManager(router);

		mockedGetPages.mockResolvedValueOnce([
			makePage({ elementId: 1, parentName: "home", name: "dup_page" }),
			makePage({ elementId: 2, parentName: "admin", name: "dup_page" }),
		]);

		await manager.loadDynamicRoutes();

		expect(router.hasRoute("dup_page")).toBe(true);
		expect(router.resolve("/dup_page").name).toBe("dup_page");
		expect(warnSpy).toHaveBeenCalledTimes(1);
	});

	it("is an idempotent no-op when clearDynamicRoutes is called with no dynamic routes", () => {
		const router = createTestRouter();
		const manager = createDynamicRouteManager(router);
		const beforeCount = manager.registeredRoutes.value.length;

		manager.clearDynamicRoutes();
		manager.clearDynamicRoutes();

		expect(manager.registeredRoutes.value.length).toBe(beforeCount);
		expect(router.hasRoute("home")).toBe(true);
	});

	it("aborts an in-flight load on clearDynamicRoutes and ignores its late resolution", async () => {
		const router = createTestRouter();
		const manager = createDynamicRouteManager(router);

		let observedSignal: AbortSignal | undefined;
		let resolvePending: ((pages: readonly UIPage[]) => void) | undefined;
		mockedGetPages.mockImplementationOnce((options) => {
			observedSignal = options?.signal;
			return new Promise((resolve) => {
				resolvePending = resolve;
			});
		});

		const pending = manager.loadDynamicRoutes();
		manager.clearDynamicRoutes();

		expect(observedSignal?.aborted).toBe(true);

		resolvePending?.([makePage({ name: "late_page" })]);
		await pending;

		expect(router.hasRoute("late_page")).toBe(false);
	});
});
