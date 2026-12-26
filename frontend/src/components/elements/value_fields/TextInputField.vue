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
	const textValue = computed(() =>
		field.value.case === "text" ? field.value.value : "",
	);
</script>

<template>
	<FieldWrapper :label="field.description" :input-id="inputId">
		<input
			:id="inputId"
			:type="inputType"
			:value="textValue"
			:disabled="disabled"
		/>
	</FieldWrapper>
</template>
