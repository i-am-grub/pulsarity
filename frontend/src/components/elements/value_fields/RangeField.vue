<!-- Presentational range slider input field with numeric readout -->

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
			type="range"
			:value="field.number?.value ?? ''"
			:min="field.number?.min ?? undefined"
			:max="field.number?.max ?? undefined"
			:step="field.number?.step ?? undefined"
			:disabled="disabled"
		/>
		<template #suffix>
			<output :for="inputId">{{ field.number?.value ?? "" }}</output>
		</template>
	</FieldWrapper>
</template>
