<!-- Presentational boolean checkbox field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { UIValueField } from "@/protobuf/ui_pb";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, disabled } = defineProps<{
		field: UIValueField;
		disabled?: boolean;
	}>();

	const inputId = useId();
	const checked = computed(
		() => field.value.case === "boolean" && field.value.value,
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
				type="checkbox"
				:checked="checked"
				:disabled="isDisabled"
				:aria-describedby="describedBy"
			/>
		</template>
	</FieldWrapper>
</template>
