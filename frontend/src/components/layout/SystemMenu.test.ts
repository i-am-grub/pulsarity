import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia, type Pinia } from "pinia";
import { defineComponent } from "vue";
import { createMemoryHistory, createRouter, type Router } from "vue-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type * as HttpApi from "@/api/http";
import {
	authCheck,
	getServerData,
	loginUser,
	logoutUser,
	resetPassword,
	type UserInfo,
} from "@/api/http";
import { useAuthenticationStore } from "@/stores/auth";
import { useServerStore } from "@/stores/server_data";
import SystemMenu from "./SystemMenu.vue";

vi.mock("@/api/http", async (importOriginal) => {
	const actual = await importOriginal<typeof HttpApi>();
	return {
		...actual,
		authCheck: vi.fn(),
		getServerData: vi.fn(),
		loginUser: vi.fn(),
		logoutUser: vi.fn(),
		resetPassword: vi.fn(),
	};
});

vi.mock("@/api/ws/client", () => ({
	setWebsocketMode: vi.fn(),
}));

const mockedAuthCheck = vi.mocked(authCheck);
const mockedGetServerData = vi.mocked(getServerData);
const mockedLoginUser = vi.mocked(loginUser);
const mockedLogoutUser = vi.mocked(logoutUser);
const mockedResetPassword = vi.mocked(resetPassword);

const DummyView = defineComponent({ template: "<div />" });

function makeUser(overrides: Partial<UserInfo> = {}): UserInfo {
	return {
		authenticated: true,
		authId: "u-1",
		username: "pilot",
		displayName: "Ace Pilot",
		permissions: [],
		websocketAccess: "none",
		...overrides,
	};
}

function createTestRouter(): Router {
	return createRouter({
		history: createMemoryHistory(),
		routes: [
			{ path: "/", name: "home", component: DummyView },
			{ path: "/admin", name: "admin", component: DummyView },
		],
	});
}

describe("SystemMenu.vue", () => {
	let pinia: Pinia;
	let router: Router;
	let wrapper: VueWrapper | undefined;

	beforeEach(async () => {
		pinia = createPinia();
		setActivePinia(pinia);
		router = createTestRouter();
		await router.push("/");
		await router.isReady();
	});

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("renders server metadata, the /docs/ Documentation link, and login controls when unauthenticated", async () => {
		mockedGetServerData.mockResolvedValueOnce({
			version: "2.4.0",
			serverName: "Club Timer",
			languageVersion: "2026.1",
			languagePacks: ["en-us"],
		});
		const serverStore = useServerStore(pinia);
		await serverStore.fetchServerData();

		wrapper = mount(SystemMenu, {
			global: { plugins: [pinia, router] },
		});

		expect(wrapper.text()).toContain("Club Timer 2.4.0");
		const docsLink = wrapper
			.findAll("a")
			.find((link) => link.text() === "Documentation");
		expect(docsLink?.attributes("href")).toBe("/docs/");
		expect(wrapper.find('input[name="username"]').exists()).toBe(true);
		expect(wrapper.find('input[name="password"]').exists()).toBe(true);
		expect(wrapper.get('button[type="submit"]').text()).toBe("Log in");
	});

	it("renders display name, Admin console link, and wired Logout action when authenticated", async () => {
		let resolveLogout: (() => void) | undefined;
		mockedLoginUser.mockResolvedValueOnce({
			passwordResetRequired: false,
			user: makeUser({ displayName: "Race Director" }),
		});
		mockedLogoutUser.mockImplementationOnce(
			() =>
				new Promise<void>((resolve) => {
					resolveLogout = resolve;
				}),
		);
		mockedAuthCheck.mockResolvedValueOnce({ status: false, user: null });

		const authStore = useAuthenticationStore(pinia);
		await authStore.runLoginUser("director", "secret");

		wrapper = mount(SystemMenu, {
			global: { plugins: [pinia, router] },
		});

		expect(wrapper.text()).toContain("Logged in as Race Director");
		const adminLink = wrapper
			.findAll("a")
			.find((link) => link.text() === "Admin console");
		expect(adminLink?.attributes("href")).toBe("/admin");
		expect(wrapper.find('input[name="username"]').exists()).toBe(false);

		const logoutButton = wrapper
			.findAll("button")
			.find((button) => button.text() === "Logout");
		expect(logoutButton).toBeDefined();

		await logoutButton?.trigger("click");
		expect((logoutButton?.element as HTMLButtonElement).disabled).toBe(true);

		resolveLogout?.();
		await flushPromises();

		expect(mockedLogoutUser).toHaveBeenCalledTimes(1);
		expect(wrapper.find('input[name="username"]').exists()).toBe(true);
	});

	it("hands off the login password to PasswordReset when a password change is required", async () => {
		const user = makeUser({ displayName: "Temp Admin" });
		mockedLoginUser.mockResolvedValueOnce({
			passwordResetRequired: true,
			user,
		});
		mockedResetPassword.mockResolvedValueOnce(undefined);
		mockedAuthCheck.mockResolvedValueOnce({ status: true, user });

		wrapper = mount(SystemMenu, {
			global: { plugins: [pinia, router] },
		});

		await wrapper.get('input[name="username"]').setValue("admin");
		await wrapper.get('input[name="password"]').setValue("temp-pass");
		await wrapper.get("form").trigger("submit");
		await flushPromises();

		expect(wrapper.text()).toContain("Logged in as Temp Admin");
		expect(wrapper.text()).toContain("A password change is required.");
		const hiddenOldPassword = wrapper.get('input[name="password"]');
		expect(hiddenOldPassword.attributes("type")).toBe("hidden");
		expect((hiddenOldPassword.element as HTMLInputElement).value).toBe(
			"temp-pass",
		);
		expect(
			wrapper.findAll("a").find((link) => link.text() === "Admin console"),
		).toBeUndefined();

		await wrapper.get('input[name="new-password"]').setValue("brand-new-pass");
		await wrapper.get("form").trigger("submit");
		await flushPromises();

		expect(mockedResetPassword).toHaveBeenCalledWith(
			"temp-pass",
			"brand-new-pass",
			undefined,
		);
		const adminLink = wrapper
			.findAll("a")
			.find((link) => link.text() === "Admin console");
		expect(adminLink?.attributes("href")).toBe("/admin");
	});
});
