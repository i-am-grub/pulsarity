import { pulsarity } from "@/protobuf/pulsarity_pb";
import { fetchProtobuf, type HttpRequestOptions } from "./client";

/**
 * General server and localization metadata.
 */
export interface ServerInfo {
	readonly version: string;
	readonly serverName: string;
	readonly languageVersion: string;
	readonly languagePacks: readonly string[];
}

/**
 * Localization message and pluralization tables for a language pack.
 */
export interface LocalizationPack {
	readonly messages: Readonly<Record<string, string>>;
	readonly pluralization: Readonly<Record<string, string>>;
}

/**
 * Fetches general server version and localization metadata.
 *
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getServerData(
	options?: HttpRequestOptions,
): Promise<ServerInfo> {
	const wire = await fetchProtobuf(
		"/api/server-info",
		(bytes) => pulsarity.http.ServerData.decode(bytes),
		options,
	);
	return {
		version: wire.version,
		serverName: wire.serverName,
		languageVersion: wire.languageVersion,
		languagePacks: [...wire.languagePacks],
	};
}

/**
 * Fetches a localization pack by locale key.
 *
 * @param key - Language pack key (for example, `"en-us"`).
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getLocalizationPack(
	key: string,
	options?: HttpRequestOptions,
): Promise<LocalizationPack> {
	const wire = await fetchProtobuf(
		`/api/localization-pack/${encodeURIComponent(key)}`,
		(bytes) => pulsarity.http.LocalizationData.decode(bytes),
		options,
	);
	return {
		messages: { ...wire.messages },
		pluralization: { ...wire.pluralization },
	};
}
