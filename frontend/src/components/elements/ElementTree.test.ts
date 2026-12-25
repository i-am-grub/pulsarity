import { mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia, type Pinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getAllUIElements, type UIData } from "@/api/http";
import { pulsarity } from "@/protobuf/pulsarity_pb";
import { useUIElementStore } from "@/stores/ui_elements";
import ElementTree from "./ElementTree.vue";

vi.mock("@/api/http", () => ({
	getAllUIElements: vi.fn(),
}));

const mockedGetAllUIElements = vi.mocked(getAllUIElements);

describe("ElementTree.vue", () => {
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

	async function seedUIStore(data: Partial<UIData>): Promise<void> {
		mockedGetAllUIElements.mockResolvedValueOnce({
			mappings: data.mappings ?? new Map(),
			etrees: data.etrees ?? new Map(),
			markdown: data.markdown ?? new Map(),
			buttons: data.buttons ?? new Map(),
			values: data.values ?? new Map(),
		});
		const store = useUIElementStore(pinia);
		await store.loadElementsFromServer();
	}

	it("renders only entries present in the store and ignores unloaded or unknown entries", async () => {
		await seedUIStore({
			etrees: new Map([
				[
					1,
					[
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 10,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON,
						}),
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 11,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON,
						}),
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 12,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_VALUE,
						}),
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 13,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_UNKNOWN,
						}),
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 14,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_MARKDOWN,
						}),
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 15,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_MARKDOWN,
						}),
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 16,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_VALUE,
						}),
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 17,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_ETREE,
						}),
					],
				],
			]),
			markdown: new Map([
				[
					14,
					pulsarity.ui.UIMarkdownField.create({
						elementId: 14,
						text: "Hello Markdown",
					}),
				],
			]),
			buttons: new Map([
				[
					10,
					pulsarity.ui.UIButtonField.create({
						elementId: 10,
						text: "Start Race",
					}),
				],
			]),
			values: new Map([
				[
					12,
					pulsarity.ui.UIValueField.create({
						elementId: 12,
						description: "Race Name",
						text: "Finals",
						fieldType: pulsarity.ui.FieldType.FIELD_TYPE_TEXT,
						visible: true,
					}),
				],
			]),
		});

		wrapper = mount(ElementTree, {
			props: { id: 1, depth: 0 },
			global: { plugins: [pinia] },
		});

		const buttons = wrapper.findAll('button[type="button"]');
		expect(buttons).toHaveLength(1);
		expect(buttons[0]?.text()).toBe("Start Race");

		expect(wrapper.findAll('input[type="text"]')).toHaveLength(1);
		expect(wrapper.text()).toContain("Hello Markdown");
		expect(wrapper.text()).not.toContain("Error");
	});

	it.each([
		{ label: "missing tree ID", id: 999 },
		{ label: "empty tree entry list", id: 50 },
	])("renders nothing for $label", async ({ id }) => {
		await seedUIStore({
			etrees: new Map([[50, []]]),
		});

		wrapper = mount(ElementTree, {
			props: { id, depth: 0 },
			global: { plugins: [pinia] },
		});

		expect(wrapper.findAll("*")).toHaveLength(0);
	});

	it.each([
		{
			label: "depth 1 (< maxTreeDepth 2)",
			depth: 1,
			expectedButtons: ["Child"],
		},
		{ label: "depth 2 (=== maxTreeDepth 2)", depth: 2, expectedButtons: [] },
		{ label: "depth 3 (> maxTreeDepth 2)", depth: 3, expectedButtons: [] },
	])(
		"enforces maxTreeDepth threshold at $label",
		async ({ depth, expectedButtons }) => {
			await seedUIStore({
				etrees: new Map([
					[
						1,
						[
							pulsarity.ui.UIElementTreeEntry.create({
								elementId: 2,
								type: pulsarity.ui.UIElementType.ELEMENT_TYPE_ETREE,
							}),
						],
					],
					[
						2,
						[
							pulsarity.ui.UIElementTreeEntry.create({
								elementId: 20,
								type: pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON,
							}),
						],
					],
				]),
				buttons: new Map([
					[
						20,
						pulsarity.ui.UIButtonField.create({
							elementId: 20,
							text: "Child",
						}),
					],
				]),
			});

			wrapper = mount(ElementTree, {
				props: { id: 1, depth },
				global: { plugins: [pinia] },
			});

			const buttonTexts = wrapper
				.findAll('button[type="button"]')
				.map((button) => button.text());
			expect(buttonTexts).toStrictEqual(expectedButtons);
		},
	);

	it("renders nested ELEMENT_TYPE_ETREE recursively up to maxTreeDepth (2) and stops beyond it", async () => {
		await seedUIStore({
			etrees: new Map([
				[
					1,
					[
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 2,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_ETREE,
						}),
					],
				],
				[
					2,
					[
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 20,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON,
						}),
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 3,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_ETREE,
						}),
					],
				],
				[
					3,
					[
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 30,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON,
						}),
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 4,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_ETREE,
						}),
					],
				],
				[
					4,
					[
						pulsarity.ui.UIElementTreeEntry.create({
							elementId: 40,
							type: pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON,
						}),
					],
				],
			]),
			buttons: new Map([
				[20, pulsarity.ui.UIButtonField.create({ elementId: 20, text: "L1" })],
				[30, pulsarity.ui.UIButtonField.create({ elementId: 30, text: "L2" })],
				[40, pulsarity.ui.UIButtonField.create({ elementId: 40, text: "L3" })],
			]),
		});

		wrapper = mount(ElementTree, {
			props: { id: 1, depth: 0 },
			global: { plugins: [pinia] },
		});

		const buttonTexts = wrapper
			.findAll('button[type="button"]')
			.map((button) => button.text());
		expect(buttonTexts).toStrictEqual(["L1", "L2"]);
	});
});
