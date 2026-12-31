import { create } from "@bufbuild/protobuf";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createI18n } from "vue-i18n";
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
					label: { value: { case: "literal", value: "Goal Laps" } },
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

function makeTestI18n() {
	return createI18n({
		legacy: false,
		locale: "en-us",
		fallbackLocale: "en-us",
		messages: {
			"en-us": {
				messages: {
					ruleset_first_to_lap_name: "First to Lap",
					ruleset_first_to_lap_description:
						"First to reach the target lap count wins.",
					ruleset_most_laps_name: "Most Laps",
					ruleset_most_laps_description: "Most completed laps wins.",
				},
			},
		},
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
				displayNameKey: "ruleset_first_to_lap_name",
				descriptionKey: "ruleset_first_to_lap_description",
			},
			{
				uid: "most_laps",
				displayNameKey: "ruleset_most_laps_name",
				descriptionKey: "ruleset_most_laps_description",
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

		wrapper = mount(RaceFormatEditor, {
			global: { plugins: [makeTestI18n()] },
		});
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
				displayNameKey: "ruleset_first_to_lap_name",
				descriptionKey: "ruleset_first_to_lap_description",
			},
		]);
		mockedGetRulesetForm.mockResolvedValueOnce(makeLapsSchema(3));
		mockedGetRaceFormatForm.mockResolvedValueOnce(makeLapsSchema(7));
		mockedUpdateRaceFormat.mockResolvedValueOnce({
			...existing,
			name: "Finals Updated",
		});

		wrapper = mount(RaceFormatEditor, {
			global: { plugins: [makeTestI18n()] },
		});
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
				displayNameKey: "ruleset_first_to_lap_name",
				descriptionKey: undefined,
			},
		]);
		mockedGetRulesetForm.mockResolvedValueOnce(makeLapsSchema(3));
		mockedCreateRaceFormat.mockRejectedValueOnce(
			new HttpApiError(HttpErrorCode.HTTP_ERROR, 422, "Goal Laps must be >= 1"),
		);

		wrapper = mount(RaceFormatEditor, {
			global: { plugins: [makeTestI18n()] },
		});
		await flushPromises();

		await wrapper.get('input[type="text"]').setValue("Bad Format");
		await wrapper.get("form").trigger("submit");
		await flushPromises();

		expect(wrapper.get('[role="alert"]').text()).toContain(
			"Goal Laps must be >= 1",
		);
	});

	it("updates the displayed ruleset description when changing ruleset and falls back to uid", async () => {
		mockedGetRaceFormats.mockResolvedValueOnce([]);
		mockedGetRegisteredRulesets.mockResolvedValueOnce([
			{
				uid: "first_to_lap",
				displayNameKey: "ruleset_first_to_lap_name",
				descriptionKey: "ruleset_first_to_lap_description",
			},
			{
				uid: "untranslated_ruleset",
				displayNameKey: "missing_plugin:ruleset_name",
				descriptionKey: "missing_plugin:ruleset_desc",
			},
		]);
		mockedGetRulesetForm
			.mockResolvedValueOnce(makeLapsSchema(3))
			.mockResolvedValueOnce(makeLapsSchema(0));

		wrapper = mount(RaceFormatEditor, {
			global: { plugins: [makeTestI18n()] },
		});
		await flushPromises();

		expect(wrapper.text()).toContain(
			"First to reach the target lap count wins.",
		);

		const options = wrapper.findAll("select option");
		expect(options[1]?.text()).toBe("untranslated_ruleset");

		await wrapper.get("select").setValue("untranslated_ruleset");
		await flushPromises();

		expect(wrapper.text()).not.toContain(
			"First to reach the target lap count wins.",
		);
		expect(wrapper.text()).not.toContain("missing_plugin:ruleset_desc");
	});
});
