<!-- Presentational numeric input field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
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

	function onChange(event: Event): void {
		const raw = (event.target as HTMLInputElement).value.trim();
		if (raw === "") {
			if (field.nullable) {
				emit("update", { kind: "clear" });
			}
			return;
		}
		const parsed = Number(raw);
		if (Number.isFinite(parsed)) {
			emit("update", { kind: "number", value: parsed });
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
				:aria-invalid="invalid || undefined"
				@change="onChange"
			/>
		</template>
	</FieldWrapper>
</template>
