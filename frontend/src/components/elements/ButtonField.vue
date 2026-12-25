<!-- Presentational button field -->

<script setup lang="ts">
	import type { pulsarity } from "@/protobuf/pulsarity_pb";

	const { field, disabled } = defineProps<{
		field: pulsarity.ui.UIButtonField;
		disabled?: boolean;
	}>();
</script>

<template>
	<button type="button" class="button-field" :disabled="disabled">
		{{ field.text }}
	</button>
</template>
