import { defineComponent } from "vue";
import { createI18n } from "vue-i18n";
import { mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { LocalizationPack } from "@/api/http";

const getLocalizationPackMock =
	vi.fn<
		(
			key: string,
			options?: { readonly signal?: AbortSignal },
		) => Promise<LocalizationPack | null>
	>();

vi.mock("@/api/http", () => ({
	getLocalizationPack: getLocalizationPackMock,
}));

function makePack(overrides: Partial<LocalizationPack> = {}): LocalizationPack {
	return {
		messages: { greeting: "Hello" },
		pluralization: {},
		...overrides,
	};
}

async function loadFreshI18nModule() {
	vi.resetModules();
	return import("./index");
}

describe("i18n localization pack loader", () => {
	beforeEach(() => {
		getLocalizationPackMock.mockReset();
		document.documentElement.lang = "";
	});

	it("loads, registers, and caches a localization pack", async () => {
		const { i18n, loadLocalizationPack } = await loadFreshI18nModule();
		getLocalizationPackMock.mockResolvedValueOnce(
			makePack({
				messages: { greeting: "Hello" },
				pluralization: { lap: "1 lap | {n} laps" },
			}),
		);

		await expect(loadLocalizationPack("en-us")).resolves.toBe(true);
		expect(i18n.global.t("messages.greeting")).toBe("Hello");
		expect(getLocalizationPackMock).toHaveBeenCalledTimes(1);

		await expect(loadLocalizationPack("en-us")).resolves.toBe(true);
		expect(getLocalizationPackMock).toHaveBeenCalledTimes(1);
	});

	it("returns false for missing (204) packs without caching the miss", async () => {
		const { loadLocalizationPack } = await loadFreshI18nModule();
		getLocalizationPackMock
			.mockResolvedValueOnce(null)
			.mockResolvedValueOnce(makePack({ messages: { hello: "Hola" } }));

		await expect(loadLocalizationPack("es")).resolves.toBe(false);
		await expect(loadLocalizationPack("es")).resolves.toBe(true);
		expect(getLocalizationPackMock).toHaveBeenCalledTimes(2);
	});

	it("deduplicates concurrent non-abortable loads for the same key", async () => {
		const { loadLocalizationPack } = await loadFreshI18nModule();

		let resolveFirst: ((pack: LocalizationPack | null) => void) | undefined;
		getLocalizationPackMock.mockImplementationOnce(
			() =>
				new Promise((resolve) => {
					resolveFirst = resolve;
				}),
		);

		const p1 = loadLocalizationPack("de");
		const p2 = loadLocalizationPack("de");
		expect(getLocalizationPackMock).toHaveBeenCalledTimes(1);

		resolveFirst?.(makePack());
		await expect(Promise.all([p1, p2])).resolves.toStrictEqual([true, true]);
	});

	it("bypasses shared in-flight deduplication for abortable loads", async () => {
		const { loadLocalizationPack } = await loadFreshI18nModule();

		let resolveFirst: ((pack: LocalizationPack | null) => void) | undefined;
		getLocalizationPackMock
			.mockImplementationOnce(
				() =>
					new Promise((resolve) => {
						resolveFirst = resolve;
					}),
			)
			.mockResolvedValueOnce(makePack());

		const sharedLoad = loadLocalizationPack("de");
		const controller = new AbortController();
		const abortableLoad = loadLocalizationPack("de", {
			signal: controller.signal,
		});

		expect(getLocalizationPackMock).toHaveBeenCalledTimes(2);

		resolveFirst?.(makePack());
		await expect(
			Promise.all([sharedLoad, abortableLoad]),
		).resolves.toStrictEqual([true, true]);
	});

	it("cleans up failed in-flight loads so a subsequent retry succeeds", async () => {
		const { loadLocalizationPack } = await loadFreshI18nModule();
		getLocalizationPackMock
			.mockRejectedValueOnce(new Error("timeout"))
			.mockResolvedValueOnce(makePack());

		await expect(loadLocalizationPack("jp")).rejects.toThrow("timeout");
		await expect(loadLocalizationPack("jp")).resolves.toBe(true);
		expect(getLocalizationPackMock).toHaveBeenCalledTimes(2);
	});

	it("switches active locale and updates <html lang> on setLocalizationPack", async () => {
		const { i18n, setLocalizationPack } = await loadFreshI18nModule();
		getLocalizationPackMock.mockResolvedValueOnce(
			makePack({ messages: { hello: "Bonjour" } }),
		);

		await expect(setLocalizationPack("fr")).resolves.toBe(true);
		expect(i18n.global.locale.value).toBe("fr");
		expect(document.documentElement.lang).toBe("fr");
	});

	it("ignores stale out-of-order setLocalizationPack resolutions", async () => {
		const { i18n, setLocalizationPack } = await loadFreshI18nModule();

		let resolveSlowFr: ((pack: LocalizationPack | null) => void) | undefined;
		getLocalizationPackMock
			.mockImplementationOnce(
				() =>
					new Promise((resolve) => {
						resolveSlowFr = resolve;
					}),
			)
			.mockResolvedValueOnce(makePack({ messages: { hello: "Hallo" } }));

		const frPromise = setLocalizationPack("fr");
		const dePromise = setLocalizationPack("de");

		await expect(dePromise).resolves.toBe(true);
		expect(i18n.global.locale.value).toBe("de");
		expect(document.documentElement.lang).toBe("de");

		resolveSlowFr?.(makePack({ messages: { hello: "Bonjour" } }));

		await expect(frPromise).resolves.toBe(false);
		expect(i18n.global.locale.value).toBe("de");
		expect(document.documentElement.lang).toBe("de");
	});
});

describe("useLocalizedMessage", () => {
	it("resolves active locale, en-us fallback, colon keys, and missing fallbacks", async () => {
		const { useLocalizedMessage } = await loadFreshI18nModule();
		const testI18n = createI18n({
			legacy: false,
			locale: "es-es",
			fallbackLocale: "en-us",
			messages: {
				"en-us": {
					messages: {
						core_key: "Core EN",
						"my_plugin:timer_name": "Plugin Timer EN",
					},
				},
				"es-es": {
					messages: {
						core_key: "Core ES",
					},
				},
			},
		});

		const Host = defineComponent({
			setup() {
				const { translateMessage } = useLocalizedMessage();
				return {
					activeHit: translateMessage("core_key", "fallback_core"),
					fallbackHit: translateMessage("my_plugin:timer_name", "my_timer"),
					missingRequired: translateMessage("my_plugin:unknown", "raw_uid"),
					emptyRequired: translateMessage("", "empty_uid"),
					missingOptional: translateMessage("my_plugin:missing_desc"),
					undefinedOptional: translateMessage(undefined),
				};
			},
			template:
				"<div>{{ activeHit }}|{{ fallbackHit }}|{{ missingRequired }}|{{ emptyRequired }}|{{ missingOptional ?? 'NONE' }}|{{ undefinedOptional ?? 'NONE' }}</div>",
		});

		const wrapper = mount(Host, {
			global: { plugins: [testI18n] },
		});

		expect(wrapper.text()).toBe(
			"Core ES|Plugin Timer EN|raw_uid|empty_uid|NONE|NONE",
		);
		wrapper.unmount();
	});
});

describe("resolveLocalizedText", () => {
	it("resolves literal, key with locale fallback, and missing keys", async () => {
		const { create } = await import("@bufbuild/protobuf");
		const { LocalizedTextSchema } = await import("@/protobuf/ui_pb");
		const { i18n, resolveLocalizedText } = await loadFreshI18nModule();

		i18n.global.setLocaleMessage("en-us", {
			messages: { "ext:label": "External EN" },
		});
		i18n.global.setLocaleMessage("es-es", {
			messages: { "ext:es_only": "Solo ES" },
		});
		i18n.global.locale.value = "es-es";

		expect(resolveLocalizedText(undefined)).toBe("");
		expect(resolveLocalizedText("Plain")).toBe("Plain");
		expect(
			resolveLocalizedText(
				create(LocalizedTextSchema, {
					value: { case: "literal", value: "Literal Value" },
				}),
			),
		).toBe("Literal Value");
		expect(
			resolveLocalizedText(
				create(LocalizedTextSchema, {
					value: { case: "key", value: "ext:es_only" },
				}),
			),
		).toBe("Solo ES");
		expect(
			resolveLocalizedText(
				create(LocalizedTextSchema, {
					value: { case: "key", value: "ext:label" },
				}),
			),
		).toBe("External EN");
		expect(
			resolveLocalizedText(
				create(LocalizedTextSchema, {
					value: { case: "key", value: "ext:missing" },
				}),
			),
		).toBe("ext:missing");
	});
});
