import { create } from "@bufbuild/protobuf";
import { TimestampSchema } from "@bufbuild/protobuf/wkt";
import { mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, describe, expect, it } from "vitest";
import { FieldType, UIValueFieldSchema } from "@/protobuf/ui_pb";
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
		"dispatches fieldType %s to matching control (%s) with label association",
		(fieldType, selector) => {
			const field = create(UIValueFieldSchema, {
				elementId: 1,
				description: "Field Label",
				fieldType,
				visible: true,
			});

			wrapper = mount(ValueField, {
				props: { field },
			});

			const control = wrapper.get(selector);
			const label = wrapper.get("label");
			const controlId = control.attributes("id");
			expect(label.text()).toBe("Field Label");
			expect(controlId).toMatch(/.+/);
			expect(label.attributes("for")).toBe(controlId);
		},
	);

	it.each(FIELD_TYPE_CONTROLS)(
		"forwards disabled prop to fieldType %s control (%s)",
		(fieldType, selector) => {
			const field = create(UIValueFieldSchema, {
				elementId: 1,
				description: "Disabled Field",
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

	it.each([
		{
			label: "visible is false",
			field: create(UIValueFieldSchema, {
				elementId: 2,
				fieldType: FieldType.TEXT,
				visible: false,
			}),
		},
		{
			label: "FieldType.UNKNOWN",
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

	it("binds SelectField option IDs and selected value", () => {
		const field = create(UIValueFieldSchema, {
			elementId: 4,
			description: "Mode",
			fieldType: FieldType.SELECT,
			visible: true,
			value: {
				case: "select",
				value: {
					mapping: { 0: "Manual", 1: "Automatic" },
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

	it("omits unset numeric constraints on NumberField", () => {
		const numberField = create(UIValueFieldSchema, {
			elementId: 5,
			description: "Laps",
			fieldType: FieldType.NUMBER,
			visible: true,
			value: {
				case: "number",
				value: { value: 3 },
			},
		});

		wrapper = mount(ValueField, { props: { field: numberField } });

		const numInput = wrapper.get('input[type="number"]');
		expect((numInput.element as HTMLInputElement).value).toBe("3");
		expect(numInput.attributes("min")).toBeUndefined();
		expect(numInput.attributes("max")).toBeUndefined();
		expect(numInput.attributes("step")).toBeUndefined();
	});

	it("renders numeric constraints and associated output readout on RangeField", () => {
		const rangeField = create(UIValueFieldSchema, {
			elementId: 6,
			description: "Volume",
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

	it("binds CheckboxField checked state cleanly", () => {
		const field = create(UIValueFieldSchema, {
			elementId: 7,
			description: "Enabled",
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
			description: "Event Date",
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
			description: "Start Time",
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
			description: "Unset Time",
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
			description: "Race Start",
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
			description: "Unset Datetime",
			fieldType: FieldType.DATETIME,
			visible: true,
		});

		wrapper = mount(ValueField, { props: { field: unsetDatetimeField } });

		expect(
			(wrapper.get('input[type="datetime-local"]').element as HTMLInputElement)
				.value,
		).toBe("");
	});
});
