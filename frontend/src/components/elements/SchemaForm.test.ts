import { create } from "@bufbuild/protobuf";
import { timestampFromDate } from "@bufbuild/protobuf/wkt";
import { mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { afterEach, describe, expect, it } from "vitest";
import {
	FieldType,
	NumberFieldDataSchema,
	SelectFieldDataSchema,
	TextFieldDataSchema,
	UIFormFieldSchema,
	UIFormSchemaSchema,
	type UIFormSubmission,
	UIValueFieldSchema,
} from "@/protobuf/ui_pb";
import { useUIElementStore } from "@/stores/ui_elements";
import SchemaForm from "./SchemaForm.vue";

function makeFormSchema() {
	return create(UIFormSchemaSchema, {
		fields: [
			create(UIFormFieldSchema, {
				name: "label",
				field: create(UIValueFieldSchema, {
					elementId: 0,
					visible: true,
					fieldType: FieldType.TEXT,
					label: { value: { case: "literal", value: "Label" } },
					value: {
						case: "text",
						value: create(TextFieldDataSchema, {
							value: "Default",
							maxLength: 32,
						}),
					},
				}),
			}),
			create(UIFormFieldSchema, {
				name: "enabled",
				field: create(UIValueFieldSchema, {
					elementId: 1,
					visible: true,
					fieldType: FieldType.CHECKBOX,
					label: { value: { case: "literal", value: "Enabled" } },
					value: { case: "boolean", value: true },
				}),
			}),
			create(UIFormFieldSchema, {
				name: "channel",
				field: create(UIValueFieldSchema, {
					elementId: 2,
					visible: true,
					fieldType: FieldType.NUMBER,
					label: { value: { case: "literal", value: "Channel" } },
					value: {
						case: "number",
						value: create(NumberFieldDataSchema, {
							value: 3,
							min: 1,
							max: 8,
							integerOnly: true,
						}),
					},
				}),
			}),
			create(UIFormFieldSchema, {
				name: "port",
				field: create(UIValueFieldSchema, {
					elementId: 3,
					visible: true,
					fieldType: FieldType.SELECT,
					label: { value: { case: "literal", value: "Port" } },
					value: {
						case: "select",
						value: create(SelectFieldDataSchema, {
							mapping: {
								0: { value: { case: "literal", value: "USB 0" } },
								1: { value: { case: "literal", value: "USB 1" } },
							},
							selected: 0,
							allowCustom: false,
						}),
					},
				}),
			}),
			create(UIFormFieldSchema, {
				name: "custom_port",
				field: create(UIValueFieldSchema, {
					elementId: 4,
					visible: true,
					fieldType: FieldType.SELECT,
					label: { value: { case: "literal", value: "Custom Port" } },
					value: {
						case: "select",
						value: create(SelectFieldDataSchema, {
							mapping: { 0: { value: { case: "literal", value: "USB 0" } } },
							optionValues: { 0: "/dev/ttyUSB0" },
							allowCustom: true,
							customValue: "/dev/ttyACM0",
						}),
					},
				}),
			}),
			create(UIFormFieldSchema, {
				name: "race_day",
				field: create(UIValueFieldSchema, {
					elementId: 5,
					visible: true,
					fieldType: FieldType.DATE,
					label: { value: { case: "literal", value: "Race Day" } },
					value: {
						case: "datetime",
						value: timestampFromDate(new Date("2026-07-04T00:00:00.000Z")),
					},
				}),
			}),
			create(UIFormFieldSchema, {
				name: "hidden_field",
				field: create(UIValueFieldSchema, {
					elementId: 6,
					visible: false,
					fieldType: FieldType.TEXT,
					label: { value: { case: "literal", value: "Hidden" } },
					value: {
						case: "text",
						value: create(TextFieldDataSchema, { value: "secret" }),
					},
				}),
			}),
		],
	});
}

describe("SchemaForm.vue", () => {
	let wrapper: VueWrapper | undefined;

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("renders visible fields, tracks local drafts without touching UI store, and emits UIFormSubmission", async () => {
		const pinia = createPinia();
		setActivePinia(pinia);
		const uiStore = useUIElementStore();

		wrapper = mount(SchemaForm, {
			props: {
				schema: makeFormSchema(),
				submitLabel: "Create",
			},
			global: { plugins: [pinia] },
		});

		expect(wrapper.findAll("label").map((node) => node.text())).toStrictEqual([
			"Label",
			"Enabled",
			"Channel",
			"Port",
			"Custom Port",
			"Race Day",
		]);

		await wrapper.get('input[type="text"]:not([list])').setValue("Updated");
		await wrapper.get('input[type="checkbox"]').setValue(false);
		await wrapper.get('input[type="number"]').setValue("6");
		await wrapper.get("select").setValue("1");
		await wrapper.get("input[list]").setValue("/dev/ttyUSB9");

		await wrapper.get("form").trigger("submit");

		const emitted = wrapper.emitted("submit");
		expect(emitted).toHaveLength(1);
		const submission = emitted?.[0]?.[0] as UIFormSubmission;
		const byName = new Map(
			submission.entries.map((entry) => [entry.name, entry.value?.value]),
		);

		expect(byName.get("label")).toStrictEqual({
			case: "text",
			value: "Updated",
		});
		expect(byName.get("enabled")).toStrictEqual({
			case: "boolean",
			value: false,
		});
		expect(byName.get("channel")).toStrictEqual({
			case: "number",
			value: 6,
		});
		expect(byName.get("port")).toStrictEqual({
			case: "optionId",
			value: 1,
		});
		expect(byName.get("custom_port")).toStrictEqual({
			case: "customValue",
			value: "/dev/ttyUSB9",
		});
		expect(byName.get("race_day")?.case).toBe("datetime");

		// Never reads or mutates useUIElementStore
		expect(uiStore.valueFields.size).toBe(0);
		expect(uiStore.elementTreeValues.size).toBe(0);
	});

	it("renders per-field and form-level role=alert errors and blocks submission when disabled", async () => {
		wrapper = mount(SchemaForm, {
			props: {
				schema: makeFormSchema(),
				disabled: true,
				errors: { channel: "Channel must be <= 8" },
				formError: "Validation failed",
			},
		});

		const alerts = wrapper.findAll('[role="alert"]').map((el) => el.text());
		expect(alerts).toStrictEqual(["Channel must be <= 8", "Validation failed"]);
		expect(
			wrapper.get('button[type="submit"]').attributes("disabled"),
		).toBeDefined();

		await wrapper.get("form").trigger("submit");
		expect(wrapper.emitted("submit")).toBeUndefined();
	});

	it("resets draft state when the schema prop is replaced", async () => {
		wrapper = mount(SchemaForm, {
			props: { schema: makeFormSchema() },
		});

		await wrapper.get('input[type="text"]:not([list])').setValue("Edited");

		const replacement = create(UIFormSchemaSchema, {
			fields: [
				create(UIFormFieldSchema, {
					name: "title",
					field: create(UIValueFieldSchema, {
						elementId: 0,
						visible: true,
						fieldType: FieldType.TEXT,
						label: { value: { case: "literal", value: "Title" } },
						value: {
							case: "text",
							value: create(TextFieldDataSchema, { value: "Fresh" }),
						},
					}),
				}),
			],
		});

		await wrapper.setProps({ schema: replacement });
		await wrapper.get("form").trigger("submit");

		const submission = wrapper.emitted("submit")?.[0]?.[0] as UIFormSubmission;
		expect(submission.entries).toHaveLength(1);
		expect(submission.entries[0]?.name).toBe("title");
		expect(submission.entries[0]?.value?.value).toStrictEqual({
			case: "text",
			value: "Fresh",
		});
	});

	it("submits clear=true for nullable fields cleared or initially unset", async () => {
		const schema = create(UIFormSchemaSchema, {
			fields: [
				create(UIFormFieldSchema, {
					name: "mgp_id",
					field: create(UIValueFieldSchema, {
						elementId: 1,
						visible: true,
						label: { value: { case: "literal", value: "MultiGP ID" } },
						fieldType: FieldType.NUMBER,
						nullable: true,
						value: {
							case: "number",
							value: create(NumberFieldDataSchema, {
								value: 42,
								integerOnly: true,
							}),
						},
					}),
				}),
				create(UIFormFieldSchema, {
					name: "opt_in",
					field: create(UIValueFieldSchema, {
						elementId: 2,
						visible: true,
						label: { value: { case: "literal", value: "Opt-in" } },
						fieldType: FieldType.CHECKBOX,
						nullable: true,
						value: { case: undefined, value: undefined },
					}),
				}),
			],
		});

		wrapper = mount(SchemaForm, { props: { schema } });
		await wrapper.get('input[type="number"]').setValue("");
		await wrapper.get("form").trigger("submit");

		const submitted = wrapper.emitted("submit")?.[0]?.[0] as UIFormSubmission;
		expect(submitted.entries).toHaveLength(2);
		expect(submitted.entries[0]?.value?.value).toEqual({
			case: "clear",
			value: true,
		});
		expect(submitted.entries[1]?.value?.value).toEqual({
			case: "clear",
			value: true,
		});
	});
});
