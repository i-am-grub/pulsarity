<script setup lang="ts">
	import { onMounted, onUnmounted, ref } from "vue";
	import { RouterView } from "vue-router";
	import { useScrollRestoration } from "vue-router/experimental";
	import { useServerStore } from "@/stores/server_data";
	import { closeWebsocketConnection } from "@/api/ws/client";
	import { loadLocalizationPack } from "@/i18n";
	import { useUIElementStore } from "@/stores/ui_elements";
	import { useRaceStore } from "@/stores/race";
	import { initializeRouter } from "@/router";

	const serverStore = useServerStore();
	const uiStore = useUIElementStore();
	const raceStore = useRaceStore();
	useScrollRestoration();

	const isLoading = ref(true);

	/**
	 * Fetch all general data from the server
	 */
	async function mountedData() {
		const tasks = [
			{ name: "server data", promise: serverStore.fetchServerData() },
			{ name: "router initialization", promise: initializeRouter() },
			{ name: "UI elements", promise: uiStore.loadElementsFromServer() },
			{ name: "localization pack", promise: loadLocalizationPack() },
		] as const;

		const results = await Promise.allSettled(tasks.map((task) => task.promise));
		for (const [index, result] of results.entries()) {
			if (result.status === "rejected") {
				const taskName = tasks[index]?.name ?? "startup task";
				console.warn(`Failed to load ${taskName}:`, result.reason);
			}
		}

		isLoading.value = false;
	}

	/**
	 * Load all general data from the server
	 * when the application is mounted
	 */
	onMounted(() => {
		raceStore.initAudioUnlock();
		void mountedData();
	});
	onUnmounted(() => {
		raceStore.disposeAudioUnlock();
		closeWebsocketConnection();
	});
</script>

<template>
	<div v-if="!isLoading"><RouterView /></div>
</template>
