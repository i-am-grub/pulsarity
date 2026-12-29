<!-- Presentational button field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { UIButtonField } from "@/protobuf/ui_pb";

	const { field, disabled } = defineProps<{
		field: UIButtonField;
		disabled?: boolean;
	}>();

	const descriptionId = useId();
	const isDisabled = computed(() => disabled || field.disabled);
	const describedBy = computed(() =>
		field.description ? descriptionId : undefined,
	);
</script>

<template>
	<div class="button-field">
		<button
			type="button"
			class="button-field__control"
			:disabled="isDisabled"
			:aria-describedby="describedBy"
		>
			{{ field.text }}
		</button>
		<p
			v-if="field.description"
			:id="descriptionId"
			class="button-field__description"
		>
			{{ field.description }}
		</p>
	</div>
</template>
