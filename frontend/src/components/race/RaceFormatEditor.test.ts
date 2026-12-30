import { create } from "@bufbuild/protobuf";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import type * as httpModule from "@/api/http";
import {
	createRaceFormat,
	getRaceFormatForm,
	getRaceFormats,
	getRegisteredRulesets,
	getRulesetForm,
	HttpApiError,
	HttpErrorCode,
	updateRaceFormat,
} from "@/api/http";
import {
	FieldType,
	NumberFieldDataSchema,
	UIFormFieldSchema,
	UIFormSchemaSchema,
	UIValueFieldSchema,
} from "@/protobuf/ui_pb";
import RaceFormatEditor from "./RaceFormatEditor.vue";

vi.mock("@/api/http", async (importOriginal) => {
	const actual = await importOriginal<typeof httpModule>();
	return {
		...actual,
		getRaceFormats: vi.fn(),
		getRegisteredRulesets: vi.fn(),
		getRulesetForm: vi.fn(),
		getRaceFormatForm: vi.fn(),
		createRaceFormat: vi.fn(),
		updateRaceFormat: vi.fn(),
	};
});

const mockedGetRaceFormats = vi.mocked(getRaceFormats);
const mockedGetRegisteredRulesets = vi.mocked(getRegisteredRulesets);
const mockedGetRulesetForm = vi.mocked(getRulesetForm);
const mockedGetRaceFormatForm = vi.mocked(getRaceFormatForm);
const mockedCreateRaceFormat = vi.mocked(createRaceFormat);
const mockedUpdateRaceFormat = vi.mocked(updateRaceFormat);

function makeLapsSchema(initialValue: number) {
	return create(UIFormSchemaSchema, {
		fields: [
			create(UIFormFieldSchema, {
				name: "goal_lap_count",
				field: create(UIValueFieldSchema, {
					elementId: 0,
					visible: true,
					fieldType: FieldType.NUMBER,
					label: "Goal Laps",
					value: {
						case: "number",
						value: create(NumberFieldDataSchema, {
							value: initialValue,
							min: 1,
							integerOnly: true,
						}),
					},
				}),
			}),
		],
	});
}

