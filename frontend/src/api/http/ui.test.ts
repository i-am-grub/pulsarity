import { beforeEach, describe, expect, it, vi } from "vitest";
import { pulsarity } from "@/protobuf/pulsarity_pb";
import {
	getAllUIElements,
	getButtonFields,
	getETreeData,
	getETreeMappings,
	getMarkdownFields,
	getPages,
	getValueFields,
} from "./ui";

const fetchMock = vi.fn<typeof fetch>();

function protobufResponse(bytes: Uint8Array, status = 200): Response {
	const copy = new Uint8Array(new ArrayBuffer(bytes.byteLength));
	copy.set(bytes);
	return new Response(copy, { status });
}

describe("HTTP UI API", () => {
	beforeEach(() => {
		fetchMock.mockReset();
		vi.stubGlobal("fetch", fetchMock);
	});

	it("decodes dynamic UI pages and defaults omitted page fields", async () => {
		const bytes = pulsarity.ui.UIPages.encode({
			pages: [
				{ elementId: 1, parentName: "home", name: "custom" },
				{ elementId: 2, parentName: "admin", name: "tools" },
				{},
			],
		}).finish();
		fetchMock.mockResolvedValueOnce(protobufResponse(bytes));

		expect(await getPages()).toStrictEqual([
			{ elementId: 1, parentName: "home", name: "custom" },
			{ elementId: 2, parentName: "admin", name: "tools" },
			{ elementId: 0, parentName: "", name: "" },
		]);
	});

	it("returns an empty array when UIPages has no entries", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(pulsarity.ui.UIPages.encode({}).finish()),
		);

		expect(await getPages()).toStrictEqual([]);
	});

	it("decodes getETreeMappings preserving elementIds order and empty lists", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				pulsarity.ui.UIETreeMapping.encode({
					mapping: {
						home: { elementIds: [10, 0, 11] },
						empty_route: { elementIds: [] },
					},
				}).finish(),
			),
		);

		const mappings = await getETreeMappings();

		expect(mappings.get("home")).toStrictEqual([10, 0, 11]);
		expect(mappings.get("empty_route")).toStrictEqual([]);
	});

	it("decodes getETreeData including elementId 0, visibility, empty elements, and duplicate-ID override", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				pulsarity.ui.UIElementTrees.encode({
					etrees: [
						{ elementId: 0, visible: false, elements: [] },
						{
							elementId: 10,
							visible: false,
							elements: [
								{
									elementId: 100,
									type: pulsarity.ui.UIElementType.ELEMENT_TYPE_MARKDOWN,
								},
							],
						},
						{
							elementId: 10,
							visible: true,
							elements: [
								{
									elementId: 200,
									type: pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON,
								},
							],
						},
					],
				}).finish(),
			),
		);

		const etrees = await getETreeData();

		expect(etrees.get(0)?.visible).toBe(false);
		expect(etrees.get(0)?.elements).toStrictEqual([]);
		expect(etrees.get(10)?.visible).toBe(true);
		expect(etrees.get(10)?.elements).toHaveLength(1);
		expect(etrees.get(10)?.elements[0]?.elementId).toBe(200);
	});

	it("decodes getMarkdownFields including elementId 0 and duplicate-ID override", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				pulsarity.ui.UIMarkdownFields.encode({
					fields: [
						{ elementId: 0, text: "Zero" },
						{ elementId: 100, text: "# First" },
						{ elementId: 100, text: "# Updated" },
					],
				}).finish(),
			),
		);

		const markdown = await getMarkdownFields();

		expect(markdown.get(0)?.text).toBe("Zero");
		expect(markdown.get(100)?.text).toBe("# Updated");
	});

	it("decodes getButtonFields including elementId 0 and duplicate-ID override", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				pulsarity.ui.UIButtonFields.encode({
					fields: [
						{ elementId: 0, text: "Root" },
						{ elementId: 101, text: "Old" },
						{ elementId: 101, text: "Save" },
					],
				}).finish(),
			),
		);

		const buttons = await getButtonFields();

		expect(buttons.get(0)?.text).toBe("Root");
		expect(buttons.get(101)?.text).toBe("Save");
	});

	it("decodes getValueFields including elementId 0 and duplicate-ID override", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				pulsarity.ui.UIValueFields.encode({
					fields: [
						{
							elementId: 0,
							description: "Zero",
							fieldType: pulsarity.ui.FieldType.FIELD_TYPE_TEXT,
							visible: true,
						},
						{
							elementId: 102,
							description: "Stale",
							fieldType: pulsarity.ui.FieldType.FIELD_TYPE_NUMBER,
							visible: false,
						},
						{
							elementId: 102,
							description: "Laps",
							fieldType: pulsarity.ui.FieldType.FIELD_TYPE_NUMBER,
							visible: true,
						},
					],
				}).finish(),
			),
		);

		const values = await getValueFields();

		expect(values.get(0)?.description).toBe("Zero");
		expect(values.get(102)?.description).toBe("Laps");
		expect(values.get(102)?.visible).toBe(true);
	});

	it.each<{
		label: string;
		bytes: () => Uint8Array;
		call: () => Promise<{ readonly size: number }>;
	}>([
		{
			label: "getETreeMappings",
			bytes: () => pulsarity.ui.UIETreeMapping.encode({}).finish(),
			call: () => getETreeMappings(),
		},
		{
			label: "getETreeData",
			bytes: () => pulsarity.ui.UIElementTrees.encode({}).finish(),
			call: () => getETreeData(),
		},
		{
			label: "getMarkdownFields",
			bytes: () => pulsarity.ui.UIMarkdownFields.encode({}).finish(),
			call: () => getMarkdownFields(),
		},
		{
			label: "getButtonFields",
			bytes: () => pulsarity.ui.UIButtonFields.encode({}).finish(),
			call: () => getButtonFields(),
		},
		{
			label: "getValueFields",
			bytes: () => pulsarity.ui.UIValueFields.encode({}).finish(),
			call: () => getValueFields(),
		},
	])(
		"$label returns an empty Map for empty payloads",
		async ({ bytes, call }) => {
			fetchMock.mockResolvedValueOnce(protobufResponse(bytes()));

			const result = await call();
			expect(result.size).toBe(0);
		},
	);

	it("decodes a full combined UIData snapshot", async () => {
		const fullBytes = pulsarity.ui.UIData.encode({
			mappings: { mapping: { admin: { elementIds: [5] } } },
			etrees: {
				etrees: [
					{
						elementId: 5,
						elements: [
							{
								elementId: 6,
								type: pulsarity.ui.UIElementType.ELEMENT_TYPE_BUTTON,
							},
						],
					},
				],
			},
			markdown: { fields: [{ elementId: 7, text: "hi" }] },
			buttons: { fields: [{ elementId: 6, text: "Go" }] },
			values: { fields: [{ elementId: 8, description: "Name" }] },
		}).finish();
		fetchMock.mockResolvedValueOnce(protobufResponse(fullBytes));

		const snapshot = await getAllUIElements();

		expect(snapshot.mappings.get("admin")).toStrictEqual([5]);
		expect(snapshot.etrees.get(5)?.elements[0]?.elementId).toBe(6);
		expect(snapshot.markdown.get(7)?.text).toBe("hi");
		expect(snapshot.buttons.get(6)?.text).toBe("Go");
		expect(snapshot.values.get(8)?.description).toBe("Name");
	});

	it("returns empty maps when UIData submessages are omitted", async () => {
		const emptyBytes = pulsarity.ui.UIData.encode({}).finish();
		fetchMock.mockResolvedValueOnce(protobufResponse(emptyBytes));

		const emptySnapshot = await getAllUIElements();

		expect(emptySnapshot.mappings.size).toBe(0);
		expect(emptySnapshot.etrees.size).toBe(0);
		expect(emptySnapshot.markdown.size).toBe(0);
		expect(emptySnapshot.buttons.size).toBe(0);
		expect(emptySnapshot.values.size).toBe(0);
	});
});
