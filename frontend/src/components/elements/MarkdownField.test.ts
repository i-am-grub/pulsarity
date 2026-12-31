import { create } from "@bufbuild/protobuf";
import { mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, describe, expect, it } from "vitest";
import { UIMarkdownFieldSchema } from "@/protobuf/ui_pb";
import MarkdownField from "./MarkdownField.vue";

describe("MarkdownField.vue", () => {
	let wrapper: VueWrapper | undefined;

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("renders formatted markdown content", () => {
		const field = create(UIMarkdownFieldSchema, {
			elementId: 1,
			visible: true,
			text: {
				value: { case: "literal", value: "# Race Brief\n\nStay **safe**." },
			},
		});

		wrapper = mount(MarkdownField, { props: { field } });

		expect(wrapper.get("h1").text()).toBe("Race Brief");
		expect(wrapper.get("strong").text()).toBe("safe");
	});

	it("sanitizes unsafe HTML and script tags from markdown input", () => {
		const field = create(UIMarkdownFieldSchema, {
			elementId: 2,
			visible: true,
			text: {
				value: {
					case: "literal",
					value:
						'<script>window.__xss = true;</script>\n\n<img src="x" onerror="alert(1)" />\n\nSafe **text**',
				},
			},
		});

		wrapper = mount(MarkdownField, { props: { field } });

		expect(wrapper.find("script").exists()).toBe(false);
		expect(wrapper.find("img[onerror]").exists()).toBe(false);
		expect(wrapper.get("strong").text()).toBe("text");
	});
});