describe("RaceFormatEditor.vue", () => {
	let wrapper: VueWrapper | undefined;

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
	});

	it("creates a new race format with ruleset SchemaForm fields", async () => {
		mockedGetRaceFormats.mockResolvedValue([]);
		mockedGetRegisteredRulesets.mockResolvedValueOnce([
			{
				uid: "first_to_lap",
				displayName: "First to Lap",
				description: "First to reach the target lap count wins.",
			},
			{
				uid: "most_laps",
				displayName: "Most Laps",
				description: "Most completed laps wins.",
			},
		]);
		mockedGetRulesetForm.mockResolvedValueOnce(makeLapsSchema(3));
		mockedCreateRaceFormat.mockResolvedValueOnce({
			id: 1,
			name: "3-Lap Heat",
			stageTimeSec: 3,
			randomStageDelay: 2,
			unlimitedTime: false,
			raceTimeSec: 60,
			overtimeSec: 0,
			rulesetId: "first_to_lap",
		});

		wrapper = mount(RaceFormatEditor);
		await flushPromises();

		const options = wrapper.findAll("select option");
		expect(
			options.map((opt) => [opt.attributes("value"), opt.text()]),
		).toStrictEqual([
			["first_to_lap", "First to Lap"],
			["most_laps", "Most Laps"],
		]);
		expect(wrapper.text()).toContain(
			"First to reach the target lap count wins.",
		);

		await wrapper.get('input[type="text"]').setValue("3-Lap Heat");
		const numberInputs = wrapper.findAll('input[type="number"]');
		await numberInputs[numberInputs.length - 1]?.setValue("5");

		await wrapper.get("form").trigger("submit");
		await flushPromises();

		expect(mockedCreateRaceFormat).toHaveBeenCalledTimes(1);
		const payload = mockedCreateRaceFormat.mock.calls[0]?.[0];
		expect(payload?.name).toBe("3-Lap Heat");
		expect(payload?.rulesetId).toBe("first_to_lap");
		expect(payload?.customFields.entries[0]?.name).toBe("goal_lap_count");
		expect(payload?.customFields.entries[0]?.value?.value).toStrictEqual({
			case: "number",
			value: 5,
		});
	});

	it("loads saved custom fields when editing an existing race format and updates it", async () => {
		const existing = {
			id: 4,
			name: "Finals",
			stageTimeSec: 5,
			randomStageDelay: 1000,
			unlimitedTime: false,
			raceTimeSec: 120,
			overtimeSec: 10,
			rulesetId: "first_to_lap",
		};
		mockedGetRaceFormats.mockResolvedValue([existing]);
		mockedGetRegisteredRulesets.mockResolvedValueOnce([
			{
				uid: "first_to_lap",
				displayName: "First to Lap",
				description: "First to reach the target lap count wins.",
			},
		]);
		mockedGetRulesetForm.mockResolvedValueOnce(makeLapsSchema(3));
		mockedGetRaceFormatForm.mockResolvedValueOnce(makeLapsSchema(7));
		mockedUpdateRaceFormat.mockResolvedValueOnce({
			...existing,
			name: "Finals Updated",
		});

		wrapper = mount(RaceFormatEditor);
		await flushPromises();

		expect(wrapper.get("ul li span").text()).toBe("Finals (First to Lap)");

		await wrapper.get("ul li button").trigger("click");
		await flushPromises();

		expect(mockedGetRaceFormatForm).toHaveBeenCalledWith(4, {
			signal: expect.any(AbortSignal),
		});

		await wrapper.get('input[type="text"]').setValue("Finals Updated");
		await wrapper.get("form").trigger("submit");
		await flushPromises();

		expect(mockedUpdateRaceFormat).toHaveBeenCalledTimes(1);
		const [id, payload] = mockedUpdateRaceFormat.mock.calls[0] ?? [];
		expect(id).toBe(4);
		expect(payload?.name).toBe("Finals Updated");
		expect(payload?.customFields.entries[0]?.value?.value).toStrictEqual({
			case: "number",
			value: 7,
		});
	});

	it("displays 422 validation errors in role=alert", async () => {
		mockedGetRaceFormats.mockResolvedValueOnce([]);
		mockedGetRegisteredRulesets.mockResolvedValueOnce([
			{
				uid: "first_to_lap",
				displayName: "First to Lap",
				description: undefined,
			},
		]);
		mockedGetRulesetForm.mockResolvedValueOnce(makeLapsSchema(3));
		mockedCreateRaceFormat.mockRejectedValueOnce(
			new HttpApiError(HttpErrorCode.HTTP_ERROR, 422, "Goal Laps must be >= 1"),
		);

		wrapper = mount(RaceFormatEditor);
		await flushPromises();

		await wrapper.get('input[type="text"]').setValue("Bad Format");
		await wrapper.get("form").trigger("submit");
		await flushPromises();

		expect(wrapper.get('[role="alert"]').text()).toContain(
			"Goal Laps must be >= 1",
		);
	});

	it("updates the displayed ruleset description when changing ruleset", async () => {
		mockedGetRaceFormats.mockResolvedValueOnce([]);
		mockedGetRegisteredRulesets.mockResolvedValueOnce([
			{
				uid: "first_to_lap",
				displayName: "First to Lap",
				description: "Target lap description.",
			},
			{
				uid: "most_laps",
				displayName: "Most Laps",
				description: undefined,
			},
		]);
		mockedGetRulesetForm
			.mockResolvedValueOnce(makeLapsSchema(3))
			.mockResolvedValueOnce(makeLapsSchema(0));

		wrapper = mount(RaceFormatEditor);
		await flushPromises();

		expect(wrapper.text()).toContain("Target lap description.");

		await wrapper.get("select").setValue("most_laps");
		await flushPromises();

		expect(wrapper.text()).not.toContain("Target lap description.");
	});
});
