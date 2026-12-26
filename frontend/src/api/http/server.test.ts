import { create, toBinary } from "@bufbuild/protobuf";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { LocalizationDataSchema, ServerDataSchema } from "@/protobuf/http_pb";
import { getLocalizationPack, getServerData } from "./server";

const fetchMock = vi.fn<typeof fetch>();

function protobufResponse(bytes: Uint8Array, status = 200): Response {
	const copy = new Uint8Array(new ArrayBuffer(bytes.byteLength));
	copy.set(bytes);
	return new Response(copy, { status });
}

describe("HTTP server API", () => {
	beforeEach(() => {
		fetchMock.mockReset();
		vi.stubGlobal("fetch", fetchMock);
	});

	it("decodes ServerData into ServerInfo", async () => {
		const bytes = toBinary(
			ServerDataSchema,
			create(ServerDataSchema, {
				version: "1.2.3",
				serverName: "Club Timer",
				languageVersion: "2026.1",
				languagePacks: ["en-us", "fr-fr"],
			}),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(bytes));

		expect(await getServerData()).toStrictEqual({
			version: "1.2.3",
			serverName: "Club Timer",
			languageVersion: "2026.1",
			languagePacks: ["en-us", "fr-fr"],
		});
		expect(fetchMock).toHaveBeenCalledWith("/api/server-info", {
			signal: undefined,
		});
	});

	it("decodes empty ServerData into empty defaults", async () => {
		const bytes = toBinary(ServerDataSchema, create(ServerDataSchema));
		fetchMock.mockResolvedValueOnce(protobufResponse(bytes));

		expect(await getServerData()).toStrictEqual({
			version: "",
			serverName: "",
			languageVersion: "",
			languagePacks: [],
		});
	});

	it("decodes LocalizationData messages and pluralization tables", async () => {
		const bytes = toBinary(
			LocalizationDataSchema,
			create(LocalizationDataSchema, {
				messages: { welcome: "Welcome" },
				pluralization: { heat: "1 heat | {n} heats" },
			}),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(bytes));

		expect(await getLocalizationPack("en-us")).toStrictEqual({
			messages: { welcome: "Welcome" },
			pluralization: { heat: "1 heat | {n} heats" },
		});
	});

	it("decodes empty LocalizationData into empty record maps", async () => {
		const bytes = toBinary(
			LocalizationDataSchema,
			create(LocalizationDataSchema),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(bytes));

		expect(await getLocalizationPack("en-us")).toStrictEqual({
			messages: {},
			pluralization: {},
		});
	});

	it.each([
		{
			label: "slash and space",
			key: "en/us custom",
			expectedUrl: "/api/localization-pack/en%2Fus%20custom",
		},
		{
			label: "query and hash characters",
			key: "fr?v=1#top",
			expectedUrl: "/api/localization-pack/fr%3Fv%3D1%23top",
		},
		{
			label: "empty string key",
			key: "",
			expectedUrl: "/api/localization-pack/",
		},
	])(
		"URL-encodes locale key ($label) in getLocalizationPack",
		async ({ key, expectedUrl }) => {
			const bytes = toBinary(
				LocalizationDataSchema,
				create(LocalizationDataSchema),
			);
			fetchMock.mockResolvedValueOnce(protobufResponse(bytes));

			await getLocalizationPack(key);

			expect(fetchMock).toHaveBeenLastCalledWith(expectedUrl, {
				signal: undefined,
			});
		},
	);

	it("returns null when getLocalizationPack receives 204 No Content", async () => {
		fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));

		expect(await getLocalizationPack("missing")).toBeNull();
	});
});
