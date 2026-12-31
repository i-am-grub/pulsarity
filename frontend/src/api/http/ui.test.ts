import { create, fromBinary, toBinary } from "@bufbuild/protobuf";
import { TimestampSchema } from "@bufbuild/protobuf/wkt";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
	FieldType,
	UIButtonFieldsSchema,
	UIDataSchema,
	UIElementTreesSchema,
	UIElementType,
	UIETreeMappingSchema,
	UIMarkdownFieldsSchema,
	UIPagesSchema,
	UIValueFieldsSchema,
	UIValueUpdateRequestSchema,
} from "@/protobuf/ui_pb";
import type { HttpApiError } from "./client";
import {
	getAllUIElements,
	getButtonFields,
	getETreeData,
	getETreeMappings,
	getMarkdownFields,
	getPages,
	getValueFields,
	triggerUIButtonField,
	updateUIValueField,
	type UIValueUpdate,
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
		const bytes = toBinary(
			UIPagesSchema,
			create(UIPagesSchema, {
				pages: [
					{ elementId: 1, parentName: "home", name: "custom" },
					{ elementId: 2, parentName: "admin", name: "tools" },
					{},
				],
			}),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(bytes));

		expect(await getPages()).toStrictEqual([
			{ elementId: 1, parentName: "home", name: "custom", title: undefined },
			{ elementId: 2, parentName: "admin", name: "tools", title: undefined },
			{ elementId: 0, parentName: "", name: "", title: undefined },
		]);
	});

	it("returns an empty array when UIPages has no entries", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(toBinary(UIPagesSchema, create(UIPagesSchema))),
		);

		expect(await getPages()).toStrictEqual([]);
	});

	it("decodes getETreeMappings preserving elementIds order and empty lists", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				toBinary(
					UIETreeMappingSchema,
					create(UIETreeMappingSchema, {
						mapping: {
							home: { elementIds: [10, 0, 11] },
							empty_route: { elementIds: [] },
						},
					}),
				),
			),
		);

		const mappings = await getETreeMappings();

		expect(mappings.get("home")).toStrictEqual([10, 0, 11]);
		expect(mappings.get("empty_route")).toStrictEqual([]);
	});

	it("decodes getETreeData including elementId 0, visibility, empty elements, and duplicate-ID override", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				toBinary(
					UIElementTreesSchema,
					create(UIElementTreesSchema, {
						etrees: [
							{ elementId: 0, visible: false, elements: [] },
							{
								elementId: 10,
								visible: false,
								elements: [
									{
										elementId: 100,
										type: UIElementType.ELEMENT_TYPE_MARKDOWN,
									},
								],
							},
							{
								elementId: 10,
								visible: true,
								elements: [
									{
										elementId: 200,
										type: UIElementType.ELEMENT_TYPE_BUTTON,
									},
								],
							},
						],
					}),
				),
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
				toBinary(
					UIMarkdownFieldsSchema,
					create(UIMarkdownFieldsSchema, {
						fields: [
							{
								elementId: 0,
								text: { value: { case: "literal", value: "Zero" } },
							},
							{
								elementId: 100,
								text: { value: { case: "literal", value: "# First" } },
							},
							{
								elementId: 100,
								text: { value: { case: "literal", value: "# Updated" } },
							},
						],
					}),
				),
			),
		);

		const markdown = await getMarkdownFields();

		expect(markdown.get(0)?.text?.value).toStrictEqual({
			case: "literal",
			value: "Zero",
		});
		expect(markdown.get(100)?.text?.value).toStrictEqual({
			case: "literal",
			value: "# Updated",
		});
	});

	it("decodes getButtonFields including elementId 0 and duplicate-ID override", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				toBinary(
					UIButtonFieldsSchema,
					create(UIButtonFieldsSchema, {
						fields: [
							{
								elementId: 0,
								text: { value: { case: "literal", value: "Root" } },
							},
							{
								elementId: 101,
								text: { value: { case: "literal", value: "Old" } },
							},
							{
								elementId: 101,
								text: { value: { case: "literal", value: "Save" } },
							},
						],
					}),
				),
			),
		);

		const buttons = await getButtonFields();

		expect(buttons.get(0)?.text?.value).toStrictEqual({
			case: "literal",
			value: "Root",
		});
		expect(buttons.get(101)?.text?.value).toStrictEqual({
			case: "literal",
			value: "Save",
		});
	});

	it("decodes getValueFields including elementId 0, constraints, and duplicate-ID override", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				toBinary(
					UIValueFieldsSchema,
					create(UIValueFieldsSchema, {
						fields: [
							{
								elementId: 0,
								label: { value: { case: "literal", value: "Zero" } },
								description: { value: { case: "literal", value: "Zero help" } },
								fieldType: FieldType.TEXT,
								visible: true,
								value: {
									case: "text",
									value: { value: "abc", maxLength: 10 },
								},
							},
							{
								elementId: 102,
								label: { value: { case: "literal", value: "Stale" } },
								fieldType: FieldType.NUMBER,
								visible: false,
							},
							{
								elementId: 102,
								label: { value: { case: "literal", value: "Laps" } },
								description: {
									value: { case: "literal", value: "Target lap count" },
								},
								disabled: true,
								fieldType: FieldType.NUMBER,
								visible: true,
								value: {
									case: "number",
									value: {
										value: 3,
										min: 1,
										max: 50,
										step: 1,
										integerOnly: true,
									},
								},
							},
						],
					}),
				),
			),
		);

		const values = await getValueFields();

		expect(values.get(0)?.label?.value).toStrictEqual({
			case: "literal",
			value: "Zero",
		});
		expect(values.get(0)?.description?.value).toStrictEqual({
			case: "literal",
			value: "Zero help",
		});
		expect(values.get(102)?.label?.value).toStrictEqual({
			case: "literal",
			value: "Laps",
		});
		expect(values.get(102)?.description?.value).toStrictEqual({
			case: "literal",
			value: "Target lap count",
		});
		expect(values.get(102)?.disabled).toBe(true);
		expect(values.get(102)?.visible).toBe(true);
	});

	it.each<{
		label: string;
		bytes: () => Uint8Array;
		call: () => Promise<{ readonly size: number }>;
	}>([
		{
			label: "getETreeMappings",
			bytes: () => toBinary(UIETreeMappingSchema, create(UIETreeMappingSchema)),
			call: () => getETreeMappings(),
		},
		{
			label: "getETreeData",
			bytes: () => toBinary(UIElementTreesSchema, create(UIElementTreesSchema)),
			call: () => getETreeData(),
		},
		{
			label: "getMarkdownFields",
			bytes: () =>
				toBinary(UIMarkdownFieldsSchema, create(UIMarkdownFieldsSchema)),
			call: () => getMarkdownFields(),
		},
		{
			label: "getButtonFields",
			bytes: () => toBinary(UIButtonFieldsSchema, create(UIButtonFieldsSchema)),
			call: () => getButtonFields(),
		},
		{
			label: "getValueFields",
			bytes: () => toBinary(UIValueFieldsSchema, create(UIValueFieldsSchema)),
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
		const fullBytes = toBinary(
			UIDataSchema,
			create(UIDataSchema, {
				mappings: { mapping: { admin: { elementIds: [5] } } },
				etrees: {
					etrees: [
						{
							elementId: 5,
							elements: [
								{
									elementId: 6,
									type: UIElementType.ELEMENT_TYPE_BUTTON,
								},
							],
						},
					],
				},
				markdown: {
					fields: [
						{ elementId: 7, text: { value: { case: "literal", value: "hi" } } },
					],
				},
				buttons: {
					fields: [
						{ elementId: 6, text: { value: { case: "literal", value: "Go" } } },
					],
				},
				values: {
					fields: [
						{
							elementId: 8,
							label: { value: { case: "literal", value: "Name" } },
						},
					],
				},
			}),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(fullBytes));

		const snapshot = await getAllUIElements();

		expect(snapshot.mappings.get("admin")).toStrictEqual([5]);
		expect(snapshot.etrees.get(5)?.elements[0]?.elementId).toBe(6);
		expect(snapshot.markdown.get(7)?.text?.value).toStrictEqual({
			case: "literal",
			value: "hi",
		});
		expect(snapshot.buttons.get(6)?.text?.value).toStrictEqual({
			case: "literal",
			value: "Go",
		});
		expect(snapshot.values.get(8)?.label?.value).toStrictEqual({
			case: "literal",
			value: "Name",
		});
	});

	it("returns empty maps when UIData submessages are omitted", async () => {
		const emptyBytes = toBinary(UIDataSchema, create(UIDataSchema));
		fetchMock.mockResolvedValueOnce(protobufResponse(emptyBytes));

		const emptySnapshot = await getAllUIElements();

		expect(emptySnapshot.mappings.size).toBe(0);
		expect(emptySnapshot.etrees.size).toBe(0);
		expect(emptySnapshot.markdown.size).toBe(0);
		expect(emptySnapshot.buttons.size).toBe(0);
		expect(emptySnapshot.values.size).toBe(0);
	});

	it.each<{ label: string; elementId: number; update: UIValueUpdate }>([
		{
			label: "text (id 0)",
			elementId: 0,
			update: { kind: "text", value: "alpha" },
		},
		{
			label: "boolean",
			elementId: 1,
			update: { kind: "boolean", value: true },
		},
		{
			label: "number",
			elementId: 2,
			update: { kind: "number", value: 42.5 },
		},
		{
			label: "datetime",
			elementId: 3,
			update: {
				kind: "datetime",
				value: create(TimestampSchema, { seconds: 1000n, nanos: 0 }),
			},
		},
		{
			label: "optionId",
			elementId: 4,
			update: { kind: "optionId", value: 2 },
		},
		{
			label: "customValue",
			elementId: 5,
			update: { kind: "customValue", value: "/dev/ttyUSB0" },
		},
	])(
		"updateUIValueField encodes $label and posts protobuf",
		async ({ elementId, update }) => {
			fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));

			await updateUIValueField(elementId, update);

			expect(fetchMock).toHaveBeenCalledTimes(1);
			const [url, init] = fetchMock.mock.calls[0] ?? [];
			expect(url).toBe(`/api/value-fields/${String(elementId)}`);
			expect(init?.method).toBe("POST");
			const decoded = fromBinary(
				UIValueUpdateRequestSchema,
				init?.body as Uint8Array,
			);
			expect(decoded.update.case).toBe(update.kind);
		},
	);

	it("updateUIValueField propagates 422 validation errors", async () => {
		fetchMock.mockResolvedValueOnce(
			new Response("Gain must be <= 100", { status: 422 }),
		);

		await expect(
			updateUIValueField(10, { kind: "number", value: 200 }),
		).rejects.toMatchObject({
			status: 422,
			message: "Gain must be <= 100",
		} satisfies Partial<HttpApiError>);
	});

	it("triggerUIButtonField posts to trigger endpoint and propagates errors", async () => {
		fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
		await triggerUIButtonField(0);
		expect(fetchMock).toHaveBeenCalledWith(
			"/api/button-fields/0/trigger",
			expect.objectContaining({ method: "POST" }),
		);

		fetchMock.mockResolvedValueOnce(
			new Response("Button is disabled", { status: 422 }),
		);
		await expect(triggerUIButtonField(7)).rejects.toThrow("Button is disabled");
	});
});
