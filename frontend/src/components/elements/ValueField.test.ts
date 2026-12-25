import { mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia, type Pinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getAllUIElements } from "@/api/http";
import { pulsarity } from "@/protobuf/pulsarity_pb";
import { useUIElementStore } from "@/stores/ui_elements";
import ValueField from "./ValueField.vue";

vi.mock("@/api/http", () => ({
	getAllUIElements: vi.fn(),
}));

const mockedGetAllUIElements = vi.mocked(getAllUIElements);

describe("ValueField.vue", () => {
	let pinia: Pinia;
	let wrapper: VueWrapper | undefined;

	beforeEach(() => {
		pinia = createPinia();
		setActivePinia(pinia);
	});

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	async function seedValueFields(
		fields: readonly pulsarity.ui.UIValueField[],
	): Promise<void> {
		mockedGetAllUIElements.mockResolvedValueOnce({
			mappings: new Map(),
			etrees: new Map(),
			markdown: new Map(),
			buttons: new Map(),
			values: new Map(fields.map((field) => [field.elementId, field])),
		});
		const store = useUIElementStore(pinia);
		await store.loadElementsFromServer();
	}

	it.each([
		[pulsarity.ui.FieldType.FIELD_TYPE_TEXT, 'input[type="text"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_NUMBER, 'input[type="number"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_RANGE, 'input[type="range"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_SELECT, "select"],
		[pulsarity.ui.FieldType.FIELD_TYPE_CHECKBOX, 'input[type="checkbox"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_PASSWORD, 'input[type="password"]'],
		[
			pulsarity.ui.FieldType.FIELD_TYPE_DATETIME,
			'input[type="datetime-local"]',
		],
		[pulsarity.ui.FieldType.FIELD_TYPE_DATE, 'input[type="date"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_TIME, 'input[type="time"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_EMAIL, 'input[type="email"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_TEL, 'input[type="tel"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_URL, 'input[type="url"]'],
	])(
		"dispatches fieldType %s to matching control (%s) when visible",
		async (fieldType, selector) => {
			await seedValueFields([
				pulsarity.ui.UIValueField.create({
					elementId: 1,
					description: "Field Label",
					fieldType,
					visible: true,
				}),
			]);

			wrapper = mount(ValueField, {
				props: { id: 1, depth: 1 },
				global: { plugins: [pinia] },
			});

			expect(wrapper.find(selector).exists()).toBe(true);
		},
	);

	it.each([
		{ label: "missing field ID", id: 999 },
		{ label: "visible is false", id: 2 },
		{ label: "FIELD_TYPE_UNKNOWN", id: 3 },
	])("renders nothing when $label", async ({ id }) => {
		await seedValueFields([
			pulsarity.ui.UIValueField.create({
				elementId: 2,
				fieldType: pulsarity.ui.FieldType.FIELD_TYPE_TEXT,
				visible: false,
			}),
			pulsarity.ui.UIValueField.create({
				elementId: 3,
				fieldType: pulsarity.ui.FieldType.FIELD_TYPE_UNKNOWN,
				visible: true,
			}),
		]);

		wrapper = mount(ValueField, {
			props: { id, depth: 1 },
			global: { plugins: [pinia] },
		});

		expect(wrapper.html()).toBe("<!--v-if-->");
	});
});
