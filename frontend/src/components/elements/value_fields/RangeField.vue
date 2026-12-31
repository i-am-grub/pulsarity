<!-- Presentational range slider input field with numeric readout -->

<script setup lang="ts">
	import { computed, ref, useId, watch } from "vue";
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
	const numberData = computed(() =>
		field.value.case === "number" ? field.value.value : undefined,
	);
	const draftValue = ref<number | undefined>(undefined);
	watch(
		() => numberData.value?.value,
		() => {
			draftValue.value = undefined;
		},
	);

	const displayValue = computed(() => {
		if (draftValue.value !== undefined) {
			return draftValue.value;
		}
		return numberData.value?.value ?? "";
	});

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

	function onInput(event: Event): void {
		const parsed = Number((event.target as HTMLInputElement).value);
		if (Number.isFinite(parsed)) {
			draftValue.value = parsed;
		}
	}

	function onChange(event: Event): void {
		const raw = (event.target as HTMLInputElement).value.trim();
		draftValue.value = undefined;
		if (raw === "") {
			return;
		}
		const parsed = Number(raw);
		if (Number.isFinite(parsed)) {
			emit("update", { kind: "number", value: parsed });
		}
	}

	const canClear = computed(
		() => field.nullable && numberData.value?.value !== undefined,
	);
	const resolvedLabel = computed(() => resolveLocalizedText(field.label));

	function onClear(): void {
		draftValue.value = undefined;
		emit("update", { kind: "clear" });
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
			<input
				:id="inputId"
				type="range"
				:value="displayValue"
				:min="numberData?.min"
				:max="numberData?.max"
				:step="effectiveStep"
				:disabled="isDisabled"
				:aria-describedby="describedBy"
				:aria-invalid="invalid || undefined"
				@input="onInput"
				@change="onChange"
			/>
		</template>
		<template #suffix>
			<output :for="inputId">{{ displayValue }}</output>
			<button
				v-if="canClear"
				type="button"
				:disabled="isDisabled"
				:aria-label="`Clear ${resolvedLabel}`"
				@click="onClear"
			>
				Clear
			</button>
		</template>
	</FieldWrapper>
</template>
