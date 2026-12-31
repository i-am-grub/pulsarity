import { create } from "@bufbuild/protobuf";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { createI18n } from "vue-i18n";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type * as httpModule from "@/api/http";
import {
	createTimer,
	getActiveTimers,
	getAllUIElements,
	getRegisteredTimers,
	getTimerConfigForm,
	removeTimer,
	reorderTimers,
	type UIData,
} from "@/api/http";
import {
	FieldType,
	NumberFieldDataSchema,
	TextFieldDataSchema,
	UIElementTreeEntrySchema,
	UIElementTreeSchema,
	UIElementType,
	UIFormFieldSchema,
	UIFormSchemaSchema,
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
		getActiveTimers: vi.fn(),
		getRegisteredTimers: vi.fn(),
		getTimerConfigForm: vi.fn(),
		createTimer: vi.fn(),
		removeTimer: vi.fn(),
		reorderTimers: vi.fn(),
	};
});

const mockedGetAllUIElements = vi.mocked(getAllUIElements);
const mockedGetActiveTimers = vi.mocked(getActiveTimers);
const mockedGetRegisteredTimers = vi.mocked(getRegisteredTimers);
const mockedGetTimerConfigForm = vi.mocked(getTimerConfigForm);
const mockedCreateTimer = vi.mocked(createTimer);
const mockedRemoveTimer = vi.mocked(removeTimer);
const mockedReorderTimers = vi.mocked(reorderTimers);

function makeTimerSnapshot(): UIData {
	return {
		mappings: new Map([["timers", [100]]]),
		etrees: new Map([
			[
				100,
				create(UIElementTreeSchema, {
					elementId: 100,
					visible: true,
					label: { value: { case: "literal", value: "Fake Timer #1" } },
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
					label: { value: { case: "literal", value: "Min Lap (ms)" } },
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

function makeTestI18n() {
	return createI18n({
		legacy: false,
		locale: "en-us",
		fallbackLocale: "en-us",
		messages: {
			"en-us": {
				messages: {
					"serial_plugin:timer_name": "Serial Timer",
					"serial_plugin:timer_desc": "Connects to a serial lap timer.",
					"demo_plugin:timer_name": "Demo",
				},
			},
		},
	});
}

describe("AdminTimerSettingsView.vue", () => {
	let wrapper: VueWrapper | undefined;

	beforeEach(() => {
		mockedGetActiveTimers.mockResolvedValue([]);
	});

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("loads UI elements on mount when not yet loaded and renders timers trees", async () => {
		const pinia = createPinia();
		setActivePinia(pinia);
		mockedGetAllUIElements.mockResolvedValueOnce(makeTimerSnapshot());

		wrapper = mount(AdminTimerSettingsView, {
			global: { plugins: [pinia, makeTestI18n()] },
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
			global: { plugins: [pinia, makeTestI18n()] },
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
			global: { plugins: [pinia, makeTestI18n()] },
		});
		await flushPromises();

		expect(wrapper.get('[role="alert"]').text()).toContain("network down");
	});

	it("opens Add Timer dialog, loads config SchemaForm, and submits createTimer", async () => {
		const pinia = createPinia();
		setActivePinia(pinia);
		mockedGetAllUIElements.mockResolvedValueOnce(makeTimerSnapshot());
		mockedGetRegisteredTimers.mockResolvedValueOnce([
			{
				uid: "serial_timer",
				displayNameKey: "serial_plugin:timer_name",
				descriptionKey: "serial_plugin:timer_desc",
			},
		]);
		mockedGetTimerConfigForm.mockResolvedValueOnce(
			create(UIFormSchemaSchema, {
				fields: [
					create(UIFormFieldSchema, {
						name: "port",
						field: create(UIValueFieldSchema, {
							elementId: 0,
							visible: true,
							fieldType: FieldType.TEXT,
							label: { value: { case: "literal", value: "Serial Port" } },
							value: {
								case: "text",
								value: create(TextFieldDataSchema, { value: "/dev/ttyUSB0" }),
							},
						}),
					}),
				],
			}),
		);
		mockedCreateTimer.mockResolvedValueOnce("created-uuid");

		wrapper = mount(AdminTimerSettingsView, {
			global: { plugins: [pinia, makeTestI18n()] },
		});
		await flushPromises();

		await wrapper.get("header button").trigger("click");
		await flushPromises();

		expect(mockedGetRegisteredTimers).toHaveBeenCalledTimes(1);
		expect(wrapper.get("dialog").text()).toContain(
			"Connects to a serial lap timer.",
		);
		expect(mockedGetTimerConfigForm).toHaveBeenCalledWith("serial_timer", {
			signal: expect.any(AbortSignal),
		});

		await wrapper.get("dialog input[type='text']").setValue("/dev/ttyUSB2");
		await wrapper.get("dialog form").trigger("submit");
		await flushPromises();

		expect(mockedCreateTimer).toHaveBeenCalledTimes(1);
		const [uid, submission] = mockedCreateTimer.mock.calls[0] ?? [];
		expect(uid).toBe("serial_timer");
		expect(submission?.entries[0]?.name).toBe("port");
		expect(submission?.entries[0]?.value?.value).toStrictEqual({
			case: "text",
			value: "/dev/ttyUSB2",
		});
	});

	it("reorders and removes active timers via action buttons", async () => {
		const pinia = createPinia();
		setActivePinia(pinia);
		mockedGetAllUIElements.mockResolvedValueOnce(makeTimerSnapshot());
		mockedGetActiveTimers.mockResolvedValue([
			{
				id: "t-1",
				uid: "demo",
				displayNameKey: "demo_plugin:timer_name",
				index: 0,
				connectionStatus: "CONNECTED",
				nodeCount: 2,
			},
			{
				id: "t-2",
				uid: "untranslated_timer",
				displayNameKey: "missing_plugin:timer_name",
				index: 1,
				connectionStatus: "CONNECTED",
				nodeCount: 2,
			},
		]);
		mockedReorderTimers.mockResolvedValueOnce();
		mockedRemoveTimer.mockResolvedValueOnce();

		wrapper = mount(AdminTimerSettingsView, {
			global: { plugins: [pinia, makeTestI18n()] },
		});
		await flushPromises();

		const items = wrapper.findAll("ol li");
		expect(items).toHaveLength(2);
		expect(items[0]?.text()).toContain("Demo #1");
		expect(items[1]?.text()).toContain("untranslated_timer #2");

		const moveDownFirst = items[0]?.findAll("button")[1];
		await moveDownFirst?.trigger("click");
		await flushPromises();
		expect(mockedReorderTimers).toHaveBeenCalledWith(["t-2", "t-1"]);

		const removeSecond = items[1]?.findAll("button")[2];
		await removeSecond?.trigger("click");
		await flushPromises();
		expect(mockedRemoveTimer).toHaveBeenCalledWith("t-2");
	});
});
