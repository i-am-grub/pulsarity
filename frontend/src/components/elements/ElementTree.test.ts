import { create } from "@bufbuild/protobuf";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia, type Pinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type * as httpApi from "@/api/http";
import {
	getAllUIElements,
	HttpApiError,
	HttpErrorCode,
	triggerUIButtonField,
	updateUIValueField,
	type UIData,
} from "@/api/http";
import {
	FieldType,
	UIButtonFieldSchema,
	type UIElementTree,
	type UIElementTreeEntry,
	UIElementTreeEntrySchema,
	UIElementTreeSchema,
	UIElementType,
	UIElementUpdateSchema,
	UIMarkdownFieldSchema,
	UIValueFieldSchema,
} from "@/protobuf/ui_pb";
import { useUIElementStore } from "@/stores/ui_elements";
import ElementTree from "./ElementTree.vue";
import ElementTreeContainer from "./ElementTreeContainer.vue";

vi.mock("@/api/http", async (importOriginal) => {
	const actual = await importOriginal<typeof httpApi>();
	return {
		...actual,
		getAllUIElements: vi.fn(),
		updateUIValueField: vi.fn(),
		triggerUIButtonField: vi.fn(),
	};
});

const mockedGetAllUIElements = vi.mocked(getAllUIElements);
const mockedUpdateUIValueField = vi.mocked(updateUIValueField);
const mockedTriggerUIButtonField = vi.mocked(triggerUIButtonField);

function makeTree(
	elementId: number,
	entries: readonly UIElementTreeEntry[],
	visible = true,
	label?: string,
): UIElementTree {
	return create(UIElementTreeSchema, {
		elementId,
		visible,
		elements: [...entries],
		label:
			label !== undefined
				? { value: { case: "literal", value: label } }
				: undefined,
	});
}

