<script setup lang="ts">
	import { onMounted, onUnmounted, useId } from "vue";
	import ElementTreeContainer from "@/components/elements/ElementTreeContainer.vue";
	import { useAsyncAction } from "@/composables/useAsyncAction";
	import { useUIElementStore } from "@/stores/ui_elements";

	const headingId = useId();
	const uiStore = useUIElementStore();
	const { isLoading, errorMessage, run } = useAsyncAction(
		(signal: AbortSignal) => uiStore.loadElementsFromServer({ signal }),
	);

	let loadController: AbortController | null = null;

	onMounted(() => {
		if (uiStore.isLoaded) {
			return;
		}
		loadController = new AbortController();
		void run(loadController.signal);
	});

	onUnmounted(() => {
		loadController?.abort();
		loadController = null;
	});
</script>

<template>
	<section :aria-labelledby="headingId">
		<h1 :id="headingId">Timer Settings</h1>

		<p v-if="isLoading" role="status">Loading timer settings…</p>
		<p v-else-if="errorMessage" role="alert">{{ errorMessage }}</p>
		<ElementTreeContainer v-else element-key="timers" />
	</section>
</template>
