<!-- Presentational dispatcher for UIValueField controls -->

<script setup lang="ts">
	import { computed } from "vue";
	import { FieldType, type UIValueField } from "@/protobuf/ui_pb";
	import CheckboxField from "./value_fields/CheckboxField.vue";
	import DateField from "./value_fields/DateField.vue";
	import DatetimeField from "./value_fields/DatetimeField.vue";
	import NumberField from "./value_fields/NumberField.vue";
	import RangeField from "./value_fields/RangeField.vue";
	import SelectField from "./value_fields/SelectField.vue";
	import TextInputField from "./value_fields/TextInputField.vue";
	import TimeField from "./value_fields/TimeField.vue";
	import type { TextInputType, UIValueUpdate } from "./types";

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

	const TEXT_INPUT_TYPES: ReadonlyMap<FieldType, TextInputType> = new Map([
		[FieldType.TEXT, "text"],
		[FieldType.EMAIL, "email"],
		[FieldType.PASSWORD, "password"],
		[FieldType.TEL, "tel"],
		[FieldType.URL, "url"],
	]);

	const textInputType = computed<TextInputType | undefined>(() =>
		TEXT_INPUT_TYPES.get(field.fieldType),
	);

	function onUpdate(payload: UIValueUpdate): void {
		emit("update", payload);
	}
</script>

<template>
	<template v-if="field.visible">
		<TextInputField
			v-if="textInputType !== undefined"
			:field="field"
			:input-type="textInputType"
			:disabled="disabled"
			:error="error"
			@update="onUpdate"
		/>
		<NumberField
			v-else-if="field.fieldType === FieldType.NUMBER"
			:field="field"
			:disabled="disabled"
			:error="error"
			@update="onUpdate"
		/>
		<RangeField
			v-else-if="field.fieldType === FieldType.RANGE"
			:field="field"
			:disabled="disabled"
			:error="error"
			@update="onUpdate"
		/>
		<SelectField
			v-else-if="field.fieldType === FieldType.SELECT"
			:field="field"
			:disabled="disabled"
			:error="error"
			@update="onUpdate"
		/>
		<CheckboxField
			v-else-if="field.fieldType === FieldType.CHECKBOX"
			:field="field"
			:disabled="disabled"
			:error="error"
			@update="onUpdate"
		/>
		<DatetimeField
			v-else-if="field.fieldType === FieldType.DATETIME"
			:field="field"
			:disabled="disabled"
			:error="error"
			@update="onUpdate"
		/>
		<DateField
			v-else-if="field.fieldType === FieldType.DATE"
			:field="field"
			:disabled="disabled"
			:error="error"
			@update="onUpdate"
		/>
		<TimeField
			v-else-if="field.fieldType === FieldType.TIME"
			:field="field"
			:disabled="disabled"
			:error="error"
			@update="onUpdate"
		/>
	</template>
</template>
