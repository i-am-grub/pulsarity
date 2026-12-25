import { mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia, type Pinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getAllUIElements, type UIData } from "@/api/http";
import { pulsarity } from "@/protobuf/pulsarity_pb";
import { useUIElementStore } from "@/stores/ui_elements";
import ElementTree from "./ElementTree.vue";
import ElementTreeContainer from "./ElementTreeContainer.vue";

vi.mock("@/api/http", () => ({
	getAllUIElements: vi.fn(),
}));

const mockedGetAllUIElements = vi.mocked(getAllUIElements);

function makeTree(
	elementId: number,
	entries: readonly pulsarity.ui.UIElementTreeEntry[],
	visible = true,
): pulsarity.ui.UIElementTree {
	return pulsarity.ui.UIElementTree.create({
		elementId,
		visible,
		elements: [...entries],
	});
}

function makeEntry(
	elementId: number,
	type: pulsarity.ui.UIElementType,
): pulsarity.ui.UIElementTreeEntry {
	return pulsarity.ui.UIElementTreeEntry.create({ elementId, type });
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
						makeEntry(10, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(11, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(12, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(13, pulsarity.ui.UIElementType.ELEMENT_TYPE_VALUE),
						makeEntry(14, pulsarity.ui.UIElementType.ELEMENT_TYPE_VALUE),
						makeEntry(15, pulsarity.ui.UIElementType.ELEMENT_TYPE_UNKNOWN),
						makeEntry(16, pulsarity.ui.UIElementType.ELEMENT_TYPE_MARKDOWN),
						makeEntry(17, pulsarity.ui.UIElementType.ELEMENT_TYPE_MARKDOWN),
						makeEntry(18, pulsarity.ui.UIElementType.ELEMENT_TYPE_ETREE),
					]),
				],
			]),
			markdown: new Map([
				[
					16,
					pulsarity.ui.UIMarkdownField.create({
						elementId: 16,
						visible: true,
						text: "Hello Markdown",
					}),
				],
				[
					17,
					pulsarity.ui.UIMarkdownField.create({
						elementId: 17,
						visible: false,
						text: "Hidden Markdown",
					}),
				],
			]),
			buttons: new Map([
				[
					10,
					pulsarity.ui.UIButtonField.create({
						elementId: 10,
						visible: true,
						text: "Start Race",
					}),
				],
				[
					12,
					pulsarity.ui.UIButtonField.create({
						elementId: 12,
						visible: false,
						text: "Hidden Button",
					}),
				],
			]),
			values: new Map([
				[
					13,
					pulsarity.ui.UIValueField.create({
						elementId: 13,
						description: "Race Name",
						text: "Finals",
						fieldType: pulsarity.ui.FieldType.FIELD_TYPE_TEXT,
						visible: true,
					}),
				],
				[
					14,
					pulsarity.ui.UIValueField.create({
						elementId: 14,
						description: "Hidden Value",
						text: "Secret",
						fieldType: pulsarity.ui.FieldType.FIELD_TYPE_TEXT,
						visible: false,
					}),
				],
			]),
		});

		wrapper = mount(ElementTree, {
			props: { id: 1 },
			global: { plugins: [pinia] },
		});

		expect(wrapper.find('section.element-tree[data-depth="0"]').exists()).toBe(
			true,
		);

		const buttons = wrapper.findAll('button[type="button"]');
		expect(buttons).toHaveLength(1);
		expect(buttons[0]?.text()).toBe("Start Race");

		expect(wrapper.findAll('input[type="text"]')).toHaveLength(1);
		expect(wrapper.text()).toContain("Hello Markdown");
		expect(wrapper.text()).not.toContain("Hidden Markdown");
		expect(wrapper.text()).not.toContain("Hidden Button");
	});

	it.each([
		{ label: "missing tree ID", id: 999 },
		{ label: "empty tree entry list", id: 50 },
		{ label: "hidden tree (visible: false)", id: 51 },
	])("renders nothing for $label", async ({ id }) => {
		await seedUIStore({
			etrees: new Map([
				[50, makeTree(50, [], true)],
				[
					51,
					makeTree(
						51,
						[makeEntry(60, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON)],
						false,
					),
				],
			]),
			buttons: new Map([
				[
					60,
					pulsarity.ui.UIButtonField.create({
						elementId: 60,
						visible: true,
						text: "Invisible Tree Button",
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

	it("renders depth 0 as section, depth 1 as fieldset, and stops beyond MAX_TREE_DEPTH (1)", async () => {
		await seedUIStore({
			etrees: new Map([
				[
					1,
					makeTree(1, [
						makeEntry(10, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(2, pulsarity.ui.UIElementType.ELEMENT_TYPE_ETREE),
						makeEntry(99, pulsarity.ui.UIElementType.ELEMENT_TYPE_ETREE),
					]),
				],
				[
					2,
					makeTree(2, [
						makeEntry(20, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(3, pulsarity.ui.UIElementType.ELEMENT_TYPE_ETREE),
					]),
				],
				[
					3,
					makeTree(3, [
						makeEntry(30, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON),
					]),
				],
				[
					99,
					makeTree(
						99,
						[makeEntry(90, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON)],
						false,
					),
				],
			]),
			buttons: new Map([
				[
					10,
					pulsarity.ui.UIButtonField.create({
						elementId: 10,
						visible: true,
						text: "Root",
					}),
				],
				[
					20,
					pulsarity.ui.UIButtonField.create({
						elementId: 20,
						visible: true,
						text: "Group",
					}),
				],
				[
					30,
					pulsarity.ui.UIButtonField.create({
						elementId: 30,
						visible: true,
						text: "Too Deep",
					}),
				],
				[
					90,
					pulsarity.ui.UIButtonField.create({
						elementId: 90,
						visible: true,
						text: "Hidden Subtree",
					}),
				],
			]),
		});

		wrapper = mount(ElementTree, {
			props: { id: 1 },
			global: { plugins: [pinia] },
		});

		expect(wrapper.find('section.element-tree[data-depth="0"]').exists()).toBe(
			true,
		);
		expect(wrapper.find('fieldset.element-tree[data-depth="1"]').exists()).toBe(
			true,
		);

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
						makeEntry(10, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(1, pulsarity.ui.UIElementType.ELEMENT_TYPE_ETREE),
					]),
				],
			]),
			buttons: new Map([
				[
					10,
					pulsarity.ui.UIButtonField.create({
						elementId: 10,
						visible: true,
						text: "Self Safe",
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
						makeEntry(10, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON),
						makeEntry(10, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON),
					]),
				],
			]),
			buttons: new Map([
				[
					10,
					pulsarity.ui.UIButtonField.create({
						elementId: 10,
						visible: true,
						text: "Repeat",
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
					makeTree(
						1,
						[makeEntry(10, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON)],
						true,
					),
				],
				[
					2,
					makeTree(
						2,
						[makeEntry(20, pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON)],
						false,
					),
				],
			]),
			markdown: new Map(),
			buttons: new Map([
				[
					10,
					pulsarity.ui.UIButtonField.create({
						elementId: 10,
						visible: true,
						text: "Visible Root",
					}),
				],
				[
					20,
					pulsarity.ui.UIButtonField.create({
						elementId: 20,
						visible: true,
						text: "Hidden Root",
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

		expect(wrapper.find(".element-tree-container").exists()).toBe(true);
		expect(
			wrapper.findAll('section.element-tree[data-depth="0"]'),
		).toHaveLength(1);
		expect(
			wrapper.findAll('button[type="button"]').map((b) => b.text()),
		).toStrictEqual(["Visible Root"]);
	});

	it("renders nothing when elementKey is undefined or unmatched", () => {
		wrapper = mount(ElementTreeContainer, {
			props: { elementKey: undefined },
			global: { plugins: [pinia] },
		});

		expect(wrapper.find(".element-tree-container").exists()).toBe(false);
	});
});
