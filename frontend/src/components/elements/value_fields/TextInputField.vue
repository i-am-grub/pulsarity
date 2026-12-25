<!-- Presentational text-family input field (text, email, password, tel, url) -->

<script setup lang="ts">
	import { useId } from "vue";
	import type { pulsarity } from "@/protobuf/pulsarity_pb";
	import type { TextInputType } from "../types";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, inputType, disabled } = defineProps<{
		field: pulsarity.ui.UIValueField;
		inputType: TextInputType;
		disabled?: boolean;
	}>();

	const inputId = useId();
</script>

<template>
	<FieldWrapper :label="field.description" :input-id="inputId">
		<input
			:id="inputId"
			:type="inputType"
			:value="field.text ?? ''"
			:disabled="disabled"
		/>
	</FieldWrapper>
</template>
