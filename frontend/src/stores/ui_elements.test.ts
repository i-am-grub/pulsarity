import { create } from "@bufbuild/protobuf";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { getAllUIElements, type UIData } from "@/api/http";
import {
	UIButtonFieldSchema,
	UIElementTreeEntrySchema,
	UIElementTreeSchema,
	UIElementType,
	UIElementUpdateSchema,
	UIETreeMappingUpdateSchema,
	UIMarkdownFieldSchema,
	UIValueFieldSchema,
} from "@/protobuf/ui_pb";
import { useUIElementStore } from "./ui_elements";

vi.mock("@/api/http", () => ({
	getAllUIElements: vi.fn(),
}));

const mockedGetAllUIElements = vi.mocked(getAllUIElements);

function makeSnapshot(id: number, route: string): UIData {
	return {
		mappings: new Map([[route, [id]]]),
		etrees: new Map([
			[
				id,
				create(UIElementTreeSchema, {
					elementId: id,
					visible: true,
					elements: [
						create(UIElementTreeEntrySchema, {
							elementId: id + 1,
							type: UIElementType.ELEMENT_TYPE_MARKDOWN,
						}),
					],
				}),
			],
		]),
		markdown: new Map([
			[
				id + 1,
				create(UIMarkdownFieldSchema, {
					elementId: id + 1,
					text: { value: { case: "literal", value: `md-${String(id)}` } },
				}),
			],
		]),
		buttons: new Map([
			[
				id + 2,
				create(UIButtonFieldSchema, {
					elementId: id + 2,
					text: { value: { case: "literal", value: `btn-${String(id)}` } },
				}),
			],
		]),
		values: new Map([
			[
				id + 3,
				create(UIValueFieldSchema, {
					elementId: id + 3,
					label: { value: { case: "literal", value: `val-${String(id)}` } },
				}),
			],
		]),
	};
}

