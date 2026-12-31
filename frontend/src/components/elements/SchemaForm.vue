<!-- Reusable presentational form for transient UIFormSchema payloads -->

<script setup lang="ts">
	import { create } from "@bufbuild/protobuf";
	import { computed, shallowReactive, watch } from "vue";
	import { resolveLocalizedText } from "@/i18n";
	import {
		NumberFieldDataSchema,
		SelectFieldDataSchema,
		TextFieldDataSchema,
		UIFormEntrySchema,
		type UIFormSchema,
		type UIFormSubmission,
		UIFormSubmissionSchema,
		UIFormValueSchema,
		type UIValueField,
		UIValueFieldSchema,
	} from "@/protobuf/ui_pb";
	import type { UIValueUpdate } from "./types";
	import ValueField from "./ValueField.vue";

	const {
		schema,
		disabled,
		errors = {},
		formError = "",
		submitLabel = "Save",
	} = defineProps<{
		/** Decoded transient form schema from a SchemaFormProjection endpoint. */
		schema: UIFormSchema;
		/** Disables all controls and submission while a request is in flight. */
		disabled?: boolean;
		/** Optional per-field validation error messages keyed by entry name. */
		errors?: Readonly<Record<string, string>>;
		/** Optional form-level error message displayed with role="alert". */
		formError?: string;
		/** Label text for the primary submit button. */
		submitLabel?: string;
	}>();

	const emit = defineEmits<{
		submit: [payload: UIFormSubmission];
	}>();

	defineSlots<{
		/** Optional controls rendered before the projected schema fields inside the form. */
		header?(): unknown;
		/** Optional secondary action buttons rendered beside the submit button. */
		actions?(): unknown;
	}>();

	const drafts = shallowReactive(new Map<string, UIValueUpdate>());

	function extractInitialValue(field: UIValueField): UIValueUpdate | undefined {
		switch (field.value.case) {
			case "text":
				if (field.value.value.value !== undefined) {
					return { kind: "text", value: field.value.value.value };
				}
				return field.nullable ? { kind: "clear" } : undefined;
			case "boolean":
				return { kind: "boolean", value: field.value.value };
			case "number":
				if (field.value.value.value !== undefined) {
					return { kind: "number", value: field.value.value.value };
				}
				return field.nullable ? { kind: "clear" } : undefined;
			case "datetime":
				return { kind: "datetime", value: field.value.value };
			case "select": {
				const select = field.value.value;
				if (select.allowCustom) {
					if (select.customValue !== undefined) {
						return { kind: "customValue", value: select.customValue };
					}
					if (select.selected !== undefined) {
						const mapped =
							select.optionValues[select.selected] ??
							(select.mapping[select.selected]
								? resolveLocalizedText(select.mapping[select.selected])
								: undefined);
						if (mapped !== undefined) {
							return { kind: "customValue", value: mapped };
						}
					}
					return field.nullable ? { kind: "clear" } : undefined;
				}
				if (select.selected !== undefined) {
					return { kind: "optionId", value: select.selected };
				}
				return field.nullable ? { kind: "clear" } : undefined;
			}
			default:
				return field.nullable ? { kind: "clear" } : undefined;
		}
	}

	watch(
		() => schema,
		(nextSchema) => {
			drafts.clear();
			for (const entry of nextSchema.fields) {
				if (!entry.field) {
					continue;
				}
				const initial = extractInitialValue(entry.field);
				if (initial !== undefined) {
					drafts.set(entry.name, initial);
				}
			}
		},
		{ immediate: true },
	);

	function applyDraftToField(
		field: UIValueField,
		draft: UIValueUpdate | undefined,
	): UIValueField {
		if (draft === undefined) {
			return field;
		}

		switch (draft.kind) {
			case "text":
				if (field.value.case !== "text") {
					return field;
				}
				return create(UIValueFieldSchema, {
					...field,
					value: {
						case: "text",
						value: create(TextFieldDataSchema, {
							...field.value.value,
							value: draft.value,
						}),
					},
				});
			case "boolean":
				return create(UIValueFieldSchema, {
					...field,
					value: { case: "boolean", value: draft.value },
				});
			case "number":
				if (field.value.case !== "number") {
					return field;
				}
				return create(UIValueFieldSchema, {
					...field,
					value: {
						case: "number",
						value: create(NumberFieldDataSchema, {
							...field.value.value,
							value: draft.value,
						}),
					},
				});
			case "datetime":
				return create(UIValueFieldSchema, {
					...field,
					value: { case: "datetime", value: draft.value },
				});
			case "optionId":
				if (field.value.case !== "select") {
					return field;
				}
				return create(UIValueFieldSchema, {
					...field,
					value: {
						case: "select",
						value: create(SelectFieldDataSchema, {
							...field.value.value,
							selected: draft.value,
							customValue: undefined,
						}),
					},
				});
			case "customValue":
				if (field.value.case !== "select") {
					return field;
				}
				return create(UIValueFieldSchema, {
					...field,
					value: {
						case: "select",
						value: create(SelectFieldDataSchema, {
							...field.value.value,
							selected: undefined,
							customValue: draft.value,
						}),
					},
				});
			case "clear":
				switch (field.value.case) {
					case "text":
						return create(UIValueFieldSchema, {
							...field,
							value: {
								case: "text",
								value: create(TextFieldDataSchema, {
									...field.value.value,
									value: undefined,
								}),
							},
						});
					case "number":
						return create(UIValueFieldSchema, {
							...field,
							value: {
								case: "number",
								value: create(NumberFieldDataSchema, {
									...field.value.value,
									value: undefined,
								}),
							},
						});
					case "select":
						return create(UIValueFieldSchema, {
							...field,
							value: {
								case: "select",
								value: create(SelectFieldDataSchema, {
									...field.value.value,
									selected: undefined,
									customValue: undefined,
								}),
							},
						});
					case "boolean":
					case "datetime":
						return create(UIValueFieldSchema, {
							...field,
							value: { case: undefined, value: undefined },
						});
					default:
						return field;
				}
		}
	}

	function toFormValueOneof(update: UIValueUpdate) {
		switch (update.kind) {
			case "text":
				return { case: "text" as const, value: update.value };
			case "boolean":
				return { case: "boolean" as const, value: update.value };
			case "number":
				return { case: "number" as const, value: update.value };
			case "datetime":
				return { case: "datetime" as const, value: update.value };
			case "optionId":
				return { case: "optionId" as const, value: update.value };
			case "customValue":
				return { case: "customValue" as const, value: update.value };
			case "clear":
				return { case: "clear" as const, value: true };
		}
	}

	interface RenderedFormEntry {
		readonly name: string;
		readonly field: UIValueField;
	}

	const renderedFields = computed<readonly RenderedFormEntry[]>(() => {
		const list: RenderedFormEntry[] = [];
		for (const entry of schema.fields) {
			if (!entry.field?.visible) {
				continue;
			}
			list.push({
				name: entry.name,
				field: applyDraftToField(entry.field, drafts.get(entry.name)),
			});
		}
		return list;
	});

	function handleFieldUpdate(name: string, payload: UIValueUpdate): void {
		drafts.set(name, payload);
	}

	function buildSubmission(): UIFormSubmission {
		const entries = [];
		for (const entry of schema.fields) {
			const draft = drafts.get(entry.name);
			if (draft === undefined) {
				continue;
			}
			entries.push(
				create(UIFormEntrySchema, {
					name: entry.name,
					value: create(UIFormValueSchema, {
						value: toFormValueOneof(draft),
					}),
				}),
			);
		}
		return create(UIFormSubmissionSchema, { entries });
	}

	function onSubmit(): void {
		if (disabled) {
			return;
		}
		emit("submit", buildSubmission());
	}
</script>

<template>
	<form class="schema-form" @submit.prevent="onSubmit">
		<slot name="header" />

		<div v-if="renderedFields.length > 0" class="schema-form__fields">
			<ValueField
				v-for="entry in renderedFields"
				:key="entry.name"
				:field="entry.field"
				:disabled="disabled"
				:error="errors[entry.name]"
				@update="(payload) => handleFieldUpdate(entry.name, payload)"
			/>
		</div>

		<p v-if="formError" class="schema-form__error" role="alert">
			{{ formError }}
		</p>

		<div class="schema-form__actions">
			<button type="submit" :disabled="disabled">{{ submitLabel }}</button>
			<slot name="actions" />
		</div>
	</form>
</template>

<style scoped>
	.schema-form {
		display: flex;
		flex-direction: column;
		gap: 1rem;
	}

	.schema-form__fields {
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
	}

	.schema-form__error {
		margin: 0;
		color: light-dark(#b00020, #ff6b81);
	}

	.schema-form__actions {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
		align-items: center;
	}
</style>
