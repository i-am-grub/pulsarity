<!-- Presentational button field -->

<script setup lang="ts">
	import { computed, useId } from "vue";
	import { resolveLocalizedText } from "@/i18n";
	import type { UIButtonField } from "@/protobuf/ui_pb";

	const {
		field,
		disabled,
		error = "",
	} = defineProps<{
		field: UIButtonField;
		disabled?: boolean;
		error?: string;
	}>();

	const emit = defineEmits<{
		trigger: [];
	}>();

	const descriptionId = useId();
	const errorId = useId();
	const buttonText = computed(() => resolveLocalizedText(field.text));
	const buttonDescription = computed(() =>
		resolveLocalizedText(field.description),
	);
	const isDisabled = computed(() => disabled || field.disabled);
	const describedBy = computed(() => {
		const ids: string[] = [];
		if (buttonDescription.value) {
			ids.push(descriptionId);
		}
		if (error) {
			ids.push(errorId);
		}
		return ids.length > 0 ? ids.join(" ") : undefined;
	});

	function onClick(): void {
		if (!isDisabled.value) {
			emit("trigger");
		}
	}
</script>

<template>
	<div class="button-field">
		<button
			type="button"
			class="button-field__control"
			:disabled="isDisabled"
			:aria-describedby="describedBy"
			@click="onClick"
		>
			{{ buttonText }}
		</button>
		<p
			v-if="buttonDescription"
			:id="descriptionId"
			class="button-field__description"
		>
			{{ buttonDescription }}
		</p>
		<p v-if="error" :id="errorId" class="button-field__error" role="alert">
			{{ error }}
		</p>
	</div>
</template>
