<!-- Presentational select dropdown field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { pulsarity } from "@/protobuf/pulsarity_pb";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, disabled } = defineProps<{
		field: pulsarity.ui.UIValueField;
		disabled?: boolean;
	}>();

	const inputId = useId();

	const options = computed<readonly (readonly [string, string])[]>(() =>
		Object.entries(field.select?.mapping ?? {}),
	);

	const selectedKey = computed<string>(() => {
		const selected = field.select?.selected;
		const mapping = field.select?.mapping;
		if (selected === null || selected === undefined || !mapping) {
			return "";
		}
		const key = String(selected);
		return Object.hasOwn(mapping, key) ? key : "";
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
