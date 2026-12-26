<!-- Presentational select dropdown field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { UIValueField } from "@/protobuf/ui_pb";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, disabled } = defineProps<{
		field: UIValueField;
		disabled?: boolean;
	}>();

	const inputId = useId();

	const selectData = computed(() =>
		field.value.case === "select" ? field.value.value : undefined,
	);

	const options = computed<readonly (readonly [string, string])[]>(() =>
		Object.entries(selectData.value?.mapping ?? {}),
	);

	const selectedKey = computed<string>(() => {
		const select = selectData.value;
		if (!select) {
			return "";
		}
		const key = String(select.selected);
		return Object.hasOwn(select.mapping, key) ? key : "";
	});
</script>

<template>
	<FieldWrapper :label="field.description" :input-id="inputId">
		<select :id="inputId" :value="selectedKey" :disabled="disabled">
			<option v-for="[key, label] in options" :key="key" :value="key">
				{{ label }}
			</option>
		</select>
	</FieldWrapper>
</template>
