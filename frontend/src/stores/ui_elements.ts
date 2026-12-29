import {
	type UIButtonField,
	type UIElementTree,
	UIElementType,
	type UIElementUpdate,
	type UIETreeMappingUpdate,
	type UIMarkdownField,
	type UIValueField,
} from "@/protobuf/ui_pb";
import { defineStore } from "pinia";
import { readonly, shallowReactive, shallowRef } from "vue";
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

	// Element tree ID to decoded element tree payload
	const elementTreeValuesState = shallowReactive(
		new Map<number, UIElementTree>(),
	);

	// Markdown element IDs to their decoded field payloads
	const markdownFieldsState = shallowReactive(
		new Map<number, UIMarkdownField>(),
	);

	// Button element IDs to their decoded field payloads
	const buttonFieldsState = shallowReactive(new Map<number, UIButtonField>());

	// Value field element IDs to their decoded field payloads
	const valueFieldsState = shallowReactive(new Map<number, UIValueField>());

	// Tracks whether an initial UI snapshot has been loaded from the server
	const isLoadedState = shallowRef(false);

	const elementTreeMapping: ReadonlyMap<string, readonly number[]> =
		elementTreeMappingState;
	const elementTreeValues: ReadonlyMap<number, UIElementTree> =
		elementTreeValuesState;
	const markdownFields: ReadonlyMap<number, UIMarkdownField> =
		markdownFieldsState;
	const buttonFields: ReadonlyMap<number, UIButtonField> = buttonFieldsState;
	const valueFields: ReadonlyMap<number, UIValueField> = valueFieldsState;
	const isLoaded = readonly(isLoadedState);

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
			isLoadedState.value = true;
		} catch (error) {
			if (isAbortError(error)) {
				return;
			}
			throw error;
		}
	}

	/**
	 * Apply an incremental `UIElementUpdate` received over WebSocket.
	 */
	function applyElementUpdate(update: UIElementUpdate): void {
		switch (update.field.case) {
			case "etree":
				elementTreeValuesState.set(update.elementId, update.field.value);
				break;
			case "markdown":
				markdownFieldsState.set(update.elementId, update.field.value);
				break;
			case "button":
				buttonFieldsState.set(update.elementId, update.field.value);
				break;
			case "value":
				valueFieldsState.set(update.elementId, update.field.value);
				break;
			case "removed":
				if (update.field.value) {
					switch (update.elementType) {
						case UIElementType.ELEMENT_TYPE_ETREE:
							elementTreeValuesState.delete(update.elementId);
							break;
						case UIElementType.ELEMENT_TYPE_MARKDOWN:
							markdownFieldsState.delete(update.elementId);
							break;
						case UIElementType.ELEMENT_TYPE_BUTTON:
							buttonFieldsState.delete(update.elementId);
							break;
						case UIElementType.ELEMENT_TYPE_VALUE:
							valueFieldsState.delete(update.elementId);
							break;
						default:
							break;
					}
				}
				break;
			default:
				break;
		}
	}

	/**
	 * Apply a page-to-tree mapping update received over WebSocket.
	 */
	function applyMappingUpdate(update: UIETreeMappingUpdate): void {
		if (!update.pageName) {
			return;
		}
		if (update.elementIds.length === 0) {
			elementTreeMappingState.delete(update.pageName);
		} else {
			elementTreeMappingState.set(update.pageName, [...update.elementIds]);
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
		isLoadedState.value = false;
	}

	return {
		elementTreeMapping,
		elementTreeValues,
		markdownFields,
		buttonFields,
		valueFields,
		isLoaded,
		loadElementsFromServer,
		applyElementUpdate,
		applyMappingUpdate,
		clear,
	};
});
