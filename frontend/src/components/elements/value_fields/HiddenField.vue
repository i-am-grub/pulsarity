<script setup lang="ts">
	const props = defineProps<{
		id: number;
	}>();

	const hidden_id = "hidden_" + props.id.toString();
</script>

<template>
	<input :id="hidden_id" type="hidden" />
</template>
