<!-- Shared wrapper for value field controls with accessible label and help text -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import { resolveLocalizedText } from "@/i18n";
	import type { LocalizedText } from "@/protobuf/ui_pb";

	const {
		label,
		description = "",
		error = "",
	} = defineProps<{
		/** Accessible label text rendered for the field control. */
		label: LocalizedText | string | undefined;
		/** Optional help text describing the field control. */
		description?: LocalizedText | string;
		/** Optional validation or submission error message. */
		error?: string;
		/** Unique DOM id linking the label to its form control. */
		inputId: string;
	}>();

	defineSlots<{
		default(props: {
			describedBy: string | undefined;
			invalid: boolean;
		}): unknown;
		suffix?(): unknown;
	}>();

	const descriptionId = useId();
	const errorId = useId();
	const resolvedLabel = computed(() => resolveLocalizedText(label));
	const resolvedDescription = computed(() => resolveLocalizedText(description));
	const invalid = computed(() => Boolean(error));
	const describedBy = computed(() => {
		const ids: string[] = [];
		if (resolvedDescription.value) {
			ids.push(descriptionId);
		}
		if (error) {
			ids.push(errorId);
		}
		return ids.length > 0 ? ids.join(" ") : undefined;
	});
</script>

<template>
	<div class="value-field">
		<label :for="inputId">{{ resolvedLabel }}</label>
		<slot :described-by="describedBy" :invalid="invalid" />
		<slot name="suffix" />
		<p
			v-if="resolvedDescription"
			:id="descriptionId"
			class="value-field__description"
		>
			{{ resolvedDescription }}
		</p>
		<p v-if="error" :id="errorId" class="value-field__error" role="alert">
			{{ error }}
		</p>
	</div>
</template>
