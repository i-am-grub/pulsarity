import { create, fromBinary, toBinary } from "@bufbuild/protobuf";
import {
	type RaceFormatData,
	RaceFormatDataSchema,
	RaceFormatRequestSchema,
	RaceFormatsSchema,
	RegisteredRulesetsSchema,
} from "@/protobuf/http_pb";
import {
	type UIFormSchema,
	UIFormSchemaSchema,
	type UIFormSubmission,
} from "@/protobuf/ui_pb";
import {
	fetchProtobuf,
	postProtobuf,
	putProtobuf,
	type HttpRequestOptions,
} from "./client";

/** Metadata describing a registered race ruleset. */
export interface RegisteredRuleset {
	readonly uid: string;
	readonly displayNameKey: string;
	readonly descriptionKey: string | undefined;
}

/** Normalized persisted race format record. */
export interface RaceFormat {
	readonly id: number;
	readonly name: string;
	readonly stageTimeSec: number;
	readonly randomStageDelay: number;
	readonly unlimitedTime: boolean;
	readonly raceTimeSec: number;
	readonly overtimeSec: number;
	readonly rulesetId: string;
}

/** Payload for creating or updating a race format and its custom ruleset fields. */
export interface RaceFormatPayload {
	readonly name: string;
	readonly stageTimeSec: number;
	readonly randomStageDelay: number;
	readonly unlimitedTime: boolean;
	readonly raceTimeSec: number;
	readonly overtimeSec: number;
	readonly rulesetId: string;
	readonly customFields: UIFormSubmission;
}

function toRaceFormat(wire: RaceFormatData): RaceFormat {
	return {
		id: wire.id,
		name: wire.name,
		stageTimeSec: wire.stageTimeSec,
		randomStageDelay: wire.randomStageDelay,
		unlimitedTime: wire.unlimitedTime,
		raceTimeSec: wire.raceTimeSec,
		overtimeSec: wire.overtimeSec,
		rulesetId: wire.rulesetId,
	};
}

function encodeRaceFormatRequest(payload: RaceFormatPayload): Uint8Array {
	const msg = create(RaceFormatRequestSchema, {
		name: payload.name,
		stageTimeSec: payload.stageTimeSec,
		randomStageDelay: payload.randomStageDelay,
		unlimitedTime: payload.unlimitedTime,
		raceTimeSec: payload.raceTimeSec,
		overtimeSec: payload.overtimeSec,
		rulesetId: payload.rulesetId,
		customFields: payload.customFields,
	});
	return toBinary(RaceFormatRequestSchema, msg);
}

/**
 * Fetches all registered race ruleset metadata.
 *
 * @throws {HttpApiError} When the request fails or the user lacks `READ_RACEFORMAT`.
 */
export async function getRegisteredRulesets(
	options?: HttpRequestOptions,
): Promise<readonly RegisteredRuleset[]> {
	const wire = await fetchProtobuf(
		"/api/rulesets",
		(bytes) => fromBinary(RegisteredRulesetsSchema, bytes),
		options,
	);
	return wire.rulesets.map((ruleset) => ({
		uid: ruleset.uid,
		displayNameKey: ruleset.displayNameKey,
		descriptionKey: ruleset.descriptionKey,
	}));
}

/**
 * Fetches the transient `UIFormSchema` for a registered ruleset's custom fields.
 *
 * @throws {HttpApiError} When the request fails or `uid` is unknown (404).
 */
export async function getRulesetForm(
	uid: string,
	options?: HttpRequestOptions,
): Promise<UIFormSchema> {
	return fetchProtobuf(
		`/api/rulesets/${encodeURIComponent(uid)}/form`,
		(bytes) => fromBinary(UIFormSchemaSchema, bytes),
		options,
	);
}

/**
 * Fetches all persisted race formats.
 *
 * @throws {HttpApiError} When the request fails or the user lacks `READ_RACEFORMAT`.
 */
export async function getRaceFormats(
	options?: HttpRequestOptions,
): Promise<readonly RaceFormat[]> {
	const wire = await fetchProtobuf(
		"/api/raceformats",
		(bytes) => fromBinary(RaceFormatsSchema, bytes),
		options,
	);
	return wire.formats.map(toRaceFormat);
}

/**
 * Fetches the `UIFormSchema` for an existing race format populated with saved values.
 *
 * @throws {HttpApiError} When the format or its ruleset is not found (404).
 */
export async function getRaceFormatForm(
	id: number,
	options?: HttpRequestOptions,
): Promise<UIFormSchema> {
	return fetchProtobuf(
		`/api/raceformats/${String(id)}/form`,
		(bytes) => fromBinary(UIFormSchemaSchema, bytes),
		options,
	);
}

/**
 * Creates a new race format and its custom ruleset fields atomically.
 *
 * @throws {HttpApiError} When validation fails (422) or unauthorized (403).
 */
export async function createRaceFormat(
	payload: RaceFormatPayload,
	options?: HttpRequestOptions,
): Promise<RaceFormat> {
	const response = await postProtobuf(
		"/api/raceformats",
		encodeRaceFormatRequest(payload),
		undefined,
		options,
	);
	const buffer = await response.arrayBuffer();
	return toRaceFormat(fromBinary(RaceFormatDataSchema, new Uint8Array(buffer)));
}

/**
 * Updates an existing race format and replaces its custom ruleset fields atomically.
 *
 * @throws {HttpApiError} When validation fails (422), not found (404), or unauthorized (403).
 */
export async function updateRaceFormat(
	id: number,
	payload: RaceFormatPayload,
	options?: HttpRequestOptions,
): Promise<RaceFormat> {
	const response = await putProtobuf(
		`/api/raceformats/${String(id)}`,
		encodeRaceFormatRequest(payload),
		undefined,
		options,
	);
	const buffer = await response.arrayBuffer();
	return toRaceFormat(fromBinary(RaceFormatDataSchema, new Uint8Array(buffer)));
}
