<!-- Presentational numeric input field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { UIValueField } from "@/protobuf/ui_pb";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, disabled } = defineProps<{
		field: UIValueField;
		disabled?: boolean;
	}>();

	const inputId = useId();
	const numberData = computed(() =>
		field.value.case === "number" ? field.value.value : undefined,
	);
	const isDisabled = computed(() => disabled || field.disabled);
	const effectiveStep = computed<number | "any" | undefined>(() => {
		const data = numberData.value;
		if (!data) {
			return undefined;
		}
		if (data.step !== undefined) {
			return data.step;
		}
		return data.integerOnly ? 1 : "any";
	});
	const inputMode = computed<"numeric" | "decimal">(() =>
		numberData.value?.integerOnly ? "numeric" : "decimal",
	);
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
				type="number"
				:inputmode="inputMode"
				:value="numberData?.value ?? ''"
				:min="numberData?.min"
				:max="numberData?.max"
				:step="effectiveStep"
				:disabled="isDisabled"
				:aria-describedby="describedBy"
			/>
		</template>
	</FieldWrapper>
</template>
