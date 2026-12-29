<!-- Presentational select dropdown or custom-value datalist field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import type { UIValueField } from "@/protobuf/ui_pb";
	import FieldWrapper from "./FieldWrapper.vue";

	const { field, disabled } = defineProps<{
		field: UIValueField;
		disabled?: boolean;
	}>();

	const inputId = useId();
	const datalistId = useId();

	const selectData = computed(() =>
		field.value.case === "select" ? field.value.value : undefined,
	);
	const isDisabled = computed(() => disabled || field.disabled);
	const allowCustom = computed(() => selectData.value?.allowCustom === true);

	const options = computed<readonly (readonly [string, string])[]>(() =>
		Object.entries(selectData.value?.mapping ?? {}),
	);

	const selectedKey = computed<string>(() => {
		const select = selectData.value;
		if (select?.selected === undefined) {
			return "";
		}
		const key = String(select.selected);
		return Object.hasOwn(select.mapping, key) ? key : "";
	});

	function getOptionValue(key: string, label: string): string {
		const optionValues = selectData.value?.optionValues;
		if (optionValues && Object.hasOwn(optionValues, key)) {
			return optionValues[Number(key)] ?? label;
		}
		return label;
	}

	const customInputValue = computed<string>(() => {
		const select = selectData.value;
		if (!select) {
			return "";
		}
		if (select.customValue !== undefined) {
			return select.customValue;
		}
		if (select.selected !== undefined) {
			const key = String(select.selected);
			const label = select.mapping[select.selected];
			if (label !== undefined) {
				return getOptionValue(key, label);
			}
		}
		return "";
	});
</script>

<template>
	<FieldWrapper
		:label="field.label"
		:description="field.description"
		:input-id="inputId"
	>
		<template #default="{ describedBy }">
			<template v-if="allowCustom">
				<input
					:id="inputId"
					type="text"
					:list="datalistId"
					:value="customInputValue"
					:disabled="isDisabled"
					:aria-describedby="describedBy"
				/>
				<datalist :id="datalistId">
					<option
						v-for="[key, label] in options"
						:key="key"
						:value="getOptionValue(key, label)"
					>
						{{ label }}
					</option>
				</datalist>
			</template>
			<select
				v-else
				:id="inputId"
				:value="selectedKey"
				:disabled="isDisabled"
				:aria-describedby="describedBy"
			>
				<option v-if="selectedKey === ''" value="" disabled hidden />
				<option v-for="[key, label] in options" :key="key" :value="key">
					{{ label }}
				</option>
			</select>
		</template>
	</FieldWrapper>
</template>
