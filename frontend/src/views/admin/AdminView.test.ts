import { create } from "@bufbuild/protobuf";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { createI18n } from "vue-i18n";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createMemoryHistory, createRouter } from "vue-router";
import type * as httpModule from "@/api/http";
import { getActiveTimers, getAllUIElements, type UIData } from "@/api/http";
import {
	FieldType,
	NumberFieldDataSchema,
	UIElementTreeEntrySchema,
	UIElementTreeSchema,
	UIElementType,
	UIValueFieldSchema,
} from "@/protobuf/ui_pb";
import { routes } from "@/router/routes";
import { useUIElementStore } from "@/stores/ui_elements";
import AdminView from "./AdminView.vue";

vi.mock("@/api/http", async (importOriginal) => {
	const actual = await importOriginal<typeof httpModule>();
	return {
		...actual,
		getAllUIElements: vi.fn(),
		getActiveTimers: vi.fn(),
	};
});

const mockedGetAllUIElements = vi.mocked(getAllUIElements);
const mockedGetActiveTimers = vi.mocked(getActiveTimers);

function makeSnapshot(): UIData {
	return {
		mappings: new Map([["timers", [100]]]),
		etrees: new Map([
			[
				100,
				create(UIElementTreeSchema, {
					elementId: 100,
					visible: true,
					label: { value: { case: "literal", value: "Demo Timer #1" } },
					elements: [
						create(UIElementTreeEntrySchema, {
							elementId: 101,
							type: UIElementType.ELEMENT_TYPE_VALUE,
						}),
					],
				}),
			],
		]),
		markdown: new Map(),
		buttons: new Map(),
		values: new Map([
			[
				101,
				create(UIValueFieldSchema, {
					elementId: 101,
					visible: true,
					fieldType: FieldType.NUMBER,
					label: { value: { case: "literal", value: "Threshold" } },
					value: {
						case: "number",
						value: create(NumberFieldDataSchema, { value: 50 }),
					},
				}),
			],
		]),
	};
}

describe("AdminView.vue", () => {
	let wrapper: VueWrapper | undefined;

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("does not double-render ElementTreeContainer on /admin/timers", async () => {
		const pinia = createPinia();
		setActivePinia(pinia);
		mockedGetAllUIElements.mockResolvedValueOnce(makeSnapshot());
		mockedGetActiveTimers.mockResolvedValue([]);

		const store = useUIElementStore();
		await store.loadElementsFromServer();

		const router = createRouter({
			history: createMemoryHistory(),
			routes: [...routes],
		});
		await router.push("/admin/timers");
		await router.isReady();

		const i18n = createI18n({
			legacy: false,
			locale: "en-us",
			fallbackLocale: "en-us",
			messages: { "en-us": { messages: {} } },
		});

		wrapper = mount(AdminView, {
			global: {
				plugins: [pinia, router, i18n],
				stubs: {
					RaceControl: true,
					RaceClock: true,
					RaceState: true,
				},
			},
		});
		await flushPromises();

		const headings = wrapper
			.findAll("h2")
			.filter((el) => el.text() === "Demo Timer #1");
		expect(headings).toHaveLength(1);
	});
});
