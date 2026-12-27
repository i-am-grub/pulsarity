import { create } from "@bufbuild/protobuf";
import { mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, describe, expect, it } from "vitest";
import { UIButtonFieldSchema } from "@/protobuf/ui_pb";
import ButtonField from "./ButtonField.vue";

describe("ButtonField.vue", () => {
	let wrapper: VueWrapper | undefined;

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("renders an enabled button with the configured label", () => {
		const field = create(UIButtonFieldSchema, {
			elementId: 1,
			visible: true,
			text: "Start Heat",
		});

		wrapper = mount(ButtonField, { props: { field } });

		const button = wrapper.get('button[type="button"]');
		expect(button.text()).toBe("Start Heat");
		expect((button.element as HTMLButtonElement).disabled).toBe(false);
	});

	it("disables the button when the disabled prop is true", () => {
		const field = create(UIButtonFieldSchema, {
			elementId: 2,
			visible: true,
			text: "Locked",
		});

		wrapper = mount(ButtonField, { props: { field, disabled: true } });

		const button = wrapper.get('button[type="button"]');
		expect((button.element as HTMLButtonElement).disabled).toBe(true);
	});
});
