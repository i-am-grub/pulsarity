<!-- Presentational text-family input field (text, email, password, tel, url) -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import { resolveLocalizedText } from "@/i18n";
	import type { UIValueField } from "@/protobuf/ui_pb";
	import type { TextInputType, UIValueUpdate } from "../types";
	import FieldWrapper from "./FieldWrapper.vue";

	const {
		field,
		inputType,
		disabled,
		error = "",
	} = defineProps<{
		field: UIValueField;
		inputType: TextInputType;
		disabled?: boolean;
		error?: string;
	}>();

	const emit = defineEmits<{
		update: [payload: UIValueUpdate];
	}>();

	const inputId = useId();
	const textData = computed(() =>
		field.value.case === "text" ? field.value.value : undefined,
	);
	const isDisabled = computed(() => disabled || field.disabled);
	const canClear = computed(
		() => field.nullable && textData.value?.value !== undefined,
	);
	const resolvedLabel = computed(() => resolveLocalizedText(field.label));

	function onChange(event: Event): void {
		const target = event.target as HTMLInputElement;
		emit("update", { kind: "text", value: target.value });
	}

	function onClear(): void {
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
				:type="inputType"
				:value="textData?.value ?? ''"
				:maxlength="textData?.maxLength"
				:disabled="isDisabled"
				:aria-describedby="describedBy"
				:aria-invalid="invalid || undefined"
				@change="onChange"
			/>
		</template>
		<template v-if="canClear" #suffix>
			<button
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
