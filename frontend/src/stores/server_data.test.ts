import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { getServerData, type ServerInfo } from "@/api/http";
import { useServerStore } from "./server_data";

vi.mock("@/api/http", () => ({
	getServerData: vi.fn(),
}));

const mockedGetServerData = vi.mocked(getServerData);

function makeServerInfo(overrides: Partial<ServerInfo> = {}): ServerInfo {
	return {
		version: "1.2.3",
		serverName: "Club Timer",
		languageVersion: "2026.1",
		languagePacks: ["en-us", "fr-fr"],
		...overrides,
	};
}

describe("useServerStore", () => {
	beforeEach(() => {
		setActivePinia(createPinia());
	});

	it("exposes empty defaults before server data is fetched", () => {
		const store = useServerStore();

		expect(store.serverInfo).toBeNull();
		expect(store.systemVersion).toBe("");
		expect(store.systemName).toBe("");
		expect(store.languagePackVersion).toBe("");
		expect(store.languagePackKeys).toStrictEqual([]);
	});

	it("populates server metadata and forwards AbortSignal on fetchServerData", async () => {
		const controller = new AbortController();
		const info = makeServerInfo();
		mockedGetServerData.mockResolvedValueOnce(info);
		const store = useServerStore();

		await store.fetchServerData({ signal: controller.signal });

		expect(mockedGetServerData).toHaveBeenCalledWith({
			signal: controller.signal,
		});
		expect(store.serverInfo).toStrictEqual(info);
		expect(store.systemVersion).toBe("1.2.3");
		expect(store.systemName).toBe("Club Timer");
		expect(store.languagePackVersion).toBe("2026.1");
		expect(store.languagePackKeys).toStrictEqual(["en-us", "fr-fr"]);
	});

	it("replaces cached server metadata on subsequent fetches", async () => {
		const store = useServerStore();
		mockedGetServerData
			.mockResolvedValueOnce(makeServerInfo({ serverName: "First" }))
			.mockResolvedValueOnce(
				makeServerInfo({ serverName: "Second", languagePacks: ["en-us"] }),
			);

		await store.fetchServerData();
		await store.fetchServerData();

		expect(store.systemName).toBe("Second");
		expect(store.languagePackKeys).toStrictEqual(["en-us"]);
	});

	it("swallows AbortError without clearing existing server metadata", async () => {
		const store = useServerStore();
		mockedGetServerData
			.mockResolvedValueOnce(makeServerInfo())
			.mockRejectedValueOnce(new DOMException("Aborted", "AbortError"));

		await store.fetchServerData();
		await expect(store.fetchServerData()).resolves.toBeUndefined();

		expect(store.systemName).toBe("Club Timer");
	});

	it("rethrows non-abort errors without clearing existing server metadata", async () => {
		const store = useServerStore();
		mockedGetServerData
			.mockResolvedValueOnce(makeServerInfo())
			.mockRejectedValueOnce(new Error("server unavailable"));

		await store.fetchServerData();
		await expect(store.fetchServerData()).rejects.toThrow("server unavailable");

		expect(store.systemName).toBe("Club Timer");
	});

	it("resets all metadata to empty defaults on clear()", async () => {
		const store = useServerStore();
		mockedGetServerData.mockResolvedValueOnce(makeServerInfo());
		await store.fetchServerData();

		store.clear();

		expect(store.serverInfo).toBeNull();
		expect(store.systemVersion).toBe("");
		expect(store.systemName).toBe("");
		expect(store.languagePackVersion).toBe("");
		expect(store.languagePackKeys).toStrictEqual([]);
	});
});
