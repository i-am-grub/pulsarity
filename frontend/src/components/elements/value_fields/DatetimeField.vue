<!-- Presentational local datetime input field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { UIValueField } from "@/protobuf/ui_pb";
	import { formatLocalDatetime } from "../formatting";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, disabled } = defineProps<{
		field: UIValueField;
		disabled?: boolean;
	}>();

	const inputId = useId();
	const formattedDatetime = computed(() =>
		field.value.case === "datetime"
			? formatLocalDatetime(field.value.value)
			: "",
	);
</script>

<template>
	<FieldWrapper :label="field.description" :input-id="inputId">
		<input
			:id="inputId"
			type="datetime-local"
			:value="formattedDatetime"
			:disabled="disabled"
		/>
	</FieldWrapper>
</template>
