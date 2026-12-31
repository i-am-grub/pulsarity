import { create, fromBinary, toBinary } from "@bufbuild/protobuf";
import type { UIValueUpdate } from "@/components/elements/types";
import {
	type LocalizedText,
	type UIButtonField,
	type UIButtonFields,
	UIButtonFieldsSchema,
	UIDataSchema,
	type UIElementTree,
	type UIElementTrees,
	UIElementTreesSchema,
	type UIETreeMapping,
	UIETreeMappingSchema,
	type UIMarkdownField,
	type UIMarkdownFields,
	UIMarkdownFieldsSchema,
	UIPagesSchema,
	type UIValueField,
	type UIValueFields,
	UIValueFieldsSchema,
	UIValueUpdateRequestSchema,
} from "@/protobuf/ui_pb";
import {
	fetchProtobuf,
	postProtobuf,
	postVoid,
	type HttpRequestOptions,
} from "./client";

export type { UIValueUpdate };

/**
 * Route registration metadata for a dynamic UI page.
 */
export interface UIPage {
	readonly elementId: number;
	readonly parentName: string;
	readonly name: string;
	readonly title?: LocalizedText;
}

/**
 * Normalized snapshot of all server-configured UI elements.
 */
export interface UIData {
	readonly mappings: ReadonlyMap<string, readonly number[]>;
	readonly etrees: ReadonlyMap<number, UIElementTree>;
	readonly markdown: ReadonlyMap<number, UIMarkdownField>;
	readonly buttons: ReadonlyMap<number, UIButtonField>;
	readonly values: ReadonlyMap<number, UIValueField>;
}

function toETreeMappings(
	wire: UIETreeMapping | undefined,
): ReadonlyMap<string, readonly number[]> {
	const result = new Map<string, readonly number[]>();
	if (!wire) {
		return result;
	}
	for (const [key, value] of Object.entries(wire.mapping)) {
		result.set(key, [...value.elementIds]);
	}
	return result;
}

function toETreeData(
	wire: UIElementTrees | undefined,
): ReadonlyMap<number, UIElementTree> {
	const result = new Map<number, UIElementTree>();
	for (const tree of wire?.etrees ?? []) {
		result.set(tree.elementId, tree);
	}
	return result;
}

function toMarkdownFields(
	wire: UIMarkdownFields | undefined,
): ReadonlyMap<number, UIMarkdownField> {
	const result = new Map<number, UIMarkdownField>();
	for (const field of wire?.fields ?? []) {
		result.set(field.elementId, field);
	}
	return result;
}

function toButtonFields(
	wire: UIButtonFields | undefined,
): ReadonlyMap<number, UIButtonField> {
	const result = new Map<number, UIButtonField>();
	for (const field of wire?.fields ?? []) {
		result.set(field.elementId, field);
	}
	return result;
}

function toValueFields(
	wire: UIValueFields | undefined,
): ReadonlyMap<number, UIValueField> {
	const result = new Map<number, UIValueField>();
	for (const field of wire?.fields ?? []) {
		result.set(field.elementId, field);
	}
	return result;
}

