import { create, fromBinary, toBinary } from "@bufbuild/protobuf";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
	AuthenticatedResponseSchema,
	LoginRequestSchema,
	LoginResponseSchema,
	ResetPasswordRequestSchema,
	WebSocketAccess,
} from "@/protobuf/http_pb";
import { authCheck, loginUser, logoutUser, resetPassword } from "./auth";
import { HttpErrorCode } from "./client";

const fetchMock = vi.fn<typeof fetch>();

function protobufResponse(bytes: Uint8Array, status = 200): Response {
	const copy = new Uint8Array(new ArrayBuffer(bytes.byteLength));
	copy.set(bytes);
	return new Response(copy, { status });
}

describe("HTTP auth API", () => {
	beforeEach(() => {
		fetchMock.mockReset();
		vi.stubGlobal("fetch", fetchMock);
	});

	it("authCheck decodes AuthenticatedResponse and maps dispayName to displayName", async () => {
		const encoded = toBinary(
			AuthenticatedResponseSchema,
			create(AuthenticatedResponseSchema, {
				status: true,
				userinfo: {
					authenticated: true,
					authId: "a-1",
					username: "ace",
					dispayName: "Ace Pilot",
					permissions: ["events:read", "pilots:write"],
					websocketAccess: WebSocketAccess.WEBSOCKET_ACCESS_DUPLEX,
				},
			}),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(encoded));

		expect(await authCheck()).toStrictEqual({
			status: true,
			user: {
				authenticated: true,
				authId: "a-1",
				username: "ace",
				displayName: "Ace Pilot",
				permissions: ["events:read", "pilots:write"],
				websocketAccess: "duplex",
			},
		});
	});

	it("authCheck maps omitted userinfo submessage to null", async () => {
		const emptyEncoded = toBinary(
			AuthenticatedResponseSchema,
			create(AuthenticatedResponseSchema, { status: false }),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(emptyEncoded));

		expect(await authCheck()).toStrictEqual({ status: false, user: null });
	});

	it("authCheck normalizes an empty userinfo submessage to default field values", async () => {
		const encoded = toBinary(
			AuthenticatedResponseSchema,
			create(AuthenticatedResponseSchema, { status: false, userinfo: {} }),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(encoded));

		expect(await authCheck()).toStrictEqual({
			status: false,
			user: {
				authenticated: false,
				authId: "",
				username: "",
				displayName: "",
				permissions: [],
				websocketAccess: "none",
			},
		});
	});

	it.each<{ wire: WebSocketAccess; expected: string }>([
		{ wire: WebSocketAccess.WEBSOCKET_ACCESS_UNSPECIFIED, expected: "none" },
		{ wire: WebSocketAccess.WEBSOCKET_ACCESS_NONE, expected: "none" },
		{ wire: WebSocketAccess.WEBSOCKET_ACCESS_SIMPLEX, expected: "simplex" },
		{ wire: WebSocketAccess.WEBSOCKET_ACCESS_DUPLEX, expected: "duplex" },
		{ wire: 99 as WebSocketAccess, expected: "none" },
	])(
		"authCheck maps WebSocketAccess $wire to $expected",
		async ({ wire, expected }) => {
			const encoded = toBinary(
				AuthenticatedResponseSchema,
				create(AuthenticatedResponseSchema, {
					status: true,
					userinfo: { websocketAccess: wire },
				}),
			);
			fetchMock.mockResolvedValueOnce(protobufResponse(encoded));

			const result = await authCheck();
			expect(result.user?.websocketAccess).toBe(expected);
		},
	);

	it("loginUser encodes credentials and decodes LoginResponse", async () => {
		const responseBytes = toBinary(
			LoginResponseSchema,
			create(LoginResponseSchema, {
				passwordResetRequired: true,
				userinfo: {
					authenticated: true,
					authId: "a-2",
					username: "admin",
					dispayName: "Administrator",
					permissions: ["events:read"],
					websocketAccess: WebSocketAccess.WEBSOCKET_ACCESS_SIMPLEX,
				},
			}),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(responseBytes));

		const result = await loginUser("admin", "secret");

		expect(result).toStrictEqual({
			passwordResetRequired: true,
			user: {
				authenticated: true,
				authId: "a-2",
				username: "admin",
				displayName: "Administrator",
				permissions: ["events:read"],
				websocketAccess: "simplex",
			},
		});

		const [url, init] = fetchMock.mock.calls[0] ?? [];
		expect(url).toBe("/api/login");
		const sentRequest = fromBinary(
			LoginRequestSchema,
			init?.body as Uint8Array,
		);
		expect(sentRequest.username).toBe("admin");
		expect(sentRequest.password).toBe("secret");
	});

	it("loginUser maps omitted userinfo submessage to null", async () => {
		const responseBytes = toBinary(
			LoginResponseSchema,
			create(LoginResponseSchema, { passwordResetRequired: false }),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(responseBytes));

		expect(await loginUser("admin", "secret")).toStrictEqual({
			passwordResetRequired: false,
			user: null,
		});
	});

	it.each([
		{
			status: 401,
			body: "nope",
			expectedCode: HttpErrorCode.INVALID_CREDENTIALS,
			expectedMessage: "Invalid Credentials",
		},
		{
			status: 500,
			body: "backend error",
			expectedCode: HttpErrorCode.HTTP_ERROR,
			expectedMessage: "backend error",
		},
	])(
		"loginUser maps HTTP $status to $expectedCode",
		async ({ status, body, expectedCode, expectedMessage }) => {
			fetchMock.mockResolvedValueOnce(new Response(body, { status }));

			await expect(loginUser("admin", "wrong")).rejects.toMatchObject({
				code: expectedCode,
				status,
				message: expectedMessage,
			});
		},
	);

	it("resetPassword encodes old and new passwords", async () => {
		fetchMock.mockResolvedValueOnce(new Response(null, { status: 200 }));

		await expect(resetPassword("old-pw", "new-pw")).resolves.toBeUndefined();

		const [url, init] = fetchMock.mock.calls[0] ?? [];
		expect(url).toBe("/api/reset-password");
		const sent = fromBinary(
			ResetPasswordRequestSchema,
			init?.body as Uint8Array,
		);
		expect(sent.oldPassword).toBe("old-pw");
		expect(sent.newPassword).toBe("new-pw");
	});

	it.each([
		{
			status: 400,
			body: "",
			expectedCode: HttpErrorCode.PASSWORD_UNCHANGED,
			expectedMessage: "New password can not be the same as the old password",
		},
		{
			status: 401,
			body: "",
			expectedCode: HttpErrorCode.INVALID_OLD_PASSWORD,
			expectedMessage: "Old Password is invalid",
		},
		{
			status: 503,
			body: "unavailable",
			expectedCode: HttpErrorCode.HTTP_ERROR,
			expectedMessage: "unavailable",
		},
	])(
		"resetPassword maps HTTP $status to $expectedCode",
		async ({ status, body, expectedCode, expectedMessage }) => {
			fetchMock.mockResolvedValueOnce(new Response(body, { status }));

			await expect(resetPassword("old", "new")).rejects.toMatchObject({
				code: expectedCode,
				status,
				message: expectedMessage,
			});
		},
	);

	it("logoutUser requests /api/logout", async () => {
		fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));

		await expect(logoutUser()).resolves.toBeUndefined();
		expect(fetchMock).toHaveBeenCalledWith("/api/logout", {
			signal: undefined,
		});
	});
});
