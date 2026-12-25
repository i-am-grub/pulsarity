import { mount, type VueWrapper } from "@vue/test-utils";
import { createPinia } from "pinia";
import { afterEach, describe, expect, it } from "vitest";
import SystemMenu from "./SystemMenu.vue";

describe("SystemMenu.vue", () => {
	let wrapper: VueWrapper | undefined;

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("renders the Documentation link pointing to /docs/ alongside the login form", () => {
		wrapper = mount(SystemMenu, {
			global: {
				plugins: [createPinia()],
				stubs: { RouterLink: true },
			},
		});

		const docsLink = wrapper.findAll("a").find((link) => {
			return link.text() === "Documentation";
		});

		expect(docsLink).toBeDefined();
		expect(docsLink?.attributes("href")).toBe("/docs/");
		expect(wrapper.find("form#login").exists()).toBe(true);
	});
});
