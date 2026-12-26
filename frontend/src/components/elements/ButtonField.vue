<!-- Presentational button field -->

<script setup lang="ts">
	import type { UIButtonField } from "@/protobuf/ui_pb";

	const { field, disabled } = defineProps<{
		field: UIButtonField;
		disabled?: boolean;
	}>();
</script>

<template>
	<button type="button" class="button-field" :disabled="disabled">
		{{ field.text }}
	</button>
</template>
