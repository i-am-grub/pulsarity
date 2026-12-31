import { createI18n, useI18n } from "vue-i18n";
import { getLocalizationPack, type HttpRequestOptions } from "@/api/http";
import type { LocalizedText } from "@/protobuf/ui_pb";

export const DEFAULT_LOCALE = "en-us";

export const i18n = createI18n({
	legacy: false,
	locale: DEFAULT_LOCALE,
	fallbackLocale: DEFAULT_LOCALE,
});

const loadedLocales = new Set<string>();
const inFlightLoads = new Map<string, Promise<boolean>>();
let activeLocaleRequestId = 0;

/**
 * Loads a localization pack from the server and registers its messages with
 * Vue I18n. Already-loaded locales return immediately, and concurrent
 * non-abortable loads for the same key share a single request.
 *
 * @param key - Localization pack key to fetch (defaults to `"en-us"`).
 * @param options - Optional HTTP request settings (for example, `AbortSignal`).
 * @returns `true` if the localization pack is available and registered, or
 *   `false` if the server has no pack for `key` (`204 No Content`).
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function loadLocalizationPack(
	key = DEFAULT_LOCALE,
	options?: HttpRequestOptions,
): Promise<boolean> {
	if (loadedLocales.has(key)) {
		return true;
	}

	const isAbortable = options?.signal !== undefined;
	if (!isAbortable) {
		const existing = inFlightLoads.get(key);
		if (existing) {
			return existing;
		}
	}

	const loadPromise = (async (): Promise<boolean> => {
		const data = await getLocalizationPack(key, options);
		if (data === null) {
			return false;
		}
		i18n.global.setLocaleMessage(key, {
			messages: data.messages,
			pluralization: data.pluralization,
		});
		loadedLocales.add(key);
		return true;
	})();

	if (!isAbortable) {
		inFlightLoads.set(key, loadPromise);
		try {
			return await loadPromise;
		} finally {
			if (inFlightLoads.get(key) === loadPromise) {
				inFlightLoads.delete(key);
			}
		}
	}

	return loadPromise;
}

/**
 * Ensures the localization pack for `key` is loaded, then switches the active
 * Vue I18n locale and `<html lang>` attribute to it. If the pack does not exist
 * or another locale switch starts before this one resolves, this call returns
 * `false` without changing the active locale.
 *
 * @param key - Localization pack key to activate (defaults to `"en-us"`).
 * @param options - Optional HTTP request settings (for example, `AbortSignal`).
 * @returns `true` if the active locale was switched to `key`, otherwise `false`.
 * @throws {HttpApiError} When loading an unloaded pack fails.
 */
export async function setLocalizationPack(
	key = DEFAULT_LOCALE,
	options?: HttpRequestOptions,
): Promise<boolean> {
	const requestId = ++activeLocaleRequestId;
	const loaded = await loadLocalizationPack(key, options);

	if (!loaded || requestId !== activeLocaleRequestId) {
		return false;
	}

	i18n.global.locale.value = key;
	if (typeof document !== "undefined") {
		document.documentElement.lang = key;
	}
	return true;
}

/**
 * Function signature for translating backend-supplied localization keys.
 */
export interface LocalizedMessageTranslator {
	(key: string, fallback: string): string;
	(key: string | undefined): string | undefined;
}

/**
 * Composable returning a helper that resolves plain `messages` keys (such as
 * `"ruleset_most_laps_name"` or `"my_plugin:custom_timer"`) against the active
 * locale or `"en-us"` fallback, returning `fallback` when missing.
 */
export function useLocalizedMessage(): {
	readonly translateMessage: LocalizedMessageTranslator;
} {
	const i18nInstance = useI18n();

	function translateMessage(key: string, fallback: string): string;
	function translateMessage(key: string | undefined): string | undefined;
	function translateMessage(
		key: string | undefined,
		fallback?: string,
	): string | undefined {
		if (!key) {
			return fallback;
		}

		const path = `messages.${key}`;
		if (i18nInstance.te(path) || i18nInstance.te(path, DEFAULT_LOCALE)) {
			return i18nInstance.t(path);
		}

		return fallback;
	}

	return { translateMessage };
}

/**
 * Resolves a protobuf `LocalizedText` (or plain string) against the active
 * locale or `"en-us"` fallback, returning the raw key when missing.
 */
export function resolveLocalizedText(
	text: LocalizedText | string | undefined,
): string {
	if (text === undefined) {
		return "";
	}
	if (typeof text === "string") {
		return text;
	}
	if (text.value.case === "literal") {
		return text.value.value;
	}
	if (text.value.case === "key") {
		const key = text.value.value;
		const path = `messages.${key}`;
		if (i18n.global.te(path) || i18n.global.te(path, DEFAULT_LOCALE)) {
			return i18n.global.t(path);
		}
		return key;
	}
	return "";
}
