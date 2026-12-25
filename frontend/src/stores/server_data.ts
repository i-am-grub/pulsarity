import { defineStore } from "pinia";
import { computed, shallowRef } from "vue";
import {
	getServerData,
	type HttpRequestOptions,
	type ServerInfo,
} from "@/api/http";
import { isAbortError } from "@/composables/useAsyncAction";

/**
 * Pinia store containing general server version and localization metadata.
 */
export const useServerStore = defineStore("serverData", () => {
	const serverInfoState = shallowRef<ServerInfo | null>(null);

	const serverInfo = computed(() => serverInfoState.value);
	const systemVersion = computed(() => serverInfoState.value?.version ?? "");
	const systemName = computed(() => serverInfoState.value?.serverName ?? "");
	const languagePackVersion = computed(
		() => serverInfoState.value?.languageVersion ?? "",
	);
	const languagePackKeys = computed<readonly string[]>(
		() => serverInfoState.value?.languagePacks ?? [],
	);

	/**
	 * Fetch general server metadata from the backend.
	 *
	 * @throws {HttpApiError} When the request fails.
	 */
	async function fetchServerData(options?: HttpRequestOptions): Promise<void> {
		try {
			serverInfoState.value = await getServerData(options);
		} catch (error) {
			if (isAbortError(error)) {
				return;
			}
			throw error;
		}
	}

	/**
	 * Clear cached server metadata.
	 */
	function clear(): void {
		serverInfoState.value = null;
	}

	return {
		serverInfo,
		systemName,
		systemVersion,
		languagePackVersion,
		languagePackKeys,
		fetchServerData,
		clear,
	};
});
