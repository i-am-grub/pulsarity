<!-- Shared wrapper for value field controls with accessible label association -->

<script setup lang="ts">
	defineProps<{
		/** Accessible label text rendered for the field control. */
		label: string;
		/** Unique DOM id linking the label to its form control. */
		inputId: string;
	}>();

	defineSlots<{
		default(): unknown;
		suffix?(): unknown;
	}>();
</script>

<template>
	<div class="value-field">
		<label :for="inputId">{{ label }}</label>
		<slot />
		<slot name="suffix" />
	</div>
</template>
