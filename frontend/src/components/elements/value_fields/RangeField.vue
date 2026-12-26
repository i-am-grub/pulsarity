<!-- Presentational range slider input field with numeric readout -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { UIValueField } from "@/protobuf/ui_pb";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, disabled } = defineProps<{
		field: UIValueField;
		disabled?: boolean;
	}>();

	const inputId = useId();
	const numberData = computed(() =>
		field.value.case === "number" ? field.value.value : undefined,
	);
</script>

<template>
	<FieldWrapper :label="field.description" :input-id="inputId">
		<input
			:id="inputId"
			type="range"
			:value="numberData?.value ?? ''"
			:min="numberData?.min"
			:max="numberData?.max"
			:step="numberData?.step"
			:disabled="disabled"
		/>
		<template #suffix>
			<output :for="inputId">{{ numberData?.value ?? "" }}</output>
		</template>
	</FieldWrapper>
</template>