describe("useUIElementStore", () => {
	beforeEach(() => {
		setActivePinia(createPinia());
	});

	it("replaces all 5 element maps on loadElementsFromServer and drops stale keys", async () => {
		const store = useUIElementStore();
		mockedGetAllUIElements.mockResolvedValueOnce(makeSnapshot(10, "home"));

		await store.loadElementsFromServer();
		expect(store.elementTreeMapping.get("home")).toStrictEqual([10]);
		expect(store.elementTreeValues.has(10)).toBe(true);
		expect(store.markdownFields.has(11)).toBe(true);
		expect(store.buttonFields.has(12)).toBe(true);
		expect(store.valueFields.has(13)).toBe(true);

		mockedGetAllUIElements.mockResolvedValueOnce(makeSnapshot(20, "admin"));
		await store.loadElementsFromServer();

		expect(store.elementTreeMapping.has("home")).toBe(false);
		expect(store.elementTreeMapping.get("admin")).toStrictEqual([20]);
		expect(store.elementTreeValues.has(10)).toBe(false);
		expect(store.elementTreeValues.has(20)).toBe(true);
		expect(store.markdownFields.has(11)).toBe(false);
		expect(store.markdownFields.has(21)).toBe(true);
		expect(store.buttonFields.has(22)).toBe(true);
		expect(store.valueFields.has(23)).toBe(true);
	});

	it("swallows AbortError without clearing existing state", async () => {
		const store = useUIElementStore();
		mockedGetAllUIElements.mockResolvedValueOnce(makeSnapshot(10, "home"));
		await store.loadElementsFromServer();

		mockedGetAllUIElements.mockRejectedValueOnce(
			new DOMException("Aborted", "AbortError"),
		);

		await expect(store.loadElementsFromServer()).resolves.toBeUndefined();
		expect(store.elementTreeMapping.get("home")).toStrictEqual([10]);
	});

	it("rethrows non-abort errors without clearing existing state", async () => {
		const store = useUIElementStore();
		mockedGetAllUIElements.mockResolvedValueOnce(makeSnapshot(10, "home"));
		await store.loadElementsFromServer();

		mockedGetAllUIElements.mockRejectedValueOnce(new Error("server failure"));

		await expect(store.loadElementsFromServer()).rejects.toThrow(
			"server failure",
		);
		expect(store.elementTreeMapping.get("home")).toStrictEqual([10]);
	});

	it("empties all 5 maps and resets isLoaded on clear()", async () => {
		const store = useUIElementStore();
		expect(store.isLoaded).toBe(false);

		mockedGetAllUIElements.mockResolvedValueOnce(makeSnapshot(10, "home"));
		await store.loadElementsFromServer();
		expect(store.isLoaded).toBe(true);

		store.clear();

		expect(store.isLoaded).toBe(false);
		expect(store.elementTreeMapping.size).toBe(0);
		expect(store.elementTreeValues.size).toBe(0);
		expect(store.markdownFields.size).toBe(0);
		expect(store.buttonFields.size).toBe(0);
		expect(store.valueFields.size).toBe(0);
	});

	it("applies incremental element updates and removals via applyElementUpdate", () => {
		const store = useUIElementStore();

		store.applyElementUpdate(
			create(UIElementUpdateSchema, {
				elementType: UIElementType.ELEMENT_TYPE_ETREE,
				elementId: 1,
				field: {
					case: "etree",
					value: {
						elementId: 1,
						visible: true,
						label: { value: { case: "literal", value: "Timer" } },
					},
				},
			}),
		);
		store.applyElementUpdate(
			create(UIElementUpdateSchema, {
				elementType: UIElementType.ELEMENT_TYPE_MARKDOWN,
				elementId: 2,
				field: {
					case: "markdown",
					value: {
						elementId: 2,
						visible: true,
						text: { value: { case: "literal", value: "Hello" } },
					},
				},
			}),
		);
		store.applyElementUpdate(
			create(UIElementUpdateSchema, {
				elementType: UIElementType.ELEMENT_TYPE_BUTTON,
				elementId: 3,
				field: {
					case: "button",
					value: {
						elementId: 3,
						visible: true,
						text: { value: { case: "literal", value: "Run" } },
					},
				},
			}),
		);
		store.applyElementUpdate(
			create(UIElementUpdateSchema, {
				elementType: UIElementType.ELEMENT_TYPE_VALUE,
				elementId: 4,
				field: {
					case: "value",
					value: {
						elementId: 4,
						visible: true,
						label: { value: { case: "literal", value: "Gain" } },
					},
				},
			}),
		);

		expect(store.elementTreeValues.get(1)?.label?.value).toStrictEqual({
			case: "literal",
			value: "Timer",
		});
		expect(store.markdownFields.get(2)?.text?.value).toStrictEqual({
			case: "literal",
			value: "Hello",
		});
		expect(store.buttonFields.get(3)?.text?.value).toStrictEqual({
			case: "literal",
			value: "Run",
		});
		expect(store.valueFields.get(4)?.label?.value).toStrictEqual({
			case: "literal",
			value: "Gain",
		});

		for (const [elementType, elementId] of [
			[UIElementType.ELEMENT_TYPE_ETREE, 1],
			[UIElementType.ELEMENT_TYPE_MARKDOWN, 2],
			[UIElementType.ELEMENT_TYPE_BUTTON, 3],
			[UIElementType.ELEMENT_TYPE_VALUE, 4],
		] as const) {
			store.applyElementUpdate(
				create(UIElementUpdateSchema, {
					elementType,
					elementId,
					field: { case: "removed", value: true },
				}),
			);
		}

		expect(store.elementTreeValues.size).toBe(0);
		expect(store.markdownFields.size).toBe(0);
		expect(store.buttonFields.size).toBe(0);
		expect(store.valueFields.size).toBe(0);
	});

	it("applies and clears page mappings via applyMappingUpdate", () => {
		const store = useUIElementStore();

		store.applyMappingUpdate(
			create(UIETreeMappingUpdateSchema, {
				pageName: "",
				elementIds: [1],
			}),
		);
		expect(store.elementTreeMapping.size).toBe(0);

		store.applyMappingUpdate(
			create(UIETreeMappingUpdateSchema, {
				pageName: "timers",
				elementIds: [10, 20],
			}),
		);
		expect(store.elementTreeMapping.get("timers")).toStrictEqual([10, 20]);

		store.applyMappingUpdate(
			create(UIETreeMappingUpdateSchema, {
				pageName: "timers",
				elementIds: [],
			}),
		);
		expect(store.elementTreeMapping.has("timers")).toBe(false);
	});
});
