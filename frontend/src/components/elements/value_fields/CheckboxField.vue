<!-- Presentational boolean checkbox field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { UIValueField } from "@/protobuf/ui_pb";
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
	const checked = computed(
		() => field.value.case === "boolean" && field.value.value,
	);
	const nullableSelectValue = computed<string>(() => {
		if (field.value.case !== "boolean") {
			return "";
		}
		return field.value.value ? "true" : "false";
	});
	const isDisabled = computed(() => disabled || field.disabled);

	function onChange(event: Event): void {
		const target = event.target as HTMLInputElement;
		emit("update", { kind: "boolean", value: target.checked });
	}

	function onNullableSelectChange(event: Event): void {
		const raw = (event.target as HTMLSelectElement).value;
		if (raw === "") {
			emit("update", { kind: "clear" });
			return;
		}
		emit("update", { kind: "boolean", value: raw === "true" });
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
			<select
				v-if="field.nullable"
				:id="inputId"
				:value="nullableSelectValue"
				:disabled="isDisabled"
				:aria-describedby="describedBy"
				:aria-invalid="invalid || undefined"
				@change="onNullableSelectChange"
			>
				<option value="">—</option>
				<option value="true">True</option>
				<option value="false">False</option>
			</select>
			<input
				v-else
				:id="inputId"
				type="checkbox"
				:checked="checked"
				:disabled="isDisabled"
				:aria-describedby="describedBy"
				:aria-invalid="invalid || undefined"
				@change="onChange"
			/>
		</template>
	</FieldWrapper>
</template>
