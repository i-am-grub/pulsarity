import { create, fromBinary, toBinary } from "@bufbuild/protobuf";
import {
	AuthenticatedResponseSchema,
	LoginRequestSchema,
	LoginResponseSchema,
	ResetPasswordRequestSchema,
	type UserInfo as UserInfoProto,
	WebSocketAccess,
} from "@/protobuf/http_pb";
import {
	fetchProtobuf,
	fetchVoid,
	HttpErrorCode,
	postProtobuf,
	type HttpRequestOptions,
	type StatusErrorEntry,
} from "./client";

/**
 * Server-computed WebSocket access capability for the current session.
 */
export type WebSocketAccessLevel = "none" | "simplex" | "duplex";

/**
 * Authenticated user profile and permission set.
 */
export interface UserInfo {
	readonly authenticated: boolean;
	readonly authId: string;
	readonly username: string;
	readonly displayName: string;
	readonly permissions: readonly string[];
	readonly websocketAccess: WebSocketAccessLevel;
}

/**
 * Current client authentication state.
 */
export interface AuthStatus {
	readonly status: boolean;
	readonly user: UserInfo | null;
}

/**
 * Result of a login attempt.
 */
export interface LoginResult {
	readonly passwordResetRequired: boolean;
	readonly user: UserInfo | null;
}

const LOGIN_ERROR_MAP = {
	401: {
		code: HttpErrorCode.INVALID_CREDENTIALS,
		message: "Invalid Credentials",
	},
} as const satisfies Record<number, StatusErrorEntry>;

const RESET_PASSWORD_ERROR_MAP = {
	400: {
		code: HttpErrorCode.PASSWORD_UNCHANGED,
		message: "New password can not be the same as the old password",
	},
	401: {
		code: HttpErrorCode.INVALID_OLD_PASSWORD,
		message: "Old Password is invalid",
	},
} as const satisfies Record<number, StatusErrorEntry>;

function toWebSocketAccess(access: WebSocketAccess): WebSocketAccessLevel {
	switch (access) {
		case WebSocketAccess.WEBSOCKET_ACCESS_DUPLEX:
			return "duplex";
		case WebSocketAccess.WEBSOCKET_ACCESS_SIMPLEX:
			return "simplex";
		case WebSocketAccess.WEBSOCKET_ACCESS_NONE:
		case WebSocketAccess.WEBSOCKET_ACCESS_UNSPECIFIED:
		default:
			return "none";
	}
}

function toUserInfo(wire: UserInfoProto | undefined): UserInfo | null {
	if (!wire) {
		return null;
	}
	return {
		authenticated: wire.authenticated,
		authId: wire.authId,
		username: wire.username,
		displayName: wire.dispayName,
		permissions: [...wire.permissions],
		websocketAccess: toWebSocketAccess(wire.websocketAccess),
	};
}

/**
 * Gets the current authentication status of the client.
 *
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function authCheck(
	options?: HttpRequestOptions,
): Promise<AuthStatus> {
	const wire = await fetchProtobuf(
		"/api/auth-check",
		(bytes) => fromBinary(AuthenticatedResponseSchema, bytes),
		options,
	);
	return {
		status: wire.status,
		user: toUserInfo(wire.userinfo),
	};
}

/**
 * Attempts to log the client in with the given credentials.
 *
 * @param username - Username for authentication.
 * @param password - Password for authentication.
 * @throws {HttpApiError} With `HttpErrorCode.INVALID_CREDENTIALS` on 401, or
 *     `HttpErrorCode.HTTP_ERROR` on other non-OK statuses.
 */
export async function loginUser(
	username: string,
	password: string,
	options?: HttpRequestOptions,
): Promise<LoginResult> {
	const message = create(LoginRequestSchema, { username, password });
	const encoded = toBinary(LoginRequestSchema, message);
	const response = await postProtobuf(
		"/api/login",
		encoded,
		LOGIN_ERROR_MAP,
		options,
	);

	const buffer = await response.arrayBuffer();
	const wire = fromBinary(LoginResponseSchema, new Uint8Array(buffer));
	return {
		passwordResetRequired: wire.passwordResetRequired,
		user: toUserInfo(wire.userinfo),
	};
}

/**
 * Logs the client out from the server.
 *
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function logoutUser(options?: HttpRequestOptions): Promise<void> {
	await fetchVoid("/api/logout", options);
}

/**
 * Resets the authenticated client's password.
 *
 * @param oldPassword - Current password.
 * @param newPassword - Replacement password (must differ from `oldPassword`).
 * @throws {HttpApiError} With `HttpErrorCode.PASSWORD_UNCHANGED` on 400,
 *     `HttpErrorCode.INVALID_OLD_PASSWORD` on 401, or
 *     `HttpErrorCode.HTTP_ERROR` on other non-OK statuses.
 */
export async function resetPassword(
	oldPassword: string,
	newPassword: string,
	options?: HttpRequestOptions,
): Promise<void> {
	const message = create(ResetPasswordRequestSchema, {
		oldPassword,
		newPassword,
	});
	const encoded = toBinary(ResetPasswordRequestSchema, message);
	await postProtobuf(
		"/api/reset-password",
		encoded,
		RESET_PASSWORD_ERROR_MAP,
		options,
	);
}
