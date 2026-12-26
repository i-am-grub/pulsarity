<!-- Presentational UTC date input field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { UIValueField } from "@/protobuf/ui_pb";
	import { formatUtcDate } from "../formatting";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, disabled } = defineProps<{
		field: UIValueField;
		disabled?: boolean;
	}>();

	const inputId = useId();
	const formattedDate = computed(() =>
		field.value.case === "datetime" ? formatUtcDate(field.value.value) : "",
	);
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
