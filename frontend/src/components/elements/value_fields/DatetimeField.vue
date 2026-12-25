<!-- Presentational local datetime input field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { pulsarity } from "@/protobuf/pulsarity_pb";
	import { formatLocalDatetime } from "../formatting";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, disabled } = defineProps<{
		field: pulsarity.ui.UIValueField;
		disabled?: boolean;
	}>();

	const inputId = useId();
	const formattedDatetime = computed(() => formatLocalDatetime(field.datetime));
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
