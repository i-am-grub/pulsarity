import { fromBinary } from "@bufbuild/protobuf";
import { LocalizationDataSchema, ServerDataSchema } from "@/protobuf/http_pb";
import {
	fetchOptionalProtobuf,
	fetchProtobuf,
	type HttpRequestOptions,
} from "./client";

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
		(bytes) => fromBinary(ServerDataSchema, bytes),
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
 * @returns The localization pack, or `null` when the server responds with `204 No Content`.
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getLocalizationPack(
	key: string,
	options?: HttpRequestOptions,
): Promise<LocalizationPack | null> {
	const wire = await fetchOptionalProtobuf(
		`/api/localization-pack/${encodeURIComponent(key)}`,
		(bytes) => fromBinary(LocalizationDataSchema, bytes),
		options,
	);
	if (wire === null) {
		return null;
	}
	return {
		messages: { ...wire.messages },
		pluralization: { ...wire.pluralization },
	};
}
