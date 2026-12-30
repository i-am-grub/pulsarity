<!-- Presentational UTC time-of-day input field with seconds precision -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { UIValueField } from "@/protobuf/ui_pb";
	import { formatUtcTime, parseUtcTime } from "../formatting";
	import type { UIValueUpdate } from "../types";
	import FieldWrapper from "./FieldWrapper.vue";

	const {
		field,
		disabled,
		error = "",
	} = defineProps<{
		field: UIValueField;
		disabled?: boolean;
		error?: string;
	}>();

	const emit = defineEmits<{
		update: [payload: UIValueUpdate];
	}>();

	const inputId = useId();
	const formattedTime = computed(() =>
		field.value.case === "datetime" ? formatUtcTime(field.value.value) : "",
	);
	const isDisabled = computed(() => disabled || field.disabled);

	function onChange(event: Event): void {
		const raw = (event.target as HTMLInputElement).value;
		if (raw === "" && field.nullable) {
			emit("update", { kind: "clear" });
			return;
		}
		const ts = parseUtcTime(raw);
		if (ts !== undefined) {
			emit("update", { kind: "datetime", value: ts });
		}
	}
</script>

<template>
	<FieldWrapper
		:label="field.label"
		:description="field.description"
		:error="error"
		:input-id="inputId"
	>
		<template #default="{ describedBy, invalid }">
			<input
				:id="inputId"
				type="time"
				step="1"
				:value="formattedTime"
				:disabled="isDisabled"
				:aria-describedby="describedBy"
				:aria-invalid="invalid || undefined"
				@change="onChange"
			/>
		</template>
	</FieldWrapper>
</template>
