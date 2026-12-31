<!-- Store-connected component for rendering a UIElementTree and its visible children -->

<script setup lang="ts">
	import { computed, reactive, useId, watch } from "vue";
	import {
		HttpApiError,
		triggerUIButtonField,
		updateUIValueField,
		type UIValueUpdate,
	} from "@/api/http";
	import { isAbortError } from "@/composables/useAsyncAction";
	import { resolveLocalizedText } from "@/i18n";
	import {
		type UIButtonField,
		UIElementType,
		type UIMarkdownField,
		type UIValueField,
	} from "@/protobuf/ui_pb";
	import { useUIElementStore } from "@/stores/ui_elements";
	import ButtonField from "./ButtonField.vue";
	import MarkdownField from "./MarkdownField.vue";
	import ValueField from "./ValueField.vue";

	const MAX_TREE_DEPTH = 1;

	type ResolvedElementEntry =
		| {
				readonly kind: "etree";
				readonly key: string;
				readonly elementId: number;
		  }
		| {
				readonly kind: "markdown";
				readonly key: string;
				readonly field: UIMarkdownField;
		  }
		| {
				readonly kind: "button";
				readonly key: string;
				readonly field: UIButtonField;
		  }
		| {
				readonly kind: "value";
				readonly key: string;
				readonly field: UIValueField;
		  };

	const {
		id,
		depth = 0,
		ancestors = new Set<number>(),
	} = defineProps<{
		/** ID of the UIElementTree to render. */
		id: number;
		/** Nesting depth (0 renders a section; 1 renders a fieldset). */
		depth?: number;
		/** Ancestor tree IDs already rendered above this node to guard against cycles. */
		ancestors?: ReadonlySet<number>;
	}>();

	const uiStore = useUIElementStore();
	const headingId = useId();
	const sectionLabelledBy = computed(() =>
		depth === 0 && treeLabel.value ? headingId : undefined,
	);

	const nextAncestors = computed<ReadonlySet<number>>(() => {
		const next = new Set(ancestors);
		next.add(id);
		return next;
	});

	const containerTag = computed(() => (depth === 0 ? "section" : "fieldset"));
	const containerClass = computed(() =>
		depth === 0
			? "element-tree element-tree--section"
			: "element-tree element-tree--group",
	);
	const treeLabel = computed(() =>
		resolveLocalizedText(uiStore.elementTreeValues.get(id)?.label),
	);
	const pendingKeys = reactive(new Set<string>());
	const errorMessages = reactive(new Map<string, string>());

	function elementStateKey(
		kind: "button" | "value",
		elementId: number,
	): string {
		return `${kind}-${String(elementId)}`;
	}

	async function handleValueUpdate(
		elementId: number,
		payload: UIValueUpdate,
	): Promise<void> {
		const key = elementStateKey("value", elementId);
		if (pendingKeys.has(key)) {
			return;
		}
		pendingKeys.add(key);
		errorMessages.delete(key);
		try {
			await updateUIValueField(elementId, payload);
		} catch (error) {
			if (!isAbortError(error)) {
				errorMessages.set(
					key,
					error instanceof HttpApiError && error.message
						? error.message
						: "Update failed",
				);
			}
		} finally {
			pendingKeys.delete(key);
		}
	}

	async function handleButtonTrigger(elementId: number): Promise<void> {
		const key = elementStateKey("button", elementId);
		if (pendingKeys.has(key)) {
			return;
		}
		pendingKeys.add(key);
		errorMessages.delete(key);
		try {
			await triggerUIButtonField(elementId);
		} catch (error) {
			if (!isAbortError(error)) {
				errorMessages.set(
					key,
					error instanceof HttpApiError && error.message
						? error.message
						: "Action failed",
				);
			}
		} finally {
			pendingKeys.delete(key);
		}
	}

	const entries = computed<readonly ResolvedElementEntry[]>(() => {
		const tree = uiStore.elementTreeValues.get(id);
		if (!tree?.visible) {
			return [];
		}

		const resolved: ResolvedElementEntry[] = [];
		const seenCounts = new Map<string, number>();

		function makeKey(
			kind: ResolvedElementEntry["kind"],
			elementId: number,
		): string {
			const base = `${kind}-${String(elementId)}`;
			const count = seenCounts.get(base) ?? 0;
			seenCounts.set(base, count + 1);
			return count === 0 ? base : `${base}-${String(count)}`;
		}

		for (const entry of tree.elements) {
			const { elementId } = entry;

			switch (entry.type) {
				case UIElementType.ELEMENT_TYPE_VALUE: {
					const field = uiStore.valueFields.get(elementId);
					if (field?.visible) {
						resolved.push({
							kind: "value",
							key: makeKey("value", elementId),
							field,
						});
					}
					break;
				}
				case UIElementType.ELEMENT_TYPE_MARKDOWN: {
					const field = uiStore.markdownFields.get(elementId);
					if (field?.visible) {
						resolved.push({
							kind: "markdown",
							key: makeKey("markdown", elementId),
							field,
						});
					}
					break;
				}
				case UIElementType.ELEMENT_TYPE_BUTTON: {
					const field = uiStore.buttonFields.get(elementId);
					if (field?.visible) {
						resolved.push({
							kind: "button",
							key: makeKey("button", elementId),
							field,
						});
					}
					break;
				}
				case UIElementType.ELEMENT_TYPE_ETREE: {
					if (depth < MAX_TREE_DEPTH && !nextAncestors.value.has(elementId)) {
						const childTree = uiStore.elementTreeValues.get(elementId);
						if (childTree?.visible) {
							resolved.push({
								kind: "etree",
								key: makeKey("etree", elementId),
								elementId,
							});
						}
					}
					break;
				}
				default:
					break;
			}
		}

		return resolved;
	});

	watch(entries, (currentEntries) => {
		for (const entry of currentEntries) {
			if (entry.kind === "button" || entry.kind === "value") {
				const key = elementStateKey(entry.kind, entry.field.elementId);
				if (!pendingKeys.has(key)) {
					errorMessages.delete(key);
				}
			}
		}
	});
</script>

<template>
	<component
		:is="containerTag"
		v-if="entries.length > 0"
		:class="containerClass"
		:data-depth="depth"
		:aria-labelledby="sectionLabelledBy"
	>
		<h2
			v-if="depth === 0 && treeLabel"
			:id="headingId"
			class="element-tree__heading"
		>
			{{ treeLabel }}
		</h2>
		<legend v-else-if="depth > 0 && treeLabel" class="element-tree__legend">
			{{ treeLabel }}
		</legend>
		<template v-for="entry in entries" :key="entry.key">
			<ElementTree
				v-if="entry.kind === 'etree'"
				:id="entry.elementId"
				:depth="depth + 1"
				:ancestors="nextAncestors"
			/>
			<MarkdownField
				v-else-if="entry.kind === 'markdown'"
				:field="entry.field"
			/>
			<ButtonField
				v-else-if="entry.kind === 'button'"
				:field="entry.field"
				:disabled="
					pendingKeys.has(elementStateKey('button', entry.field.elementId))
				"
				:error="
					errorMessages.get(elementStateKey('button', entry.field.elementId))
				"
				@trigger="handleButtonTrigger(entry.field.elementId)"
			/>
			<ValueField
				v-else
				:field="entry.field"
				:disabled="
					pendingKeys.has(elementStateKey('value', entry.field.elementId))
				"
				:error="
					errorMessages.get(elementStateKey('value', entry.field.elementId))
				"
				@update="(payload) => handleValueUpdate(entry.field.elementId, payload)"
			/>
		</template>
	</component>
</template>
