import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type * as HttpApi from "@/api/http";
import {
	authCheck,
	HttpApiError,
	HttpErrorCode,
	loginUser,
	logoutUser,
	resetPassword,
	type UserInfo,
	type WebSocketAccessLevel,
} from "@/api/http";
import { setWebsocketMode } from "@/api/ws/client";
import { WebSocketMode, type WebSocketModeType } from "@/api/ws/types";
import { resolveWebSocketMode, useAuthenticationStore } from "./auth";

vi.mock("@/api/http", async (importOriginal) => {
	const actual = await importOriginal<typeof HttpApi>();
	return {
		...actual,
		authCheck: vi.fn(),
		loginUser: vi.fn(),
		logoutUser: vi.fn(),
		resetPassword: vi.fn(),
	};
});

vi.mock("@/api/ws/client", () => ({
	setWebsocketMode: vi.fn(),
}));

const mockedAuthCheck = vi.mocked(authCheck);
const mockedLoginUser = vi.mocked(loginUser);
const mockedLogoutUser = vi.mocked(logoutUser);
const mockedResetPassword = vi.mocked(resetPassword);
const mockedSetWebsocketMode = vi.mocked(setWebsocketMode);

function makeUser(overrides: Partial<UserInfo> = {}): UserInfo {
	return {
		authenticated: true,
		authId: "u-1",
		username: "viewer",
		displayName: "Viewer",
		permissions: ["events:read"],
		websocketAccess: "simplex",
		...overrides,
	};
}

function createAbortError(): DOMException {
	return new DOMException("Aborted", "AbortError");
}

describe("resolveWebSocketMode", () => {
	it.each<{
		label: string;
		access: WebSocketAccessLevel | null | undefined;
		expected: WebSocketModeType;
	}>([
		{
			label: "null access",
			access: null,
			expected: WebSocketMode.OFF,
		},
		{
			label: "undefined access",
			access: undefined,
			expected: WebSocketMode.OFF,
		},
		{
			label: "none access",
			access: "none",
			expected: WebSocketMode.OFF,
		},
		{
			label: "simplex access",
			access: "simplex",
			expected: WebSocketMode.SIMPLEX,
		},
		{
			label: "duplex access",
			access: "duplex",
			expected: WebSocketMode.DUPLEX,
		},
	])("returns expected mode for $label", ({ access, expected }) => {
		expect(resolveWebSocketMode(access)).toBe(expected);
	});
});

