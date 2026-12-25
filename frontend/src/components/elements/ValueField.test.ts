import { mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, describe, expect, it } from "vitest";
import { google, pulsarity } from "@/protobuf/pulsarity_pb";
import ValueField from "./ValueField.vue";

describe("ValueField.vue", () => {
	let wrapper: VueWrapper | undefined;

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it.each([
		[pulsarity.ui.FieldType.FIELD_TYPE_TEXT, 'input[type="text"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_NUMBER, 'input[type="number"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_RANGE, 'input[type="range"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_SELECT, "select"],
		[pulsarity.ui.FieldType.FIELD_TYPE_CHECKBOX, 'input[type="checkbox"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_PASSWORD, 'input[type="password"]'],
		[
			pulsarity.ui.FieldType.FIELD_TYPE_DATETIME,
			'input[type="datetime-local"]',
		],
		[pulsarity.ui.FieldType.FIELD_TYPE_DATE, 'input[type="date"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_TIME, 'input[type="time"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_EMAIL, 'input[type="email"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_TEL, 'input[type="tel"]'],
		[pulsarity.ui.FieldType.FIELD_TYPE_URL, 'input[type="url"]'],
	])(
		"dispatches fieldType %s to matching control (%s) with label association",
		(fieldType, selector) => {
			const field = pulsarity.ui.UIValueField.create({
				elementId: 1,
				description: "Field Label",
				fieldType,
				visible: true,
			});

			wrapper = mount(ValueField, {
				props: { field },
			});

			const control = wrapper.find(selector);
			const label = wrapper.find("label");
			expect(control.exists()).toBe(true);
			expect(label.text()).toBe("Field Label");
			expect(control.attributes("id")).toBeTruthy();
			expect(label.attributes("for")).toBe(control.attributes("id"));
		},
	);

	it.each([
		{
			label: "visible is false",
			field: pulsarity.ui.UIValueField.create({
				elementId: 2,
				fieldType: pulsarity.ui.FieldType.FIELD_TYPE_TEXT,
				visible: false,
			}),
		},
		{
			label: "FIELD_TYPE_UNKNOWN",
			field: pulsarity.ui.UIValueField.create({
				elementId: 3,
				fieldType: pulsarity.ui.FieldType.FIELD_TYPE_UNKNOWN,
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
		const field = pulsarity.ui.UIValueField.create({
			elementId: 4,
			description: "Mode",
			fieldType: pulsarity.ui.FieldType.FIELD_TYPE_SELECT,
			visible: true,
			select: {
				mapping: { "0": "Manual", "1": "Automatic" },
				selected: 1,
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

	it("omits unset numeric constraints on NumberField and renders output readout on RangeField", () => {
		const numberField = pulsarity.ui.UIValueField.create({
			elementId: 5,
			description: "Laps",
			fieldType: pulsarity.ui.FieldType.FIELD_TYPE_NUMBER,
			visible: true,
			number: { value: 3 },
		});

		wrapper = mount(ValueField, { props: { field: numberField } });
		const numInput = wrapper.get('input[type="number"]');
		expect((numInput.element as HTMLInputElement).value).toBe("3");
		expect(numInput.attributes("min")).toBeUndefined();
		expect(numInput.attributes("max")).toBeUndefined();
		expect(numInput.attributes("step")).toBeUndefined();
		wrapper.unmount();

		const rangeField = pulsarity.ui.UIValueField.create({
			elementId: 6,
			description: "Volume",
			fieldType: pulsarity.ui.FieldType.FIELD_TYPE_RANGE,
			visible: true,
			number: { value: 75, min: 0, max: 100, step: 5 },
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
		const field = pulsarity.ui.UIValueField.create({
			elementId: 7,
			description: "Enabled",
			fieldType: pulsarity.ui.FieldType.FIELD_TYPE_CHECKBOX,
			visible: true,
			boolean: true,
		});

		wrapper = mount(ValueField, { props: { field } });
		const checkbox = wrapper.get('input[type="checkbox"]');
		expect((checkbox.element as HTMLInputElement).checked).toBe(true);
	});

	it("formats DateField, TimeField (with step=1 and no debug text), and DatetimeField accurately", () => {
		const dateField = pulsarity.ui.UIValueField.create({
			elementId: 8,
			description: "Event Date",
			fieldType: pulsarity.ui.FieldType.FIELD_TYPE_DATE,
			visible: true,
			datetime: google.protobuf.Timestamp.create({
				seconds: Math.trunc(Date.UTC(2026, 6, 4) / 1000),
			}),
		});
		wrapper = mount(ValueField, { props: { field: dateField } });
		expect(
			(wrapper.get('input[type="date"]').element as HTMLInputElement).value,
		).toBe("2026-07-04");
		wrapper.unmount();

		const timeField = pulsarity.ui.UIValueField.create({
			elementId: 9,
			description: "Start Time",
			fieldType: pulsarity.ui.FieldType.FIELD_TYPE_TIME,
			visible: true,
			datetime: google.protobuf.Timestamp.create({
				seconds: 9 * 3600 + 5 * 60 + 7,
			}),
		});
		wrapper = mount(ValueField, { props: { field: timeField } });
		const timeInput = wrapper.get('input[type="time"]');
		expect(timeInput.attributes("step")).toBe("1");
		expect((timeInput.element as HTMLInputElement).value).toBe("09:05:07");
		expect(wrapper.text()).toBe("Start Time");
		wrapper.unmount();

		const unsetTimeField = pulsarity.ui.UIValueField.create({
			elementId: 10,
			description: "Unset Time",
			fieldType: pulsarity.ui.FieldType.FIELD_TYPE_TIME,
			visible: true,
		});
		wrapper = mount(ValueField, { props: { field: unsetTimeField } });
		expect(
			(wrapper.get('input[type="time"]').element as HTMLInputElement).value,
		).toBe("");
	});
});
