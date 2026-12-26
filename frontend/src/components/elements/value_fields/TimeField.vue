<!-- Presentational UTC time-of-day input field with seconds precision -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { UIValueField } from "@/protobuf/ui_pb";
	import { formatUtcTime } from "../formatting";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, disabled } = defineProps<{
		field: UIValueField;
		disabled?: boolean;
	}>();

	const inputId = useId();
	const formattedTime = computed(() =>
		field.value.case === "datetime" ? formatUtcTime(field.value.value) : "",
	);
</script>

<template>
	<FieldWrapper :label="field.description" :input-id="inputId">
		<input
			:id="inputId"
			type="time"
			step="1"
			:value="formattedTime"
			:disabled="disabled"
		/>
	</FieldWrapper>
</template>
