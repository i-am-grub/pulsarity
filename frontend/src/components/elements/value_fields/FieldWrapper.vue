<!-- Shared wrapper for value field controls with accessible label and help text -->

<script setup lang="ts">
	import { computed, useId } from "vue";

	const { description = "" } = defineProps<{
		/** Accessible label text rendered for the field control. */
		label: string;
		/** Optional help text describing the field control. */
		description?: string;
		/** Unique DOM id linking the label to its form control. */
		inputId: string;
	}>();

	defineSlots<{
		default(props: { describedBy: string | undefined }): unknown;
		suffix?(): unknown;
	}>();

	const descriptionId = useId();
	const describedBy = computed(() => (description ? descriptionId : undefined));
</script>

<template>
	<div class="value-field">
		<label :for="inputId">{{ label }}</label>
		<slot :described-by="describedBy" />
		<slot name="suffix" />
		<p v-if="description" :id="descriptionId" class="value-field__description">
			{{ description }}
		</p>
	</div>
</template>
