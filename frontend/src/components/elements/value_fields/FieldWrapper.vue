<!-- Shared wrapper for value field controls with accessible label and help text -->

<script setup lang="ts">
	import { computed, useId } from "vue";

	const { description = "", error = "" } = defineProps<{
		/** Accessible label text rendered for the field control. */
		label: string;
		/** Optional help text describing the field control. */
		description?: string;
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
	const invalid = computed(() => Boolean(error));
	const describedBy = computed(() => {
		const ids: string[] = [];
		if (description) {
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
		<label :for="inputId">{{ label }}</label>
		<slot :described-by="describedBy" :invalid="invalid" />
		<slot name="suffix" />
		<p v-if="description" :id="descriptionId" class="value-field__description">
			{{ description }}
		</p>
		<p v-if="error" :id="errorId" class="value-field__error" role="alert">
			{{ error }}
		</p>
	</div>
</template>