describe("useAuthenticationStore", () => {
	beforeEach(() => {
		setActivePinia(createPinia());
	});

	it("populates session state and syncs WebSocket mode on runLoginUser", async () => {
		const store = useAuthenticationStore();
		mockedLoginUser.mockResolvedValueOnce({
			passwordResetRequired: true,
			user: makeUser({
				authId: "u-2",
				username: "admin",
				displayName: "Admin",
				permissions: ["events:read", "race:control"],
				websocketAccess: "duplex",
			}),
		});

		await store.runLoginUser("admin", "secret");

		expect(store.isAuthenticated).toBe(true);
		expect(store.passwordResetRequired).toBe(true);
		expect(store.authId).toBe("u-2");
		expect(store.username).toBe("admin");
		expect(store.displayName).toBe("Admin");
		expect(store.hasPermission("race:control")).toBe(true);
		expect(store.hasPermission("nonexistent")).toBe(false);
		expect(mockedSetWebsocketMode).toHaveBeenCalledWith(WebSocketMode.DUPLEX);
	});

	it("leaves existing session intact when runLoginUser is aborted", async () => {
		const store = useAuthenticationStore();
		mockedLoginUser.mockResolvedValueOnce({
			passwordResetRequired: false,
			user: makeUser(),
		});
		await store.runLoginUser("viewer", "pw");

		mockedLoginUser.mockRejectedValueOnce(createAbortError());

		await expect(store.runLoginUser("viewer", "pw")).resolves.toBeUndefined();
		expect(store.isAuthenticated).toBe(true);
	});

	it("clears session and sets WebSocket mode to OFF on non-abort login failure", async () => {
		const store = useAuthenticationStore();
		mockedLoginUser.mockResolvedValueOnce({
			passwordResetRequired: false,
			user: makeUser(),
		});
		await store.runLoginUser("viewer", "pw");

		const authError = new HttpApiError(
			HttpErrorCode.INVALID_CREDENTIALS,
			401,
			"Invalid Credentials",
		);
		mockedLoginUser.mockRejectedValueOnce(authError);

		await expect(store.runLoginUser("viewer", "wrong")).rejects.toThrow(
			authError,
		);
		expect(store.isAuthenticated).toBe(false);
		expect(store.user).toBeNull();
		expect(mockedSetWebsocketMode).toHaveBeenLastCalledWith(WebSocketMode.OFF);
	});

	it("clears passwordResetRequired and refreshes session on runPasswordReset", async () => {
		const store = useAuthenticationStore();
		const admin = makeUser({
			permissions: ["events:read", "race:control"],
			websocketAccess: "duplex",
		});
		mockedLoginUser.mockResolvedValueOnce({
			passwordResetRequired: true,
			user: admin,
		});
		await store.runLoginUser("admin", "old");

		mockedResetPassword.mockResolvedValueOnce(undefined);
		mockedAuthCheck.mockResolvedValueOnce({ status: true, user: admin });

		await store.runPasswordReset("old", "new");

		expect(store.passwordResetRequired).toBe(false);
		expect(store.isAuthenticated).toBe(true);
	});

	it("refreshes session and disconnects WebSocket on runLogoutClient", async () => {
		const store = useAuthenticationStore();
		mockedLoginUser.mockResolvedValueOnce({
			passwordResetRequired: false,
			user: makeUser(),
		});
		await store.runLoginUser("viewer", "pw");

		mockedLogoutUser.mockResolvedValueOnce(undefined);
		mockedAuthCheck.mockResolvedValueOnce({ status: false, user: null });

		await store.runLogoutClient();

		expect(store.isAuthenticated).toBe(false);
		expect(mockedSetWebsocketMode).toHaveBeenLastCalledWith(WebSocketMode.OFF);
	});

	it("swallows AbortError on runPasswordReset and runLogoutClient", async () => {
		const store = useAuthenticationStore();
		mockedResetPassword.mockRejectedValueOnce(createAbortError());
		mockedLogoutUser.mockRejectedValueOnce(createAbortError());

		await expect(store.runPasswordReset("a", "b")).resolves.toBeUndefined();
		await expect(store.runLogoutClient()).resolves.toBeUndefined();
	});

	it("rethrows non-abort errors on runPasswordReset and runLogoutClient without clearing session", async () => {
		const store = useAuthenticationStore();
		mockedLoginUser.mockResolvedValueOnce({
			passwordResetRequired: true,
			user: makeUser(),
		});
		await store.runLoginUser("viewer", "pw");

		mockedResetPassword.mockRejectedValueOnce(new Error("reset failed"));
		await expect(store.runPasswordReset("pw", "new")).rejects.toThrow(
			"reset failed",
		);
		expect(store.isAuthenticated).toBe(true);
		expect(store.passwordResetRequired).toBe(true);

		mockedLogoutUser.mockRejectedValueOnce(new Error("logout failed"));
		await expect(store.runLogoutClient()).rejects.toThrow("logout failed");
		expect(store.isAuthenticated).toBe(true);
	});

	it("preserves passwordResetRequired on checkUserAuthenticated when still authenticated and clears when unauthenticated", async () => {
		const store = useAuthenticationStore();
		const user = makeUser();
		mockedLoginUser.mockResolvedValueOnce({
			passwordResetRequired: true,
			user,
		});
		await store.runLoginUser("viewer", "pw");

		mockedAuthCheck.mockResolvedValueOnce({ status: true, user });
		await store.checkUserAuthenticated();
		expect(store.passwordResetRequired).toBe(true);

		mockedAuthCheck.mockResolvedValueOnce({
			status: false,
			user: makeUser({ authenticated: false }),
		});
		await store.checkUserAuthenticated();
		expect(store.passwordResetRequired).toBe(false);
		expect(store.isAuthenticated).toBe(false);

		mockedAuthCheck.mockResolvedValueOnce({ status: false, user: null });
		await store.checkUserAuthenticated();
		expect(store.passwordResetRequired).toBe(false);
		expect(store.isAuthenticated).toBe(false);
	});

	it("ignores AbortError and clears session on non-abort error in checkUserAuthenticated", async () => {
		const store = useAuthenticationStore();
		mockedAuthCheck.mockRejectedValueOnce(createAbortError());
		await expect(store.checkUserAuthenticated()).resolves.toBeUndefined();

		mockedAuthCheck.mockRejectedValueOnce(new Error("boom"));
		await expect(store.checkUserAuthenticated()).rejects.toThrow("boom");
		expect(store.user).toBeNull();
	});

	it("resets all local state and sets WebSocket mode to OFF on clear()", async () => {
		const store = useAuthenticationStore();
		mockedLoginUser.mockResolvedValueOnce({
			passwordResetRequired: true,
			user: makeUser({
				permissions: ["events:read", "race:control"],
				websocketAccess: "duplex",
			}),
		});
		await store.runLoginUser("admin", "pw");

		store.clear();

		expect(store.user).toBeNull();
		expect(store.isAuthenticated).toBe(false);
		expect(store.passwordResetRequired).toBe(false);
		expect(store.authId).toBe("");
		expect(store.username).toBe("");
		expect(store.displayName).toBe("");
		expect(mockedSetWebsocketMode).toHaveBeenLastCalledWith(WebSocketMode.OFF);
	});
});
