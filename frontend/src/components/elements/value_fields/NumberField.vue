<!-- Presentational numeric input field -->

<script setup lang="ts">
	import { useId } from "vue";
	import type { pulsarity } from "@/protobuf/pulsarity_pb";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, disabled } = defineProps<{
		field: pulsarity.ui.UIValueField;
		disabled?: boolean;
	}>();

	const inputId = useId();
</script>

<template>
	<FieldWrapper :label="field.description" :input-id="inputId">
		<input
			:id="inputId"
			type="number"
			:value="field.number?.value ?? ''"
			:min="field.number?.min ?? undefined"
			:max="field.number?.max ?? undefined"
			:step="field.number?.step ?? undefined"
			:disabled="disabled"
		/>
	</FieldWrapper>
</template>
