<!-- Presentational text-family input field (text, email, password, tel, url) -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { UIValueField } from "@/protobuf/ui_pb";
	import type { TextInputType } from "../types";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, inputType, disabled } = defineProps<{
		field: UIValueField;
		inputType: TextInputType;
		disabled?: boolean;
	}>();

	const inputId = useId();
	const textData = computed(() =>
		field.value.case === "text" ? field.value.value : undefined,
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
				:type="inputType"
				:value="textData?.value ?? ''"
				:maxlength="textData?.maxLength"
				:disabled="isDisabled"
				:aria-describedby="describedBy"
			/>
		</template>
	</FieldWrapper>
</template>
