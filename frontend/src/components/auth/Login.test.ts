import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia } from "pinia";
import { afterEach, describe, expect, it, vi } from "vitest";
import type * as HttpApi from "@/api/http";
import {
	HttpApiError,
	HttpErrorCode,
	loginUser,
	type LoginResult,
	type UserInfo,
} from "@/api/http";
import Login from "./Login.vue";

vi.mock("@/api/http", async (importOriginal) => {
	const actual = await importOriginal<typeof HttpApi>();
	return {
		...actual,
		loginUser: vi.fn(),
	};
});

vi.mock("@/api/ws/client", () => ({
	setWebsocketMode: vi.fn(),
}));

const mockedLoginUser = vi.mocked(loginUser);

function makeUser(overrides: Partial<UserInfo> = {}): UserInfo {
	return {
		authenticated: true,
		authId: "u-1",
		username: "pilot",
		displayName: "Pilot",
		permissions: [],
		websocketAccess: "none",
		...overrides,
	};
}

describe("Login.vue", () => {
	let wrapper: VueWrapper | undefined;

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("submits credentials, disables controls while loading, and emits success(password)", async () => {
		let resolveLogin: ((result: LoginResult) => void) | undefined;
		mockedLoginUser.mockImplementationOnce(
			() =>
				new Promise((resolve) => {
					resolveLogin = resolve;
				}),
		);

		wrapper = mount(Login, {
			global: { plugins: [createPinia()] },
		});
		const usernameInput = wrapper.get('input[name="username"]');
		const passwordInput = wrapper.get('input[name="password"]');
		const submitButton = wrapper.get('button[type="submit"]');

		await usernameInput.setValue("pilot");
		await passwordInput.setValue("secret123");
		await wrapper.get("form").trigger("submit");

		expect((usernameInput.element as HTMLInputElement).disabled).toBe(true);
		expect((passwordInput.element as HTMLInputElement).disabled).toBe(true);
		expect((submitButton.element as HTMLButtonElement).disabled).toBe(true);
		expect(submitButton.text()).toBe("Logging in...");

		resolveLogin?.({
			passwordResetRequired: false,
			user: makeUser(),
		});
		await flushPromises();

		expect(mockedLoginUser).toHaveBeenCalledWith(
			"pilot",
			"secret123",
			undefined,
		);
		expect(wrapper.emitted("success")).toStrictEqual([["secret123"]]);
		expect((submitButton.element as HTMLButtonElement).disabled).toBe(false);
		expect(wrapper.get('[role="alert"]').text()).toBe("");
	});

	it("shows error in role=alert and does not emit success when login fails", async () => {
		mockedLoginUser.mockRejectedValueOnce(
			new HttpApiError(
				HttpErrorCode.INVALID_CREDENTIALS,
				401,
				"Invalid Credentials",
			),
		);

		wrapper = mount(Login, {
			global: { plugins: [createPinia()] },
		});
		await wrapper.get('input[name="username"]').setValue("pilot");
		await wrapper.get('input[name="password"]').setValue("wrong");
		await wrapper.get("form").trigger("submit");
		await flushPromises();

		expect(wrapper.emitted("success")).toBeUndefined();
		expect(wrapper.get('[role="alert"]').text()).toBe("Invalid Credentials");
		expect(
			(wrapper.get('button[type="submit"]').element as HTMLButtonElement)
				.disabled,
		).toBe(false);
	});
});
