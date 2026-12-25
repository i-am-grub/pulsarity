import { beforeEach, describe, expect, it, vi } from "vitest";
import {
	buildCursorUrl,
	fetchOptionalProtobuf,
	fetchProtobuf,
	fetchVoid,
	HttpApiError,
	HttpErrorCode,
	postProtobuf,
} from "./client";

const fetchMock = vi.fn<typeof fetch>();

function binaryResponse(bytes: Uint8Array, status = 200): Response {
	const copy = new Uint8Array(new ArrayBuffer(bytes.byteLength));
	copy.set(bytes);
	return new Response(copy, { status });
}

describe("HTTP client helpers", () => {
	beforeEach(() => {
		fetchMock.mockReset();
		vi.stubGlobal("fetch", fetchMock);
	});

	it("fetchVoid forwards AbortSignal and resolves on 2xx", async () => {
		const controller = new AbortController();
		fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));

		await expect(
			fetchVoid("/api/logout", { signal: controller.signal }),
		).resolves.toBeUndefined();
		expect(fetchMock).toHaveBeenCalledWith("/api/logout", {
			signal: controller.signal,
		});
	});

	it("fetchVoid throws HttpApiError with response text on non-OK status", async () => {
		fetchMock.mockResolvedValueOnce(
			new Response("Internal boom", { status: 500 }),
		);

		await expect(fetchVoid("/api/logout")).rejects.toMatchObject({
			name: "HttpApiError",
			code: HttpErrorCode.HTTP_ERROR,
			status: 500,
			message: "Internal boom",
		});
	});

	it("fetchProtobuf decodes binary body and forwards AbortSignal", async () => {
		const controller = new AbortController();
		fetchMock.mockResolvedValueOnce(binaryResponse(new Uint8Array([1, 2, 3])));

		const decoded = await fetchProtobuf(
			"/api/data",
			(bytes) => Array.from(bytes),
			{ signal: controller.signal },
		);

		expect(decoded).toStrictEqual([1, 2, 3]);
		expect(fetchMock).toHaveBeenCalledWith("/api/data", {
			signal: controller.signal,
		});
	});

	it("fetchProtobuf throws HttpApiError with status and message on non-OK", async () => {
		fetchMock.mockResolvedValueOnce(new Response("Not Found", { status: 404 }));

		await expect(
			fetchProtobuf("/api/missing", (bytes) => bytes),
		).rejects.toMatchObject({
			name: "HttpApiError",
			code: HttpErrorCode.HTTP_ERROR,
			status: 404,
			message: "Not Found",
		});
	});

	it("fetchOptionalProtobuf returns null on 204", async () => {
		fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));

		await expect(
			fetchOptionalProtobuf("/api/item", (bytes) => Array.from(bytes)),
		).resolves.toBeNull();
	});

	it.each([
		{ label: "non-empty payload", bytes: [7, 8] },
		{ label: "empty 0-byte payload", bytes: [] },
	])("fetchOptionalProtobuf decodes 200 $label", async ({ bytes }) => {
		fetchMock.mockResolvedValueOnce(binaryResponse(new Uint8Array(bytes)));

		await expect(
			fetchOptionalProtobuf("/api/item", (decoded) => Array.from(decoded)),
		).resolves.toStrictEqual(bytes);
	});

	it("fetchOptionalProtobuf throws HttpApiError on non-OK status", async () => {
		fetchMock.mockResolvedValueOnce(new Response("Forbidden", { status: 403 }));

		await expect(
			fetchOptionalProtobuf("/api/item", (bytes) => Array.from(bytes)),
		).rejects.toMatchObject({
			name: "HttpApiError",
			code: HttpErrorCode.HTTP_ERROR,
			status: 403,
			message: "Forbidden",
		});
	});

	it("postProtobuf sends protobuf content type, defensive body copy, and AbortSignal", async () => {
		const controller = new AbortController();
		fetchMock.mockResolvedValueOnce(new Response("ok", { status: 200 }));
		const payload = new Uint8Array([9, 10]);

		await postProtobuf("/api/login", payload, undefined, {
			signal: controller.signal,
		});
		payload[0] = 99;

		const [url, init] = fetchMock.mock.calls[0] ?? [];
		expect(url).toBe("/api/login");
		expect(init?.method).toBe("POST");
		expect(init?.headers).toStrictEqual({
			"Content-Type": "application/x-protobuf",
		});
		expect(init?.signal).toBe(controller.signal);
		expect(init?.body).toBeInstanceOf(Uint8Array);
		expect(Array.from(init?.body as Uint8Array)).toStrictEqual([9, 10]);
	});

	it("postProtobuf accepts an empty Uint8Array payload", async () => {
		fetchMock.mockResolvedValueOnce(new Response(null, { status: 200 }));

		await postProtobuf("/api/empty", new Uint8Array(0));

		const [, init] = fetchMock.mock.calls[0] ?? [];
		expect(init?.body).toBeInstanceOf(Uint8Array);
		expect((init?.body as Uint8Array).byteLength).toBe(0);
	});

	it("postProtobuf maps configured statusErrors and falls back to HTTP_ERROR", async () => {
		const payload = new Uint8Array([9, 10]);
		const statusErrors = {
			401: {
				code: HttpErrorCode.INVALID_CREDENTIALS,
				message: "Invalid Credentials",
			},
		};

		fetchMock.mockResolvedValueOnce(new Response("raw 401", { status: 401 }));
		await expect(
			postProtobuf("/api/login", payload, statusErrors),
		).rejects.toMatchObject({
			code: HttpErrorCode.INVALID_CREDENTIALS,
			status: 401,
			message: "Invalid Credentials",
		});

		fetchMock.mockResolvedValueOnce(
			new Response("service down", { status: 503 }),
		);
		await expect(
			postProtobuf("/api/login", payload, statusErrors),
		).rejects.toMatchObject({
			code: HttpErrorCode.HTTP_ERROR,
			status: 503,
			message: "service down",
		});
	});

	it("HttpApiError preserves name, code, status, and message", () => {
		const err = new HttpApiError(
			HttpErrorCode.INVALID_OLD_PASSWORD,
			401,
			"Old Password is invalid",
		);

		expect(err).toBeInstanceOf(Error);
		expect(err.name).toBe("HttpApiError");
		expect(err.code).toBe(HttpErrorCode.INVALID_OLD_PASSWORD);
		expect(err.status).toBe(401);
		expect(err.message).toBe("Old Password is invalid");
	});
});

describe("buildCursorUrl", () => {
	it.each([
		{
			label: "standard path with trailing slash",
			basePath: "/api/pilots/",
			cursor: 42,
			limit: 25,
			expected: "/api/pilots/?cursor=42&limit=25",
		},
		{
			label: "zero cursor and zero limit",
			basePath: "/api/events/",
			cursor: 0,
			limit: 0,
			expected: "/api/events/?cursor=0&limit=0",
		},
		{
			label: "negative cursor and limit",
			basePath: "/api/rounds/1/heats",
			cursor: -1,
			limit: -10,
			expected: "/api/rounds/1/heats?cursor=-1&limit=-10",
		},
		{
			label: "large integer cursor and limit",
			basePath: "/api/pilots/",
			cursor: 9_007_199_254_740_991,
			limit: 10_000,
			expected: "/api/pilots/?cursor=9007199254740991&limit=10000",
		},
		{
			label: "empty basePath",
			basePath: "",
			cursor: 5,
			limit: 10,
			expected: "?cursor=5&limit=10",
		},
	])(
		"builds expected query string for $label",
		({ basePath, cursor, limit, expected }) => {
			expect(buildCursorUrl(basePath, cursor, limit)).toBe(expected);
		},
	);
});
