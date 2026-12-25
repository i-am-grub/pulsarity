import { pulsarity } from "@/protobuf/pulsarity_pb";
import { fetchProtobuf, type HttpRequestOptions } from "./client";

/**
 * Route registration metadata for a dynamic UI page.
 */
export interface UIPage {
	readonly elementId: number;
	readonly parentName: string;
	readonly name: string;
}

/**
 * Normalized snapshot of all server-configured UI elements.
 */
export interface UIData {
	readonly mappings: ReadonlyMap<string, readonly number[]>;
	readonly etrees: ReadonlyMap<
		number,
		readonly pulsarity.ui.UIElementTreeEntry[]
	>;
	readonly markdown: ReadonlyMap<number, pulsarity.ui.UIMarkdownField>;
	readonly buttons: ReadonlyMap<number, pulsarity.ui.UIButtonField>;
	readonly values: ReadonlyMap<number, pulsarity.ui.UIValueField>;
}

function toETreeMappings(
	wire: pulsarity.ui.UIETreeMapping.$Properties | null | undefined,
): ReadonlyMap<string, readonly number[]> {
	const result = new Map<string, readonly number[]>();
	if (!wire?.mapping) {
		return result;
	}
	for (const [key, value] of Object.entries(wire.mapping)) {
		result.set(key, value.elementIds ?? []);
	}
	return result;
}

function toETreeData(
	wire: pulsarity.ui.UIElementTrees.$Properties | null | undefined,
): ReadonlyMap<number, readonly pulsarity.ui.UIElementTreeEntry[]> {
	const result = new Map<number, readonly pulsarity.ui.UIElementTreeEntry[]>();
	if (!wire?.etrees) {
		return result;
	}
	for (const tree of wire.etrees) {
		if (tree.elementId !== null && tree.elementId !== undefined) {
			result.set(
				tree.elementId,
				(tree.elements ?? []).filter(
					(entry): entry is pulsarity.ui.UIElementTreeEntry =>
						entry instanceof pulsarity.ui.UIElementTreeEntry,
				),
			);
		}
	}
	return result;
}

function toMarkdownFields(
	wire: pulsarity.ui.UIMarkdownFields.$Properties | null | undefined,
): ReadonlyMap<number, pulsarity.ui.UIMarkdownField> {
	const result = new Map<number, pulsarity.ui.UIMarkdownField>();
	for (const field of wire?.fields ?? []) {
		if (field instanceof pulsarity.ui.UIMarkdownField) {
			result.set(field.elementId, field);
		}
	}
	return result;
}

function toButtonFields(
	wire: pulsarity.ui.UIButtonFields.$Properties | null | undefined,
): ReadonlyMap<number, pulsarity.ui.UIButtonField> {
	const result = new Map<number, pulsarity.ui.UIButtonField>();
	for (const field of wire?.fields ?? []) {
		if (field instanceof pulsarity.ui.UIButtonField) {
			result.set(field.elementId, field);
		}
	}
	return result;
}

function toValueFields(
	wire: pulsarity.ui.UIValueFields.$Properties | null | undefined,
): ReadonlyMap<number, pulsarity.ui.UIValueField> {
	const result = new Map<number, pulsarity.ui.UIValueField>();
	for (const field of wire?.fields ?? []) {
		if (field instanceof pulsarity.ui.UIValueField) {
			result.set(field.elementId, field);
		}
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
		(bytes) => pulsarity.ui.UIPages.decode(bytes),
		options,
	);
	return wire.pages.map((page) => ({
		elementId: page.elementId ?? 0,
		parentName: page.parentName ?? "",
		name: page.name ?? "",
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
		(bytes) => pulsarity.ui.UIETreeMapping.decode(bytes),
		options,
	);
	return toETreeMappings(wire);
}

/**
 * Fetches all stored element tree entries keyed by element tree ID.
 *
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getETreeData(
	options?: HttpRequestOptions,
): Promise<ReadonlyMap<number, readonly pulsarity.ui.UIElementTreeEntry[]>> {
	const wire = await fetchProtobuf(
		"/api/etrees",
		(bytes) => pulsarity.ui.UIElementTrees.decode(bytes),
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
): Promise<ReadonlyMap<number, pulsarity.ui.UIMarkdownField>> {
	const wire = await fetchProtobuf(
		"/api/markdown-fields",
		(bytes) => pulsarity.ui.UIMarkdownFields.decode(bytes),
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
): Promise<ReadonlyMap<number, pulsarity.ui.UIButtonField>> {
	const wire = await fetchProtobuf(
		"/api/button-fields",
		(bytes) => pulsarity.ui.UIButtonFields.decode(bytes),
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
): Promise<ReadonlyMap<number, pulsarity.ui.UIValueField>> {
	const wire = await fetchProtobuf(
		"/api/value-fields",
		(bytes) => pulsarity.ui.UIValueFields.decode(bytes),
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
		(bytes) => pulsarity.ui.UIData.decode(bytes),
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
