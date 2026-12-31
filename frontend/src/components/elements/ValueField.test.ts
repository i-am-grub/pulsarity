import { create } from "@bufbuild/protobuf";
import { TimestampSchema } from "@bufbuild/protobuf/wkt";
import { mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, describe, expect, it } from "vitest";
import {
	FieldType,
	NumberFieldDataSchema,
	SelectFieldDataSchema,
	TextFieldDataSchema,
	UIValueFieldSchema,
} from "@/protobuf/ui_pb";
import ValueField from "./ValueField.vue";

const FIELD_TYPE_CONTROLS = [
	[FieldType.TEXT, 'input[type="text"]'],
	[FieldType.NUMBER, 'input[type="number"]'],
	[FieldType.RANGE, 'input[type="range"]'],
	[FieldType.SELECT, "select"],
	[FieldType.CHECKBOX, 'input[type="checkbox"]'],
	[FieldType.PASSWORD, 'input[type="password"]'],
	[FieldType.DATETIME, 'input[type="datetime-local"]'],
	[FieldType.DATE, 'input[type="date"]'],
	[FieldType.TIME, 'input[type="time"]'],
	[FieldType.EMAIL, 'input[type="email"]'],
	[FieldType.TEL, 'input[type="tel"]'],
	[FieldType.URL, 'input[type="url"]'],
] as const;

