import type { pulsarity } from "@/protobuf/pulsarity_pb";
import { defineStore } from "pinia";
import { shallowReactive } from "vue";
import { getAllUIElements, type HttpRequestOptions } from "@/api/http";
import { isAbortError } from "@/composables/useAsyncAction";

function replaceMap<K, V>(target: Map<K, V>, source: ReadonlyMap<K, V>): void {
	target.clear();
	for (const [key, value] of source) {
		target.set(key, value);
	}
}

/**
 * Pinia store holding server-configured dynamic UI element trees and fields.
 */
export const useUIElementStore = defineStore("uiElements", () => {
	// Route identifier to element tree IDs rendered on that route
	const elementTreeMappingState = shallowReactive(
		new Map<string, readonly number[]>(),
	);

	// Element tree ID to child entries rendered under that tree
	const elementTreeValuesState = shallowReactive(
		new Map<number, readonly pulsarity.ui.UIElementTreeEntry[]>(),
	);

	// Markdown element IDs to their decoded field payloads
	const markdownFieldsState = shallowReactive(
		new Map<number, pulsarity.ui.UIMarkdownField>(),
	);

	// Button element IDs to their decoded field payloads
	const buttonFieldsState = shallowReactive(
		new Map<number, pulsarity.ui.UIButtonField>(),
	);

	// Value field element IDs to their decoded field payloads
	const valueFieldsState = shallowReactive(
		new Map<number, pulsarity.ui.UIValueField>(),
	);

	const elementTreeMapping: ReadonlyMap<string, readonly number[]> =
		elementTreeMappingState;
	const elementTreeValues: ReadonlyMap<
		number,
		readonly pulsarity.ui.UIElementTreeEntry[]
	> = elementTreeValuesState;
	const markdownFields: ReadonlyMap<number, pulsarity.ui.UIMarkdownField> =
		markdownFieldsState;
	const buttonFields: ReadonlyMap<number, pulsarity.ui.UIButtonField> =
		buttonFieldsState;
	const valueFields: ReadonlyMap<number, pulsarity.ui.UIValueField> =
		valueFieldsState;

	/**
	 * Load a combined snapshot of all UI elements from the server.
	 *
	 * @throws {HttpApiError} When the request fails.
	 */
	async function loadElementsFromServer(
		options?: HttpRequestOptions,
	): Promise<void> {
		try {
			const uiElements = await getAllUIElements(options);

			replaceMap(elementTreeMappingState, uiElements.mappings);
			replaceMap(elementTreeValuesState, uiElements.etrees);
			replaceMap(markdownFieldsState, uiElements.markdown);
			replaceMap(buttonFieldsState, uiElements.buttons);
			replaceMap(valueFieldsState, uiElements.values);
		} catch (error) {
			if (isAbortError(error)) {
				return;
			}
			throw error;
		}
	}

	/**
	 * Release all cached UI element maps.
	 */
	function clear(): void {
		elementTreeMappingState.clear();
		elementTreeValuesState.clear();
		markdownFieldsState.clear();
		buttonFieldsState.clear();
		valueFieldsState.clear();
	}

	return {
		elementTreeMapping,
		elementTreeValues,
		markdownFields,
		buttonFields,
		valueFields,
		loadElementsFromServer,
		clear,
	};
});