/**
 * Fetches all dynamic UI pages registered on the server.
 *
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getPages(
	options?: HttpRequestOptions,
): Promise<readonly UIPage[]> {
	const wire = await fetchProtobuf(
		"/api/ui-pages",
		(bytes) => fromBinary(UIPagesSchema, bytes),
		options,
	);
	return wire.pages.map((page) => ({
		elementId: page.elementId,
		parentName: page.parentName,
		name: page.name,
		title: page.title,
	}));
}

/**
 * Fetches all route-to-element-tree ID mappings.
 *
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getETreeMappings(
	options?: HttpRequestOptions,
): Promise<ReadonlyMap<string, readonly number[]>> {
	const wire = await fetchProtobuf(
		"/api/etree-mappings",
		(bytes) => fromBinary(UIETreeMappingSchema, bytes),
		options,
	);
	return toETreeMappings(wire);
}

/**
 * Fetches all stored element trees keyed by element tree ID.
 *
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getETreeData(
	options?: HttpRequestOptions,
): Promise<ReadonlyMap<number, UIElementTree>> {
	const wire = await fetchProtobuf(
		"/api/etrees",
		(bytes) => fromBinary(UIElementTreesSchema, bytes),
		options,
	);
	return toETreeData(wire);
}

/**
 * Fetches all stored markdown fields keyed by element ID.
 *
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getMarkdownFields(
	options?: HttpRequestOptions,
): Promise<ReadonlyMap<number, UIMarkdownField>> {
	const wire = await fetchProtobuf(
		"/api/markdown-fields",
		(bytes) => fromBinary(UIMarkdownFieldsSchema, bytes),
		options,
	);
	return toMarkdownFields(wire);
}

/**
 * Fetches all stored button fields keyed by element ID.
 *
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getButtonFields(
	options?: HttpRequestOptions,
): Promise<ReadonlyMap<number, UIButtonField>> {
	const wire = await fetchProtobuf(
		"/api/button-fields",
		(bytes) => fromBinary(UIButtonFieldsSchema, bytes),
		options,
	);
	return toButtonFields(wire);
}

/**
 * Fetches all stored value fields keyed by element ID.
 *
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getValueFields(
	options?: HttpRequestOptions,
): Promise<ReadonlyMap<number, UIValueField>> {
	const wire = await fetchProtobuf(
		"/api/value-fields",
		(bytes) => fromBinary(UIValueFieldsSchema, bytes),
		options,
	);
	return toValueFields(wire);
}

/**
 * Fetches a combined snapshot of all user interface elements.
 *
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getAllUIElements(
	options?: HttpRequestOptions,
): Promise<UIData> {
	const wire = await fetchProtobuf(
		"/api/all-elements",
		(bytes) => fromBinary(UIDataSchema, bytes),
		options,
	);
	return {
		mappings: toETreeMappings(wire.mappings),
		etrees: toETreeData(wire.etrees),
		markdown: toMarkdownFields(wire.markdown),
		buttons: toButtonFields(wire.buttons),
		values: toValueFields(wire.values),
	};
}

function toValueUpdateOneof(update: UIValueUpdate):
	| { readonly case: "text"; readonly value: string }
	| { readonly case: "boolean"; readonly value: boolean }
	| { readonly case: "number"; readonly value: number }
	| {
			readonly case: "datetime";
			readonly value: Extract<UIValueUpdate, { kind: "datetime" }>["value"];
	  }
	| { readonly case: "optionId"; readonly value: number }
	| { readonly case: "customValue"; readonly value: string }
	| { readonly case: "clear"; readonly value: boolean } {
	switch (update.kind) {
		case "text":
			return { case: "text", value: update.value };
		case "boolean":
			return { case: "boolean", value: update.value };
		case "number":
			return { case: "number", value: update.value };
		case "datetime":
			return { case: "datetime", value: update.value };
		case "optionId":
			return { case: "optionId", value: update.value };
		case "customValue":
			return { case: "customValue", value: update.value };
		case "clear":
			return { case: "clear", value: true };
	}
}

/**
 * Validates and applies an updated value to a registered `UIValueField`.
 *
 * @throws {HttpApiError} When the request fails or validation is rejected (422).
 */
export async function updateUIValueField(
	elementId: number,
	update: UIValueUpdate,
	options?: HttpRequestOptions,
): Promise<void> {
	const payload = create(UIValueUpdateRequestSchema, {
		update: toValueUpdateOneof(update),
	});
	await postProtobuf(
		`/api/value-fields/${String(elementId)}`,
		toBinary(UIValueUpdateRequestSchema, payload),
		undefined,
		options,
	);
}

/**
 * Triggers a registered `UIButtonField` callback on the server.
 *
 * @throws {HttpApiError} When the request fails or the button is disabled (422).
 */
export async function triggerUIButtonField(
	elementId: number,
	options?: HttpRequestOptions,
): Promise<void> {
	await postVoid(
		`/api/button-fields/${String(elementId)}/trigger`,
		undefined,
		options,
	);
}
