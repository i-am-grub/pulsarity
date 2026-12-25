import { defineStore } from "pinia";
import { computed, shallowRef } from "vue";
import {
	authCheck,
	loginUser,
	logoutUser,
	resetPassword,
	type HttpRequestOptions,
	type UserInfo,
} from "@/api/http";
import { setWebsocketMode } from "@/api/ws/client";
import { WebSocketMode, type WebSocketModeType } from "@/api/ws/types";
import { isAbortError } from "@/composables/useAsyncAction";

/**
 * Derive the WebSocket connection mode from the user's permission set.
 *
 * Note: The server enforces actual connection permissions; this only selects
 * the client mode to request.
 */
export function resolveWebSocketMode(
	permissions: ReadonlySet<string>,
): WebSocketModeType {
	if (!permissions.has("read_websocket")) {
		return WebSocketMode.OFF;
	}
	return permissions.has("write_websocket")
		? WebSocketMode.DUPLEX
		: WebSocketMode.SIMPLEX;
}

/**
 * Pinia store managing client authentication state and WebSocket access mode.
 */
export const useAuthenticationStore = defineStore("authStore", () => {
	const userState = shallowRef<UserInfo | null>(null);
	const passwordResetRequiredState = shallowRef(false);

	const permissions = computed<ReadonlySet<string>>(
		() => new Set(userState.value?.permissions ?? []),
	);

	const user = computed(() => userState.value);
	const isAuthenticated = computed(
		() => userState.value?.authenticated ?? false,
	);
	const passwordResetRequired = computed(
		() => passwordResetRequiredState.value,
	);
	const authId = computed(() => userState.value?.authId ?? "");
	const username = computed(() => userState.value?.username ?? "");
	const displayName = computed(() => userState.value?.displayName ?? "");

	function applySession(nextUser: UserInfo | null, resetRequired: boolean) {
		userState.value = nextUser;
		passwordResetRequiredState.value = resetRequired;
		setWebsocketMode(resolveWebSocketMode(permissions.value));
	}

	/**
	 * Log the user in with the provided credentials and sync WebSocket mode.
	 *
	 * @throws {HttpApiError} When authentication fails.
	 */
	async function runLoginUser(
		username_: string,
		password: string,
		options?: HttpRequestOptions,
	): Promise<void> {
		try {
			const response = await loginUser(username_, password, options);
			applySession(response.user, response.passwordResetRequired);
		} catch (error) {
			if (isAbortError(error)) {
				return;
			}
			applySession(null, false);
			throw error;
		}
	}

	/**
	 * Log the client out and refresh the session state from the server.
	 *
	 * @throws {HttpApiError} When logout or session refresh fails.
	 */
	async function runLogoutClient(options?: HttpRequestOptions): Promise<void> {
		try {
			await logoutUser(options);
			const response = await authCheck(options);
			applySession(response.user, false);
		} catch (error) {
			if (isAbortError(error)) {
				return;
			}
			throw error;
		}
	}

	/**
	 * Reset the authenticated client's password and refresh session state.
	 *
	 * @throws {HttpApiError} When the password reset request fails.
	 */
	async function runPasswordReset(
		oldPassword: string,
		newPassword: string,
		options?: HttpRequestOptions,
	): Promise<void> {
		try {
			await resetPassword(oldPassword, newPassword, options);
			const response = await authCheck(options);
			applySession(response.user, false);
		} catch (error) {
			if (isAbortError(error)) {
				return;
			}
			throw error;
		}
	}

	/**
	 * Query the server for the current authentication status and sync WebSocket mode.
	 *
	 * @throws {HttpApiError} When the auth check request fails.
	 */
	async function checkUserAuthenticated(
		options?: HttpRequestOptions,
	): Promise<void> {
		try {
			const response = await authCheck(options);
			const resetRequired = response.user?.authenticated
				? passwordResetRequiredState.value
				: false;
			applySession(response.user, resetRequired);
		} catch (error) {
			if (isAbortError(error)) {
				return;
			}
			applySession(null, false);
			throw error;
		}
	}

	/**
	 * Check whether the current user holds the given permission key.
	 */
	function hasPermission(permission: string): boolean {
		return permissions.value.has(permission);
	}

	/**
	 * Reset all local authentication state and disconnect the WebSocket.
	 */
	function clear(): void {
		applySession(null, false);
	}

	return {
		user,
		isAuthenticated,
		passwordResetRequired,
		authId,
		username,
		displayName,
		runLoginUser,
		runLogoutClient,
		runPasswordReset,
		checkUserAuthenticated,
		hasPermission,
		clear,
	};
});
