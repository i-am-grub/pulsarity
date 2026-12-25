<!-- Presentational dispatcher for UIValueField controls -->

<script setup lang="ts">
	import { computed } from "vue";
	import { pulsarity } from "@/protobuf/pulsarity_pb";
	import CheckboxField from "./value_fields/CheckboxField.vue";
	import DateField from "./value_fields/DateField.vue";
	import DatetimeField from "./value_fields/DatetimeField.vue";
	import NumberField from "./value_fields/NumberField.vue";
	import RangeField from "./value_fields/RangeField.vue";
	import SelectField from "./value_fields/SelectField.vue";
	import TextInputField from "./value_fields/TextInputField.vue";
	import TimeField from "./value_fields/TimeField.vue";
	import type { TextInputType } from "./types";

	const { field, disabled } = defineProps<{
		field: pulsarity.ui.UIValueField;
		disabled?: boolean;
	}>();

	const TEXT_INPUT_TYPES = {
		[pulsarity.ui.FieldType.FIELD_TYPE_TEXT]: "text",
		[pulsarity.ui.FieldType.FIELD_TYPE_EMAIL]: "email",
		[pulsarity.ui.FieldType.FIELD_TYPE_PASSWORD]: "password",
		[pulsarity.ui.FieldType.FIELD_TYPE_TEL]: "tel",
		[pulsarity.ui.FieldType.FIELD_TYPE_URL]: "url",
	} as const satisfies Partial<Record<pulsarity.ui.FieldType, TextInputType>>;

	const textInputType = computed<TextInputType | undefined>(() => {
		switch (field.fieldType) {
			case pulsarity.ui.FieldType.FIELD_TYPE_TEXT:
			case pulsarity.ui.FieldType.FIELD_TYPE_EMAIL:
			case pulsarity.ui.FieldType.FIELD_TYPE_PASSWORD:
			case pulsarity.ui.FieldType.FIELD_TYPE_TEL:
			case pulsarity.ui.FieldType.FIELD_TYPE_URL:
				return TEXT_INPUT_TYPES[field.fieldType];
			default:
				return undefined;
		}
	});
</script>

<template>
	<template v-if="field.visible">
		<TextInputField
			v-if="textInputType !== undefined"
			:field="field"
			:input-type="textInputType"
			:disabled="disabled"
		/>
		<NumberField
			v-else-if="field.fieldType === pulsarity.ui.FieldType.FIELD_TYPE_NUMBER"
			:field="field"
			:disabled="disabled"
		/>
		<RangeField
			v-else-if="field.fieldType === pulsarity.ui.FieldType.FIELD_TYPE_RANGE"
			:field="field"
			:disabled="disabled"
		/>
		<SelectField
			v-else-if="field.fieldType === pulsarity.ui.FieldType.FIELD_TYPE_SELECT"
			:field="field"
			:disabled="disabled"
		/>
		<CheckboxField
			v-else-if="field.fieldType === pulsarity.ui.FieldType.FIELD_TYPE_CHECKBOX"
			:field="field"
			:disabled="disabled"
		/>
		<DatetimeField
			v-else-if="field.fieldType === pulsarity.ui.FieldType.FIELD_TYPE_DATETIME"
			:field="field"
			:disabled="disabled"
		/>
		<DateField
			v-else-if="field.fieldType === pulsarity.ui.FieldType.FIELD_TYPE_DATE"
			:field="field"
			:disabled="disabled"
		/>
		<TimeField
			v-else-if="field.fieldType === pulsarity.ui.FieldType.FIELD_TYPE_TIME"
			:field="field"
			:disabled="disabled"
		/>
	</template>
</template>
