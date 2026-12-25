import { pulsarity } from "@/protobuf/pulsarity_pb";
import { defineStore } from "pinia";
import { reactive } from "vue";
import { getAllUIElements } from "@/api/http";

export const useUIElementStore = defineStore("uiElements", () => {
	// The mappings of the route identifier to the element tree(s) to render on the route
	const elementTreeMapping = reactive(new Map<string, number[]>());

	// The mappings element tree to the additional element(s) to render under the tree
	const elementTreeValues = reactive(
		new Map<number, pulsarity.ui.UIElementTreeEntry[]>(),
	);

	// The mapping of markdown element ids to their respective data
	// The current value type of the key/value pair is a placeholder
	const markdownFields = reactive(
		new Map<number, pulsarity.ui.UIMarkdownField>(),
	);

	// The mapping of button element ids to their respective data
	// The current value type of the key/value pair is a placeholder
	const buttonFields = reactive(new Map<number, pulsarity.ui.UIButtonField>());

	// The mapping of value field element ids to their respective data
	// The current value type of the key/value pair is a placeholder
	const valueFields = reactive(new Map<number, pulsarity.ui.UIValueField>());

	/**
	 * Load in the UI elements from the server
	 */
	async function loadElementsFromServer() {
		// Start all requests before awaiting requested data
		const uiElements = await getAllUIElements();

		// Dump etree mappings to store
		if (uiElements.mappings?.mapping) {
			for (const [key, value] of Object.entries(uiElements.mappings.mapping)) {
				elementTreeMapping.set(key, value.elementIds ?? []);
			}
		}

		// Dump etree data to store
		if (uiElements.etrees?.etrees) {
			uiElements.etrees.etrees.forEach((val) => {
				if (val.elementId !== null && val.elementId !== undefined) {
					elementTreeValues.set(
						val.elementId,
						(val.elements ?? []).filter(
							(entry): entry is pulsarity.ui.UIElementTreeEntry =>
								entry instanceof pulsarity.ui.UIElementTreeEntry,
						),
					);
				}
			});
		}

		// Dump markdown field data to store
		if (uiElements.markdown?.fields) {
			uiElements.markdown.fields.forEach((val) => {
				if (val instanceof pulsarity.ui.UIMarkdownField) {
					markdownFields.set(val.elementId, val);
				}
			});
		}

		// Dump button field data to store
		if (uiElements.buttons?.fields) {
			uiElements.buttons.fields.forEach((val) => {
				if (val instanceof pulsarity.ui.UIButtonField) {
					buttonFields.set(val.elementId, val);
				}
			});
		}

		// Dump value field data to store
		if (uiElements.values?.fields) {
			uiElements.values.fields.forEach((val) => {
				if (val instanceof pulsarity.ui.UIValueField) {
					valueFields.set(val.elementId, val);
				}
			});
		}
	}

	return {
		elementTreeMapping,
		elementTreeValues,
		markdownFields,
		buttonFields,
		valueFields,
		loadElementsFromServer,
	};
});
