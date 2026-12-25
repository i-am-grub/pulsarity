<!-- Presentational UTC date input field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { pulsarity } from "@/protobuf/pulsarity_pb";
	import { formatUtcDate } from "../formatting";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, disabled } = defineProps<{
		field: pulsarity.ui.UIValueField;
		disabled?: boolean;
	}>();

	const inputId = useId();
	const formattedDate = computed(() => formatUtcDate(field.datetime));
</script>

<template>
	<FieldWrapper :label="field.description" :input-id="inputId">
		<input
			:id="inputId"
			type="date"
			:value="formattedDate"
			:disabled="disabled"
		/>
	</FieldWrapper>
</template>
