<!-- Basic settings panel -->

<script setup lang="ts">
	defineProps<{
		section?: string;
		page?: string;
		panel?: string;
	}>();
</script>

<template>
	<div class="settings-panel">
		<p>Section: {{ section }}</p>
		<p>Page: {{ page }}</p>
		<p>Panel: {{ panel }}</p>
	</div>
</template>

<style></style>
