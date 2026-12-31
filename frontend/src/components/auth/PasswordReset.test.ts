import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia, type Pinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type * as HttpApi from "@/api/http";
import {
	authCheck,
	HttpApiError,
	HttpErrorCode,
	loginUser,
	resetPassword,
	type UserInfo,
} from "@/api/http";
import { useAuthenticationStore } from "@/stores/auth";
import PasswordReset from "./PasswordReset.vue";

vi.mock("@/api/http", async (importOriginal) => {
	const actual = await importOriginal<typeof HttpApi>();
	return {
		...actual,
		authCheck: vi.fn(),
		loginUser: vi.fn(),
		resetPassword: vi.fn(),
	};
});

vi.mock("@/api/ws/client", () => ({
	setWebsocketMode: vi.fn(),
}));

const mockedAuthCheck = vi.mocked(authCheck);
const mockedLoginUser = vi.mocked(loginUser);
const mockedResetPassword = vi.mocked(resetPassword);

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

describe("PasswordReset.vue", () => {
	let pinia: Pinia;
	let wrapper: VueWrapper | undefined;

	beforeEach(() => {
		pinia = createPinia();
		setActivePinia(pinia);
	});

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("renders visible old-password input when oldPassword prop is omitted and submits both passwords", async () => {
		let resolveReset: (() => void) | undefined;
		mockedResetPassword.mockImplementationOnce(
			() =>
				new Promise<void>((resolve) => {
					resolveReset = resolve;
				}),
		);
		mockedAuthCheck.mockResolvedValueOnce({
			status: true,
			user: makeUser(),
		});

		wrapper = mount(PasswordReset, {
			global: { plugins: [pinia] },
		});
		const oldInput = wrapper.get('input[name="password"]');
		const newInput = wrapper.get('input[name="new-password"]');
		const submitBtn = wrapper.get('button[type="submit"]');

		expect(oldInput.attributes("type")).toBe("password");
		expect(wrapper.text()).not.toContain("A password change is required.");

		await oldInput.setValue("old-secret");
		await newInput.setValue("new-secret");
		await wrapper.get("form").trigger("submit");

		expect((oldInput.element as HTMLInputElement).disabled).toBe(true);
		expect((newInput.element as HTMLInputElement).disabled).toBe(true);
		expect((submitBtn.element as HTMLButtonElement).disabled).toBe(true);
		expect(submitBtn.text()).toBe("Setting password...");

		resolveReset?.();
		await flushPromises();

		expect(mockedResetPassword).toHaveBeenCalledWith(
			"old-secret",
			"new-secret",
			undefined,
		);
		expect((oldInput.element as HTMLInputElement).disabled).toBe(false);
		expect((newInput.element as HTMLInputElement).disabled).toBe(false);
		expect((submitBtn.element as HTMLButtonElement).disabled).toBe(false);
		expect(wrapper.get('[role="alert"]').text()).toBe("");
	});

	it("uses hidden prefilled input when oldPassword prop is provided and shows required-change banner", async () => {
		const user = makeUser();
		mockedLoginUser.mockResolvedValueOnce({
			passwordResetRequired: true,
			user,
		});
		const authStore = useAuthenticationStore(pinia);
		await authStore.runLoginUser("pilot", "temp-pass");

		mockedResetPassword.mockResolvedValueOnce(undefined);
		mockedAuthCheck.mockResolvedValueOnce({ status: true, user });

		wrapper = mount(PasswordReset, {
			props: { oldPassword: "temp-pass" },
			global: { plugins: [pinia] },
		});

		expect(wrapper.text()).toContain("A password change is required.");
		const oldInput = wrapper.get('input[name="password"]');
		expect(oldInput.attributes("type")).toBe("hidden");
		expect((oldInput.element as HTMLInputElement).value).toBe("temp-pass");

		await wrapper.get('input[name="new-password"]').setValue("better-pass");
		await wrapper.get("form").trigger("submit");
		await flushPromises();

		expect(mockedResetPassword).toHaveBeenCalledWith(
			"temp-pass",
			"better-pass",
			undefined,
		);
	});

	it("displays error message in role=alert when password reset fails", async () => {
		mockedResetPassword.mockRejectedValueOnce(
			new HttpApiError(
				HttpErrorCode.PASSWORD_UNCHANGED,
				400,
				"New password can not be the same as the old password",
			),
		);

		wrapper = mount(PasswordReset, {
			global: { plugins: [pinia] },
		});
		await wrapper.get('input[name="password"]').setValue("same");
		await wrapper.get('input[name="new-password"]').setValue("same");
		await wrapper.get("form").trigger("submit");
		await flushPromises();

		expect(wrapper.get('[role="alert"]').text()).toBe(
			"New password can not be the same as the old password",
		);
	});
});
