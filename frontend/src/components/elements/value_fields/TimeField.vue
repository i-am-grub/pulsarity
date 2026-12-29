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
	const isDisabled = computed(() => disabled || field.disabled);
</script>

<template>
	<FieldWrapper
		:label="field.label"
		:description="field.description"
		:input-id="inputId"
	>
		<template #default="{ describedBy }">
			<input
				:id="inputId"
				type="time"
				step="1"
				:value="formattedTime"
				:disabled="isDisabled"
				:aria-describedby="describedBy"
			/>
		</template>
	</FieldWrapper>
</template>
