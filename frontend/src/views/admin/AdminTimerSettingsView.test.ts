import { create } from "@bufbuild/protobuf";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { afterEach, describe, expect, it, vi } from "vitest";
import type * as httpModule from "@/api/http";
import { getAllUIElements, type UIData } from "@/api/http";
import {
	FieldType,
	NumberFieldDataSchema,
	UIElementTreeEntrySchema,
	UIElementTreeSchema,
	UIElementType,
	UIValueFieldSchema,
} from "@/protobuf/ui_pb";
import { useUIElementStore } from "@/stores/ui_elements";
import AdminTimerSettingsView from "./AdminTimerSettingsView.vue";

vi.mock("@/api/http", async (importOriginal) => {
	const actual = await importOriginal<typeof httpModule>();
	return {
		...actual,
		getAllUIElements: vi.fn(),
		updateUIValueField: vi.fn(),
		triggerUIButtonField: vi.fn(),
	};
});

const mockedGetAllUIElements = vi.mocked(getAllUIElements);

function makeTimerSnapshot(): UIData {
	return {
		mappings: new Map([["timers", [100]]]),
		etrees: new Map([
			[
				100,
				create(UIElementTreeSchema, {
					elementId: 100,
					visible: true,
					label: "Fake Timer #1",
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
					label: "Min Lap (ms)",
					value: {
						case: "number",
						value: create(NumberFieldDataSchema, {
							value: 3000,
							min: 0,
							integerOnly: true,
						}),
					},
				}),
			],
		]),
	};
}

describe("AdminTimerSettingsView.vue", () => {
	let wrapper: VueWrapper | undefined;

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("loads UI elements on mount when not yet loaded and renders timers trees", async () => {
		const pinia = createPinia();
		setActivePinia(pinia);
		mockedGetAllUIElements.mockResolvedValueOnce(makeTimerSnapshot());

		wrapper = mount(AdminTimerSettingsView, {
			global: { plugins: [pinia] },
		});

		await flushPromises();

		expect(mockedGetAllUIElements).toHaveBeenCalledTimes(1);
		expect(wrapper.get("h1").text()).toBe("Timer Settings");
		expect(wrapper.get("h2").text()).toBe("Fake Timer #1");
		expect(wrapper.get("label").text()).toBe("Min Lap (ms)");
	});

	it("skips reloading when UI elements are already loaded", async () => {
		const pinia = createPinia();
		setActivePinia(pinia);
		mockedGetAllUIElements.mockResolvedValueOnce(makeTimerSnapshot());

		const store = useUIElementStore();
		await store.loadElementsFromServer();
		mockedGetAllUIElements.mockClear();

		wrapper = mount(AdminTimerSettingsView, {
			global: { plugins: [pinia] },
		});
		await flushPromises();

		expect(mockedGetAllUIElements).not.toHaveBeenCalled();
		expect(wrapper.get("h2").text()).toBe("Fake Timer #1");
	});

	it("renders an alert when loading UI elements fails", async () => {
		const pinia = createPinia();
		setActivePinia(pinia);
		mockedGetAllUIElements.mockRejectedValueOnce(new Error("network down"));

		wrapper = mount(AdminTimerSettingsView, {
			global: { plugins: [pinia] },
		});
		await flushPromises();

		expect(wrapper.get('[role="alert"]').text()).toContain("network down");
	});
});