describe("ValueField.vue", () => {
	let wrapper: VueWrapper | undefined;

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it.each(FIELD_TYPE_CONTROLS)(
		"dispatches fieldType %s to matching control (%s) with label and description association",
		(fieldType, selector) => {
			const field = create(UIValueFieldSchema, {
				elementId: 1,
				label: { value: { case: "literal", value: "Field Label" } },
				description: { value: { case: "literal", value: "Helpful guidance" } },
				fieldType,
				visible: true,
			});

			wrapper = mount(ValueField, {
				props: { field },
			});

			const control = wrapper.get(selector);
			const label = wrapper.get("label");
			const controlId = control.attributes("id");
			const helpId = control.attributes("aria-describedby");

			expect(label.text()).toBe("Field Label");
			expect(controlId).toMatch(/.+/);
			expect(helpId).toMatch(/.+/);
			expect(label.attributes("for")).toBe(controlId);
			expect(wrapper.get(`#${String(helpId)}`).text()).toBe("Helpful guidance");
		},
	);

	it("omits description element and aria-describedby when description is unset", () => {
		const field = create(UIValueFieldSchema, {
			elementId: 1,
			label: { value: { case: "literal", value: "Plain Label" } },
			fieldType: FieldType.TEXT,
			visible: true,
		});

		wrapper = mount(ValueField, { props: { field } });

		expect(wrapper.find("p").exists()).toBe(false);
		expect(
			wrapper.get('input[type="text"]').attributes("aria-describedby"),
		).toBeUndefined();
	});

	it.each(FIELD_TYPE_CONTROLS)(
		"forwards disabled prop to fieldType %s control (%s)",
		(fieldType, selector) => {
			const field = create(UIValueFieldSchema, {
				elementId: 1,
				label: { value: { case: "literal", value: "Disabled Field" } },
				fieldType,
				visible: true,
			});

			wrapper = mount(ValueField, {
				props: { field, disabled: true },
			});

			const control = wrapper.get(selector).element as
				HTMLInputElement | HTMLSelectElement;
			expect(control.disabled).toBe(true);
		},
	);

	it.each(FIELD_TYPE_CONTROLS)(
		"honors server-provided field.disabled on fieldType %s control (%s)",
		(fieldType, selector) => {
			const field = create(UIValueFieldSchema, {
				elementId: 1,
				label: { value: { case: "literal", value: "Read-only Field" } },
				fieldType,
				visible: true,
				disabled: true,
			});

			wrapper = mount(ValueField, {
				props: { field },
			});

			const control = wrapper.get(selector).element as
				HTMLInputElement | HTMLSelectElement;
			expect(control.disabled).toBe(true);
		},
	);

	it.each([
		{
			label: { value: { case: "literal", value: "visible is false" } },
			field: create(UIValueFieldSchema, {
				elementId: 2,
				fieldType: FieldType.TEXT,
				visible: false,
			}),
		},
		{
			label: { value: { case: "literal", value: "FieldType.UNKNOWN" } },
			field: create(UIValueFieldSchema, {
				elementId: 3,
				fieldType: FieldType.UNKNOWN,
				visible: true,
			}),
		},
	])("renders nothing when $label", ({ field }) => {
		wrapper = mount(ValueField, {
			props: { field },
		});

		expect(wrapper.findAll("*")).toHaveLength(0);
	});

	it("binds TextInputField value and maxlength from TextFieldData", () => {
		const field = create(UIValueFieldSchema, {
			elementId: 40,
			label: { value: { case: "literal", value: "Callsign" } },
			fieldType: FieldType.TEXT,
			visible: true,
			value: {
				case: "text",
				value: { value: "Maverick", maxLength: 16 },
			},
		});

		wrapper = mount(ValueField, { props: { field } });

		const input = wrapper.get('input[type="text"]');
		expect((input.element as HTMLInputElement).value).toBe("Maverick");
		expect(input.attributes("maxlength")).toBe("16");
	});

	it("omits maxlength and renders empty value when TextFieldData fields are unset", () => {
		const field = create(UIValueFieldSchema, {
			elementId: 41,
			label: { value: { case: "literal", value: "Notes" } },
			fieldType: FieldType.TEXT,
			visible: true,
			value: {
				case: "text",
				value: {},
			},
		});

		wrapper = mount(ValueField, { props: { field } });

		const input = wrapper.get('input[type="text"]');
		expect((input.element as HTMLInputElement).value).toBe("");
		expect(input.attributes("maxlength")).toBeUndefined();
	});

	it("binds SelectField option IDs and selected value", () => {
		const field = create(UIValueFieldSchema, {
			elementId: 4,
			label: { value: { case: "literal", value: "Mode" } },
			fieldType: FieldType.SELECT,
			visible: true,
			value: {
				case: "select",
				value: {
					mapping: {
						0: { value: { case: "literal", value: "Manual" } },
						1: { value: { case: "literal", value: "Automatic" } },
					},
					selected: 1,
				},
			},
		});

		wrapper = mount(ValueField, { props: { field } });

		const select = wrapper.get("select");
		const options = wrapper.findAll("option");
		expect(options).toHaveLength(2);
		expect(options[0]?.attributes("value")).toBe("0");
		expect(options[0]?.text()).toBe("Manual");
		expect(options[1]?.attributes("value")).toBe("1");
		expect(options[1]?.text()).toBe("Automatic");
		expect((select.element as HTMLSelectElement).value).toBe("1");
	});

	it("does not accidentally select option 0 when SelectField.selected is unset", () => {
		const field = create(UIValueFieldSchema, {
			elementId: 42,
			label: { value: { case: "literal", value: "Mode" } },
			fieldType: FieldType.SELECT,
			visible: true,
			value: {
				case: "select",
				value: {
					mapping: {
						0: { value: { case: "literal", value: "Manual" } },
						1: { value: { case: "literal", value: "Automatic" } },
					},
				},
			},
		});

		wrapper = mount(ValueField, { props: { field } });

		const select = wrapper.get("select").element as HTMLSelectElement;
		expect(select.value).toBe("");
	});

	it("renders datalist combobox with option values and custom value when allowCustom is true", () => {
		const field = create(UIValueFieldSchema, {
			elementId: 43,
			label: { value: { case: "literal", value: "Serial Port" } },
			description: {
				value: {
					case: "literal",
					value: "Select a detected port or enter a custom path",
				},
			},
			fieldType: FieldType.SELECT,
			visible: true,
			value: {
				case: "select",
				value: {
					mapping: {
						0: { value: { case: "literal", value: "USB 0" } },
						1: { value: { case: "literal", value: "USB 1" } },
					},
					optionValues: { 0: "/dev/ttyUSB0", 1: "/dev/ttyUSB1" },
					allowCustom: true,
					customValue: "/dev/ttyACM9",
				},
			},
		});

		wrapper = mount(ValueField, { props: { field } });

		expect(wrapper.find("select").exists()).toBe(false);
		const input = wrapper.get('input[type="text"]');
		const datalist = wrapper.get("datalist");
		const options = datalist.findAll("option");

		expect(input.attributes("list")).toBe(datalist.attributes("id"));
		expect((input.element as HTMLInputElement).value).toBe("/dev/ttyACM9");
		expect(options).toHaveLength(2);
		expect(options[0]?.attributes("value")).toBe("/dev/ttyUSB0");
		expect(options[0]?.text()).toBe("USB 0");
		expect(options[1]?.attributes("value")).toBe("/dev/ttyUSB1");
		expect(options[1]?.text()).toBe("USB 1");
	});

	it("displays the selected option value in allowCustom mode when customValue is unset", () => {
		const field = create(UIValueFieldSchema, {
			elementId: 44,
			label: { value: { case: "literal", value: "Serial Port" } },
			fieldType: FieldType.SELECT,
			visible: true,
			value: {
				case: "select",
				value: {
					mapping: { 0: { value: { case: "literal", value: "USB 0" } } },
					optionValues: { 0: "/dev/ttyUSB0" },
					selected: 0,
					allowCustom: true,
				},
			},
		});

		wrapper = mount(ValueField, { props: { field } });

		expect(
			(wrapper.get('input[type="text"]').element as HTMLInputElement).value,
		).toBe("/dev/ttyUSB0");
	});

	it("renders float NumberField with step='any', inputmode='decimal', and omits unset bounds", () => {
		const numberField = create(UIValueFieldSchema, {
			elementId: 5,
			label: { value: { case: "literal", value: "Gain" } },
			fieldType: FieldType.NUMBER,
			visible: true,
			value: {
				case: "number",
				value: { value: 3.25, integerOnly: false },
			},
		});

		wrapper = mount(ValueField, { props: { field: numberField } });

		const numInput = wrapper.get('input[type="number"]');
		expect((numInput.element as HTMLInputElement).value).toBe("3.25");
		expect(numInput.attributes("min")).toBeUndefined();
		expect(numInput.attributes("max")).toBeUndefined();
		expect(numInput.attributes("step")).toBe("any");
		expect(numInput.attributes("inputmode")).toBe("decimal");
	});

	it("renders integer-only NumberField with step='1', inputmode='numeric', and preserves large integers", () => {
		const intField = create(UIValueFieldSchema, {
			elementId: 51,
			label: { value: { case: "literal", value: "Frequency" } },
			fieldType: FieldType.NUMBER,
			visible: true,
			value: {
				case: "number",
				value: {
					value: 9007199254740991,
					min: 0,
					integerOnly: true,
				},
			},
		});

		wrapper = mount(ValueField, { props: { field: intField } });

		const numInput = wrapper.get('input[type="number"]');
		expect((numInput.element as HTMLInputElement).value).toBe(
			"9007199254740991",
		);
		expect(numInput.attributes("min")).toBe("0");
		expect(numInput.attributes("step")).toBe("1");
		expect(numInput.attributes("inputmode")).toBe("numeric");
	});

	it("distinguishes unset NumberField value from explicit zero", () => {
		const unsetField = create(UIValueFieldSchema, {
			elementId: 52,
			label: { value: { case: "literal", value: "Threshold" } },
			fieldType: FieldType.NUMBER,
			visible: true,
			value: {
				case: "number",
				value: { min: 0, max: 100 },
			},
		});
		const zeroField = create(UIValueFieldSchema, {
			elementId: 53,
			label: { value: { case: "literal", value: "Threshold" } },
			fieldType: FieldType.NUMBER,
			visible: true,
			value: {
				case: "number",
				value: { value: 0, min: 0, max: 100 },
			},
		});

		wrapper = mount(ValueField, { props: { field: unsetField } });
		expect(
			(wrapper.get('input[type="number"]').element as HTMLInputElement).value,
		).toBe("");
		wrapper.unmount();

		wrapper = mount(ValueField, { props: { field: zeroField } });
		expect(
			(wrapper.get('input[type="number"]').element as HTMLInputElement).value,
		).toBe("0");
	});

	it("renders numeric constraints and associated output readout on RangeField", () => {
		const rangeField = create(UIValueFieldSchema, {
			elementId: 6,
			label: { value: { case: "literal", value: "Volume" } },
			fieldType: FieldType.RANGE,
			visible: true,
			value: {
				case: "number",
				value: { value: 75, min: 0, max: 100, step: 5 },
			},
		});

		wrapper = mount(ValueField, { props: { field: rangeField } });

		const rangeInput = wrapper.get('input[type="range"]');
		const output = wrapper.get("output");
		expect(rangeInput.attributes("min")).toBe("0");
		expect(rangeInput.attributes("max")).toBe("100");
		expect(rangeInput.attributes("step")).toBe("5");
		expect(output.text()).toBe("75");
		expect(output.attributes("for")).toBe(rangeInput.attributes("id"));
	});

	it("defaults integer-only RangeField step to 1 and float RangeField step to 'any' when step is omitted", () => {
		const intRangeField = create(UIValueFieldSchema, {
			elementId: 61,
			label: { value: { case: "literal", value: "Brightness" } },
			fieldType: FieldType.RANGE,
			visible: true,
			value: {
				case: "number",
				value: { value: 5, min: 0, max: 10, integerOnly: true },
			},
		});
		const floatRangeField = create(UIValueFieldSchema, {
			elementId: 62,
			label: { value: { case: "literal", value: "Sensitivity" } },
			fieldType: FieldType.RANGE,
			visible: true,
			value: {
				case: "number",
				value: { value: 0.5, min: 0, max: 1, integerOnly: false },
			},
		});

		wrapper = mount(ValueField, { props: { field: intRangeField } });
		expect(wrapper.get('input[type="range"]').attributes("step")).toBe("1");
		wrapper.unmount();

		wrapper = mount(ValueField, { props: { field: floatRangeField } });
		expect(wrapper.get('input[type="range"]').attributes("step")).toBe("any");
	});

	it("binds CheckboxField checked state cleanly", () => {
		const field = create(UIValueFieldSchema, {
			elementId: 7,
			label: { value: { case: "literal", value: "Enabled" } },
			fieldType: FieldType.CHECKBOX,
			visible: true,
			value: {
				case: "boolean",
				value: true,
			},
		});

		wrapper = mount(ValueField, { props: { field } });
		const checkbox = wrapper.get('input[type="checkbox"]');
		expect((checkbox.element as HTMLInputElement).checked).toBe(true);
	});

	it("formats DateField as YYYY-MM-DD in UTC", () => {
		const dateField = create(UIValueFieldSchema, {
			elementId: 8,
			label: { value: { case: "literal", value: "Event Date" } },
			fieldType: FieldType.DATE,
			visible: true,
			value: {
				case: "datetime",
				value: create(TimestampSchema, {
					seconds: BigInt(Math.trunc(Date.UTC(2026, 6, 4) / 1000)),
				}),
			},
		});

		wrapper = mount(ValueField, { props: { field: dateField } });

		expect(
			(wrapper.get('input[type="date"]').element as HTMLInputElement).value,
		).toBe("2026-07-04");
	});

	it("formats TimeField with step=1 and no stray text", () => {
		const timeField = create(UIValueFieldSchema, {
			elementId: 9,
			label: { value: { case: "literal", value: "Start Time" } },
			fieldType: FieldType.TIME,
			visible: true,
			value: {
				case: "datetime",
				value: create(TimestampSchema, {
					seconds: BigInt(9 * 3600 + 5 * 60 + 7),
				}),
			},
		});

		wrapper = mount(ValueField, { props: { field: timeField } });

		const timeInput = wrapper.get('input[type="time"]');
		expect(timeInput.attributes("step")).toBe("1");
		expect((timeInput.element as HTMLInputElement).value).toBe("09:05:07");
		expect(wrapper.text()).toBe("Start Time");
	});

	it("renders empty value for TimeField when timestamp is omitted", () => {
		const unsetTimeField = create(UIValueFieldSchema, {
			elementId: 10,
			label: { value: { case: "literal", value: "Unset Time" } },
			fieldType: FieldType.TIME,
			visible: true,
		});

		wrapper = mount(ValueField, { props: { field: unsetTimeField } });

		expect(
			(wrapper.get('input[type="time"]').element as HTMLInputElement).value,
		).toBe("");
	});

	it("formats DatetimeField as local YYYY-MM-DDTHH:MM and renders empty when unset", () => {
		const localDate = new Date(2026, 2, 9, 8, 5, 0);
		const datetimeField = create(UIValueFieldSchema, {
			elementId: 11,
			label: { value: { case: "literal", value: "Race Start" } },
			fieldType: FieldType.DATETIME,
			visible: true,
			value: {
				case: "datetime",
				value: create(TimestampSchema, {
					seconds: BigInt(Math.trunc(localDate.getTime() / 1000)),
				}),
			},
		});

		wrapper = mount(ValueField, { props: { field: datetimeField } });

		expect(
			(wrapper.get('input[type="datetime-local"]').element as HTMLInputElement)
				.value,
		).toBe("2026-03-09T08:05");
	});

	it("renders empty value for DatetimeField when timestamp is omitted", () => {
		const unsetDatetimeField = create(UIValueFieldSchema, {
			elementId: 12,
			label: { value: { case: "literal", value: "Unset Datetime" } },
			fieldType: FieldType.DATETIME,
			visible: true,
		});

		wrapper = mount(ValueField, { props: { field: unsetDatetimeField } });

		expect(
			(wrapper.get('input[type="datetime-local"]').element as HTMLInputElement)
				.value,
		).toBe("");
	});

	it("emits typed update payloads on change across control variants", async () => {
		const textField = create(UIValueFieldSchema, {
			elementId: 20,
			label: { value: { case: "literal", value: "Name" } },
			fieldType: FieldType.TEXT,
			visible: true,
			value: { case: "text", value: { value: "a" } },
		});
		wrapper = mount(ValueField, { props: { field: textField } });
		const textInput = wrapper.get('input[type="text"]');
		(textInput.element as HTMLInputElement).value = "bravo";
		await textInput.trigger("change");
		expect(wrapper.emitted("update")?.[0]).toStrictEqual([
			{ kind: "text", value: "bravo" },
		]);
		wrapper.unmount();

		const rangeField = create(UIValueFieldSchema, {
			elementId: 21,
			label: { value: { case: "literal", value: "Power" } },
			fieldType: FieldType.RANGE,
			visible: true,
			value: { case: "number", value: { value: 10, min: 0, max: 100 } },
		});
		wrapper = mount(ValueField, { props: { field: rangeField } });
		const rangeInput = wrapper.get('input[type="range"]');
		(rangeInput.element as HTMLInputElement).value = "40";
		await rangeInput.trigger("input");
		expect(wrapper.get("output").text()).toBe("40");
		expect(wrapper.emitted("update")).toBeUndefined();
		await rangeInput.trigger("change");
		expect(wrapper.emitted("update")?.[0]).toStrictEqual([
			{ kind: "number", value: 40 },
		]);
		wrapper.unmount();

		const checkField = create(UIValueFieldSchema, {
			elementId: 22,
			label: { value: { case: "literal", value: "Enabled" } },
			fieldType: FieldType.CHECKBOX,
			visible: true,
			value: { case: "boolean", value: false },
		});
		wrapper = mount(ValueField, { props: { field: checkField } });
		const checkInput = wrapper.get('input[type="checkbox"]');
		(checkInput.element as HTMLInputElement).checked = true;
		await checkInput.trigger("change");
		expect(wrapper.emitted("update")?.[0]).toStrictEqual([
			{ kind: "boolean", value: true },
		]);
		wrapper.unmount();

		const selectField = create(UIValueFieldSchema, {
			elementId: 23,
			label: { value: { case: "literal", value: "Band" } },
			fieldType: FieldType.SELECT,
			visible: true,
			value: {
				case: "select",
				value: {
					mapping: {
						0: { value: { case: "literal", value: "R" } },
						1: { value: { case: "literal", value: "F" } },
					},
					selected: 0,
				},
			},
		});
		wrapper = mount(ValueField, { props: { field: selectField } });
		const selectEl = wrapper.get("select");
		(selectEl.element as HTMLSelectElement).value = "1";
		await selectEl.trigger("change");
		expect(wrapper.emitted("update")?.[0]).toStrictEqual([
			{ kind: "optionId", value: 1 },
		]);
		wrapper.unmount();

		const customSelect = create(UIValueFieldSchema, {
			elementId: 24,
			label: { value: { case: "literal", value: "Port" } },
			fieldType: FieldType.SELECT,
			visible: true,
			value: {
				case: "select",
				value: {
					mapping: { 0: { value: { case: "literal", value: "USB0" } } },
					allowCustom: true,
				},
			},
		});
		wrapper = mount(ValueField, { props: { field: customSelect } });
		const customInput = wrapper.get('input[type="text"]');
		(customInput.element as HTMLInputElement).value = "/dev/ttyACM0";
		await customInput.trigger("change");
		expect(wrapper.emitted("update")?.[0]).toStrictEqual([
			{ kind: "customValue", value: "/dev/ttyACM0" },
		]);
	});

	it("renders inline error message with role=alert and aria-invalid", () => {
		const field = create(UIValueFieldSchema, {
			elementId: 25,
			label: { value: { case: "literal", value: "Gain" } },
			description: { value: { case: "literal", value: "0 to 100" } },
			fieldType: FieldType.NUMBER,
			visible: true,
		});

		wrapper = mount(ValueField, {
			props: { field, error: "Gain must be <= 100" },
		});

		const input = wrapper.get('input[type="number"]');
		const alert = wrapper.get('[role="alert"]');
		expect(alert.text()).toBe("Gain must be <= 100");
		expect(input.attributes("aria-invalid")).toBe("true");
		expect(input.attributes("aria-describedby")).toContain(
			alert.attributes("id"),
		);
	});

	it("emits clear updates for nullable controls across field types", async () => {
		const numField = create(UIValueFieldSchema, {
			elementId: 1,
			visible: true,
			fieldType: FieldType.NUMBER,
			label: { value: { case: "literal", value: "Limit" } },
			nullable: true,
			value: {
				case: "number",
				value: create(NumberFieldDataSchema, { value: 5, integerOnly: true }),
			},
		});
		const numWrapper = mount(ValueField, { props: { field: numField } });
		await numWrapper.get("input").setValue("");
		expect(numWrapper.emitted("update")?.[0]).toEqual([{ kind: "clear" }]);

		const dateField = create(UIValueFieldSchema, {
			elementId: 2,
			visible: true,
			fieldType: FieldType.DATE,
			label: { value: { case: "literal", value: "Joined" } },
			nullable: true,
			value: { case: undefined, value: undefined },
		});
		const dateWrapper = mount(ValueField, { props: { field: dateField } });
		await dateWrapper.get("input").setValue("");
		expect(dateWrapper.emitted("update")?.[0]).toEqual([{ kind: "clear" }]);

		const selectField = create(UIValueFieldSchema, {
			elementId: 3,
			visible: true,
			fieldType: FieldType.SELECT,
			label: { value: { case: "literal", value: "Tier" } },
			nullable: true,
			value: {
				case: "select",
				value: create(SelectFieldDataSchema, {
					mapping: { 0: { value: { case: "literal", value: "Pro" } } },
					selected: 0,
				}),
			},
		});
		const selectWrapper = mount(ValueField, { props: { field: selectField } });
		await selectWrapper.get("select").setValue("");
		expect(selectWrapper.emitted("update")?.[0]).toEqual([{ kind: "clear" }]);

		const boolField = create(UIValueFieldSchema, {
			elementId: 4,
			visible: true,
			fieldType: FieldType.CHECKBOX,
			label: { value: { case: "literal", value: "Opt-in" } },
			nullable: true,
			value: { case: "boolean", value: true },
		});
		const boolWrapper = mount(ValueField, { props: { field: boolField } });
		const boolSelect = boolWrapper.get("select");
		await boolSelect.setValue("false");
		await boolSelect.setValue("");
		expect(boolWrapper.emitted("update")).toEqual([
			[{ kind: "boolean", value: false }],
			[{ kind: "clear" }],
		]);

		const textField = create(UIValueFieldSchema, {
			elementId: 5,
			visible: true,
			fieldType: FieldType.TEXT,
			label: { value: { case: "literal", value: "Nickname" } },
			nullable: true,
			value: {
				case: "text",
				value: create(TextFieldDataSchema, { value: "Ace" }),
			},
		});
		const textWrapper = mount(ValueField, { props: { field: textField } });
		await textWrapper.get('button[type="button"]').trigger("click");
		expect(textWrapper.emitted("update")?.[0]).toEqual([{ kind: "clear" }]);

		const rangeField = create(UIValueFieldSchema, {
			elementId: 6,
			visible: true,
			fieldType: FieldType.RANGE,
			label: { value: { case: "literal", value: "Power" } },
			nullable: true,
			value: {
				case: "number",
				value: create(NumberFieldDataSchema, {
					value: 50,
					min: 0,
					max: 100,
					integerOnly: true,
				}),
			},
		});
		const rangeWrapper = mount(ValueField, { props: { field: rangeField } });
		await rangeWrapper.get('button[type="button"]').trigger("click");
		expect(rangeWrapper.emitted("update")?.[0]).toEqual([{ kind: "clear" }]);
	});
});
