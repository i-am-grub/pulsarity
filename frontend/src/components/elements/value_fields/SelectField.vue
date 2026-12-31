<!-- Presentational select dropdown or custom-value datalist field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import { resolveLocalizedText } from "@/i18n";
	import type { UIValueField } from "@/protobuf/ui_pb";
	import type { UIValueUpdate } from "../types";
	import FieldWrapper from "./FieldWrapper.vue";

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

	const inputId = useId();
	const datalistId = useId();

	const selectData = computed(() =>
		field.value.case === "select" ? field.value.value : undefined,
	);
	const isDisabled = computed(() => disabled || field.disabled);
	const allowCustom = computed(() => selectData.value?.allowCustom === true);

	const options = computed<readonly (readonly [string, string])[]>(() =>
		Object.entries(selectData.value?.mapping ?? {}).map(([key, label]) => [
			key,
			resolveLocalizedText(label),
		]),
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
			const label = resolveLocalizedText(select.mapping[select.selected]);
			if (label) {
				return getOptionValue(key, label);
			}
		}
		return "";
	});

	function onCustomChange(event: Event): void {
		const target = event.target as HTMLInputElement;
		if (field.nullable && target.value === "") {
			emit("update", { kind: "clear" });
			return;
		}
		emit("update", { kind: "customValue", value: target.value });
	}

	function onSelectChange(event: Event): void {
		const raw = (event.target as HTMLSelectElement).value;
		if (raw === "") {
			if (field.nullable) {
				emit("update", { kind: "clear" });
			}
			return;
		}
		const parsed = Number(raw);
		if (Number.isInteger(parsed) && parsed >= 0) {
			emit("update", { kind: "optionId", value: parsed });
		}
	}
</script>

<template>
	<FieldWrapper
		:label="field.label"
		:description="field.description"
		:error="error"
		:input-id="inputId"
	>
		<template #default="{ describedBy, invalid }">
			<template v-if="allowCustom">
				<input
					:id="inputId"
					type="text"
					:list="datalistId"
					:value="customInputValue"
					:disabled="isDisabled"
					:aria-describedby="describedBy"
					:aria-invalid="invalid || undefined"
					@change="onCustomChange"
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
				:aria-invalid="invalid || undefined"
				@change="onSelectChange"
			>
				<option v-if="field.nullable" value="">—</option>
				<option v-else-if="selectedKey === ''" value="" disabled hidden />
				<option v-for="[key, label] in options" :key="key" :value="key">
					{{ label }}
				</option>
			</select>
		</template>
	</FieldWrapper>
</template>
