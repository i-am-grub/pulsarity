import { create } from "@bufbuild/protobuf";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { getAllUIElements, type UIData } from "@/api/http";
import {
	UIButtonFieldSchema,
	UIElementTreeEntrySchema,
	UIElementTreeSchema,
	UIElementType,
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
					text: `md-${String(id)}`,
				}),
			],
		]),
		buttons: new Map([
			[
				id + 2,
				create(UIButtonFieldSchema, {
					elementId: id + 2,
					text: `btn-${String(id)}`,
				}),
			],
		]),
		values: new Map([
			[
				id + 3,
				create(UIValueFieldSchema, {
					elementId: id + 3,
					description: `val-${String(id)}`,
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

	it("empties all 5 maps on clear()", async () => {
		const store = useUIElementStore();
		mockedGetAllUIElements.mockResolvedValueOnce(makeSnapshot(10, "home"));
		await store.loadElementsFromServer();

		store.clear();

		expect(store.elementTreeMapping.size).toBe(0);
		expect(store.elementTreeValues.size).toBe(0);
		expect(store.markdownFields.size).toBe(0);
		expect(store.buttonFields.size).toBe(0);
		expect(store.valueFields.size).toBe(0);
	});
});
