import { create, fromBinary, toBinary } from "@bufbuild/protobuf";
import { describe, expect, it, vi } from "vitest";
import {
	RaceFormatDataSchema,
	RaceFormatRequestSchema,
	RaceFormatsSchema,
	RegisteredRulesetSchema,
	RegisteredRulesetsSchema,
} from "@/protobuf/http_pb";
import {
	FieldType,
	NumberFieldDataSchema,
	UIFormEntrySchema,
	UIFormFieldSchema,
	UIFormSchemaSchema,
	UIFormSubmissionSchema,
	UIFormValueSchema,
	UIValueFieldSchema,
} from "@/protobuf/ui_pb";
import {
	createRaceFormat,
	getRaceFormatForm,
	getRaceFormats,
	getRegisteredRulesets,
	getRulesetForm,
	updateRaceFormat,
} from "./raceformats";

function protobufResponse(bytes: Uint8Array, status = 200): Response {
	return new Response(new Uint8Array(bytes), {
		status,
		headers: { "Content-Type": "application/x-protobuf" },
	});
}

describe("api/http/raceformats", () => {
	it("fetches registered rulesets and ruleset form schemas", async () => {
		const rulesetsWire = create(RegisteredRulesetsSchema, {
			rulesets: [
				create(RegisteredRulesetSchema, {
					uid: "first_to_lap",
					displayNameKey: "ruleset_first_to_lap_name",
					descriptionKey: "ruleset_first_to_lap_description",
				}),
				create(RegisteredRulesetSchema, {
					uid: "most_laps",
					displayNameKey: "ruleset_most_laps_name",
				}),
			],
		});
		const formWire = create(UIFormSchemaSchema, {
			fields: [
				create(UIFormFieldSchema, {
					name: "goal_lap_count",
					field: create(UIValueFieldSchema, {
						elementId: 0,
						visible: true,
						fieldType: FieldType.NUMBER,
						label: { value: { case: "literal", value: "Lap Number" } },
						value: {
							case: "number",
							value: create(NumberFieldDataSchema, {
								value: 3,
								min: 1,
								integerOnly: true,
							}),
						},
					}),
				}),
			],
		});
		const fetchMock = vi
			.fn<typeof fetch>()
			.mockResolvedValueOnce(
				protobufResponse(toBinary(RegisteredRulesetsSchema, rulesetsWire)),
			)
			.mockResolvedValueOnce(
				protobufResponse(toBinary(UIFormSchemaSchema, formWire)),
			);
		vi.stubGlobal("fetch", fetchMock);

		const rulesets = await getRegisteredRulesets();
		expect(rulesets).toStrictEqual([
			{
				uid: "first_to_lap",
				displayNameKey: "ruleset_first_to_lap_name",
				descriptionKey: "ruleset_first_to_lap_description",
			},
			{
				uid: "most_laps",
				displayNameKey: "ruleset_most_laps_name",
				descriptionKey: undefined,
			},
		]);

		const form = await getRulesetForm("first_to_lap");
		expect(form.fields[0]?.name).toBe("goal_lap_count");
	});

	it("lists race formats and fetches edit form with saved values", async () => {
		const listWire = create(RaceFormatsSchema, {
			formats: [
				create(RaceFormatDataSchema, {
					id: 7,
					name: "Sprint",
					stageTimeSec: 3,
					randomStageDelay: 1000,
					unlimitedTime: false,
					raceTimeSec: 120,
					overtimeSec: 15,
					rulesetId: "first_to_lap",
				}),
			],
		});
		const formWire = create(UIFormSchemaSchema, { fields: [] });
		const fetchMock = vi
			.fn<typeof fetch>()
			.mockResolvedValueOnce(
				protobufResponse(toBinary(RaceFormatsSchema, listWire)),
			)
			.mockResolvedValueOnce(
				protobufResponse(toBinary(UIFormSchemaSchema, formWire)),
			);
		vi.stubGlobal("fetch", fetchMock);

		const formats = await getRaceFormats();
		expect(formats).toStrictEqual([
			{
				id: 7,
				name: "Sprint",
				stageTimeSec: 3,
				randomStageDelay: 1000,
				unlimitedTime: false,
				raceTimeSec: 120,
				overtimeSec: 15,
				rulesetId: "first_to_lap",
			},
		]);

		const form = await getRaceFormatForm(7);
		expect(fetchMock.mock.calls[1]?.[0]).toBe("/api/raceformats/7/form");
		expect(form.fields).toStrictEqual([]);
	});

	it("creates and updates race formats with protobuf payloads", async () => {
		const responseWire = create(RaceFormatDataSchema, {
			id: 9,
			name: "Main",
			stageTimeSec: 5,
			randomStageDelay: 0,
			unlimitedTime: true,
			raceTimeSec: 0,
			overtimeSec: 0,
			rulesetId: "first_to_lap",
		});
		const fetchMock = vi
			.fn<typeof fetch>()
			.mockResolvedValueOnce(
				protobufResponse(toBinary(RaceFormatDataSchema, responseWire), 201),
			)
			.mockResolvedValueOnce(
				protobufResponse(toBinary(RaceFormatDataSchema, responseWire), 200),
			);
		vi.stubGlobal("fetch", fetchMock);

		const payload = {
			name: "Main",
			stageTimeSec: 5,
			randomStageDelay: 0,
			unlimitedTime: true,
			raceTimeSec: 0,
			overtimeSec: 0,
			rulesetId: "first_to_lap",
			customFields: create(UIFormSubmissionSchema, {
				entries: [
					create(UIFormEntrySchema, {
						name: "goal_lap_count",
						value: create(UIFormValueSchema, {
							value: { case: "number", value: 5 },
						}),
					}),
				],
			}),
		};

		const created = await createRaceFormat(payload);
		expect(created.id).toBe(9);
		const [postUrl, postInit] = fetchMock.mock.calls[0] ?? [];
		expect(postUrl).toBe("/api/raceformats");
		expect(postInit?.method).toBe("POST");
		const postDecoded = fromBinary(
			RaceFormatRequestSchema,
			postInit?.body as Uint8Array,
		);
		expect(postDecoded.name).toBe("Main");
		expect(postDecoded.customFields?.entries[0]?.name).toBe("goal_lap_count");

		const updated = await updateRaceFormat(9, payload);
		expect(updated.name).toBe("Main");
		const [putUrl, putInit] = fetchMock.mock.calls[1] ?? [];
		expect(putUrl).toBe("/api/raceformats/9");
		expect(putInit?.method).toBe("PUT");
	});
});