function makeEntry(elementId: number, type: UIElementType): UIElementTreeEntry {
	return create(UIElementTreeEntrySchema, { elementId, type });
}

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

	it("renders only visible loaded entries inside a root section and ignores unloaded, hidden, or unknown entries", async () => {
		await seedUIStore({
			etrees: new Map([
				[
					1,
					makeTree(1, [
						makeEntry(10, UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(11, UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(12, UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(13, UIElementType.ELEMENT_TYPE_VALUE),
						makeEntry(14, UIElementType.ELEMENT_TYPE_VALUE),
						makeEntry(15, UIElementType.ELEMENT_TYPE_UNKNOWN),
						makeEntry(16, UIElementType.ELEMENT_TYPE_MARKDOWN),
						makeEntry(17, UIElementType.ELEMENT_TYPE_MARKDOWN),
						makeEntry(18, UIElementType.ELEMENT_TYPE_ETREE),
					]),
				],
			]),
			markdown: new Map([
				[
					16,
					create(UIMarkdownFieldSchema, {
						elementId: 16,
						visible: true,
						text: { value: { case: "literal", value: "Hello Markdown" } },
					}),
				],
				[
					17,
					create(UIMarkdownFieldSchema, {
						elementId: 17,
						visible: false,
						text: { value: { case: "literal", value: "Hidden Markdown" } },
					}),
				],
			]),
			buttons: new Map([
				[
					10,
					create(UIButtonFieldSchema, {
						elementId: 10,
						visible: true,
						text: { value: { case: "literal", value: "Start Race" } },
					}),
				],
				[
					12,
					create(UIButtonFieldSchema, {
						elementId: 12,
						visible: false,
						text: { value: { case: "literal", value: "Hidden Button" } },
					}),
				],
			]),
			values: new Map([
				[
					13,
					create(UIValueFieldSchema, {
						elementId: 13,
						label: { value: { case: "literal", value: "Race Name" } },
						value: { case: "text", value: { value: "Finals" } },
						fieldType: FieldType.TEXT,
						visible: true,
					}),
				],
				[
					14,
					create(UIValueFieldSchema, {
						elementId: 14,
						label: { value: { case: "literal", value: "Hidden Value" } },
						value: { case: "text", value: { value: "Secret" } },
						fieldType: FieldType.TEXT,
						visible: false,
					}),
				],
			]),
		});

		wrapper = mount(ElementTree, {
			props: { id: 1 },
			global: { plugins: [pinia] },
		});

		expect(wrapper.find("section").exists()).toBe(true);
		expect(wrapper.find("fieldset").exists()).toBe(false);

		const buttons = wrapper.findAll('button[type="button"]');
		expect(buttons).toHaveLength(1);
		expect(buttons[0]?.text()).toBe("Start Race");

		expect(wrapper.findAll('input[type="text"]')).toHaveLength(1);
		expect(wrapper.text()).toContain("Hello Markdown");
		expect(wrapper.text()).not.toContain("Hidden Markdown");
		expect(wrapper.text()).not.toContain("Hidden Button");
	});

	it.each([
		{
			label: { value: { case: "literal", value: "missing tree ID" } },
			id: 999,
		},
		{
			label: { value: { case: "literal", value: "empty tree entry list" } },
			id: 50,
		},
		{
			label: {
				value: { case: "literal", value: "hidden tree (visible: false)" },
			},
			id: 51,
		},
	])("renders nothing for $label", async ({ id }) => {
		await seedUIStore({
			etrees: new Map([
				[50, makeTree(50, [], true)],
				[
					51,
					makeTree(
						51,
						[makeEntry(60, UIElementType.ELEMENT_TYPE_BUTTON)],
						false,
					),
				],
			]),
			buttons: new Map([
				[
					60,
					create(UIButtonFieldSchema, {
						elementId: 60,
						visible: true,
						text: {
							value: { case: "literal", value: "Invisible Tree Button" },
						},
					}),
				],
			]),
		});

		wrapper = mount(ElementTree, {
			props: { id },
			global: { plugins: [pinia] },
		});

		expect(wrapper.findAll("*")).toHaveLength(0);
	});

	it("renders depth 0 as section, depth 1 as fieldset, labels as h2/legend, and stops beyond MAX_TREE_DEPTH (1)", async () => {
		await seedUIStore({
			etrees: new Map([
				[
					1,
					makeTree(
						1,
						[
							makeEntry(10, UIElementType.ELEMENT_TYPE_BUTTON),
							makeEntry(2, UIElementType.ELEMENT_TYPE_ETREE),
							makeEntry(99, UIElementType.ELEMENT_TYPE_ETREE),
						],
						true,
						"Timer 1",
					),
				],
				[
					2,
					makeTree(
						2,
						[
							makeEntry(20, UIElementType.ELEMENT_TYPE_BUTTON),
							makeEntry(3, UIElementType.ELEMENT_TYPE_ETREE),
						],
						true,
						"Node 1",
					),
				],
				[3, makeTree(3, [makeEntry(30, UIElementType.ELEMENT_TYPE_BUTTON)])],
				[
					99,
					makeTree(
						99,
						[makeEntry(90, UIElementType.ELEMENT_TYPE_BUTTON)],
						false,
					),
				],
			]),
			buttons: new Map([
				[
					10,
					create(UIButtonFieldSchema, {
						elementId: 10,
						visible: true,
						text: { value: { case: "literal", value: "Root" } },
					}),
				],
				[
					20,
					create(UIButtonFieldSchema, {
						elementId: 20,
						visible: true,
						text: { value: { case: "literal", value: "Group" } },
					}),
				],
				[
					30,
					create(UIButtonFieldSchema, {
						elementId: 30,
						visible: true,
						text: { value: { case: "literal", value: "Too Deep" } },
					}),
				],
				[
					90,
					create(UIButtonFieldSchema, {
						elementId: 90,
						visible: true,
						text: { value: { case: "literal", value: "Hidden Subtree" } },
					}),
				],
			]),
		});

		wrapper = mount(ElementTree, {
			props: { id: 1 },
			global: { plugins: [pinia] },
		});

		const section = wrapper.get("section");
		const heading = wrapper.get("section > h2");
		expect(wrapper.findAll("section")).toHaveLength(1);
		expect(wrapper.findAll("fieldset")).toHaveLength(1);
		expect(heading.text()).toBe("Timer 1");
		expect(heading.attributes("id")).toMatch(/.+/);
		expect(section.attributes("aria-labelledby")).toBe(
			heading.attributes("id"),
		);
		expect(wrapper.get("fieldset > legend").text()).toBe("Node 1");

		const buttonTexts = wrapper
			.findAll('button[type="button"]')
			.map((button) => button.text());
		expect(buttonTexts).toStrictEqual(["Root", "Group"]);
	});

	it("prevents infinite recursion when an element tree references itself", async () => {
		await seedUIStore({
			etrees: new Map([
				[
					1,
					makeTree(1, [
						makeEntry(10, UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(1, UIElementType.ELEMENT_TYPE_ETREE),
					]),
				],
			]),
			buttons: new Map([
				[
					10,
					create(UIButtonFieldSchema, {
						elementId: 10,
						visible: true,
						text: { value: { case: "literal", value: "Self Safe" } },
					}),
				],
			]),
		});

		wrapper = mount(ElementTree, {
			props: { id: 1 },
			global: { plugins: [pinia] },
		});

		const buttons = wrapper.findAll('button[type="button"]');
		expect(buttons).toHaveLength(1);
		expect(buttons[0]?.text()).toBe("Self Safe");
	});

	it("renders duplicate element entries in the same tree without dropping entries", async () => {
		await seedUIStore({
			etrees: new Map([
				[
					1,
					makeTree(1, [
						makeEntry(10, UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(10, UIElementType.ELEMENT_TYPE_BUTTON),
					]),
				],
			]),
			buttons: new Map([
				[
					10,
					create(UIButtonFieldSchema, {
						elementId: 10,
						visible: true,
						text: { value: { case: "literal", value: "Repeat" } },
					}),
				],
			]),
		});

		wrapper = mount(ElementTree, {
			props: { id: 1 },
			global: { plugins: [pinia] },
		});

		expect(wrapper.findAll('button[type="button"]')).toHaveLength(2);
	});

	it("submits value updates and button triggers with pending state and inline errors", async () => {
		mockedUpdateUIValueField.mockReset();
		mockedTriggerUIButtonField.mockReset();

		await seedUIStore({
			etrees: new Map([
				[
					1,
					makeTree(1, [
						makeEntry(10, UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(13, UIElementType.ELEMENT_TYPE_VALUE),
					]),
				],
			]),
			buttons: new Map([
				[
					10,
					create(UIButtonFieldSchema, {
						elementId: 10,
						visible: true,
						text: { value: { case: "literal", value: "Calibrate" } },
					}),
				],
			]),
			values: new Map([
				[
					13,
					create(UIValueFieldSchema, {
						elementId: 13,
						label: { value: { case: "literal", value: "Gain" } },
						fieldType: FieldType.NUMBER,
						visible: true,
						value: { case: "number", value: { value: 10 } },
					}),
				],
			]),
		});

		let resolveButton!: () => void;
		mockedTriggerUIButtonField.mockImplementationOnce(
			() =>
				new Promise<void>((resolve) => {
					resolveButton = resolve;
				}),
		);
		mockedUpdateUIValueField.mockRejectedValueOnce(
			new HttpApiError(HttpErrorCode.HTTP_ERROR, 422, "Gain must be <= 100"),
		);

		wrapper = mount(ElementTree, {
			props: { id: 1 },
			global: { plugins: [pinia] },
		});

		const button = wrapper.get('button[type="button"]');
		await button.trigger("click");
		expect((button.element as HTMLButtonElement).disabled).toBe(true);
		resolveButton();
		await flushPromises();
		expect((button.element as HTMLButtonElement).disabled).toBe(false);
		expect(mockedTriggerUIButtonField).toHaveBeenCalledWith(10);

		const input = wrapper.get('input[type="number"]');
		(input.element as HTMLInputElement).value = "200";
		await input.trigger("change");
		await flushPromises();

		expect(mockedUpdateUIValueField).toHaveBeenCalledWith(13, {
			kind: "number",
			value: 200,
		});
		expect(wrapper.get('[role="alert"]').text()).toBe("Gain must be <= 100");

		// A subsequent store update clears the stale error message
		useUIElementStore(pinia).applyElementUpdate(
			create(UIElementUpdateSchema, {
				elementType: UIElementType.ELEMENT_TYPE_VALUE,
				elementId: 13,
				field: {
					case: "value",
					value: {
						elementId: 13,
						label: { value: { case: "literal", value: "Gain" } },
						fieldType: FieldType.NUMBER,
						visible: true,
						value: { case: "number", value: { value: 50 } },
					},
				},
			}),
		);
		await flushPromises();
		expect(wrapper.find('[role="alert"]').exists()).toBe(false);
	});
});

describe("ElementTreeContainer.vue", () => {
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

	it("renders only visible root trees for the given elementKey", async () => {
		mockedGetAllUIElements.mockResolvedValueOnce({
			mappings: new Map([["admin", [1, 2, 999]]]),
			etrees: new Map([
				[
					1,
					makeTree(1, [makeEntry(10, UIElementType.ELEMENT_TYPE_BUTTON)], true),
				],
				[
					2,
					makeTree(
						2,
						[makeEntry(20, UIElementType.ELEMENT_TYPE_BUTTON)],
						false,
					),
				],
			]),
			markdown: new Map(),
			buttons: new Map([
				[
					10,
					create(UIButtonFieldSchema, {
						elementId: 10,
						visible: true,
						text: { value: { case: "literal", value: "Visible Root" } },
					}),
				],
				[
					20,
					create(UIButtonFieldSchema, {
						elementId: 20,
						visible: true,
						text: { value: { case: "literal", value: "Hidden Root" } },
					}),
				],
			]),
			values: new Map(),
		});
		const store = useUIElementStore(pinia);
		await store.loadElementsFromServer();

		wrapper = mount(ElementTreeContainer, {
			props: { elementKey: "admin" },
			global: { plugins: [pinia] },
		});

		expect(wrapper.findAll("section")).toHaveLength(1);
		expect(
			wrapper.findAll('button[type="button"]').map((b) => b.text()),
		).toStrictEqual(["Visible Root"]);
	});

	it("renders nothing when elementKey is undefined or unmatched", () => {
		wrapper = mount(ElementTreeContainer, {
			props: { elementKey: undefined },
			global: { plugins: [pinia] },
		});

		expect(wrapper.findAll("*")).toHaveLength(0);
	});
});
