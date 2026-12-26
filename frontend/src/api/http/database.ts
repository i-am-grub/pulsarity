import { fromBinary } from "@bufbuild/protobuf";
import type { Timestamp } from "@bufbuild/protobuf/wkt";
import {
	type Attribute as AttributeProto,
	type Heat as HeatProto,
	HeatSchema,
	HeatsSchema,
	type Pilot as PilotProto,
	PilotSchema,
	PilotsSchema,
	type RaceClass as RaceClassProto,
	RaceClassSchema,
	RaceClassesSchema,
	type RaceEvent as RaceEventProto,
	RaceEventSchema,
	RaceEventsSchema,
	type Round as RoundProto,
	RoundSchema,
	RoundsSchema,
} from "@/protobuf/database_pb";
import {
	buildCursorUrl,
	fetchOptionalProtobuf,
	fetchProtobuf,
	type HttpRequestOptions,
} from "./client";

/**
 * Pilot record from the backend database.
 */
export interface Pilot {
	readonly id: number;
	readonly displayCallsign: string;
	readonly displayName: string;
	readonly attributes: readonly string[];
}

/**
 * Race event record from the backend database.
 */
export interface RaceEvent {
	readonly id: number;
	readonly name: string;
	readonly date: Date | null;
	readonly attributes: readonly string[];
}

/**
 * Race class record from the backend database.
 */
export interface RaceClass {
	readonly id: number;
	readonly name: string;
	readonly attributes: readonly string[];
}

/**
 * Round record from the backend database.
 */
export interface Round {
	readonly id: number;
	readonly roundNum: number;
	readonly attributes: readonly string[];
}

/**
 * Heat record from the backend database.
 */
export interface Heat {
	readonly id: number;
	readonly heatNum: number;
	readonly attributes: readonly string[];
}

function toAttributes(
	attributes: readonly AttributeProto[],
): readonly string[] {
	return attributes.map((attr) => attr.name);
}

function toDate(timestamp: Timestamp | undefined): Date | null {
	if (!timestamp) {
		return null;
	}
	const seconds = Number(timestamp.seconds);
	const nanos = timestamp.nanos;
	return new Date(seconds * 1000 + Math.trunc(nanos / 1_000_000));
}

function toPilot(wire: PilotProto): Pilot {
	return {
		id: wire.id,
		displayCallsign: wire.displayCallsign,
		displayName: wire.displayName,
		attributes: toAttributes(wire.attributes),
	};
}

function toRaceEvent(wire: RaceEventProto): RaceEvent {
	return {
		id: wire.id,
		name: wire.name,
		date: toDate(wire.date),
		attributes: toAttributes(wire.attributes),
	};
}

function toRaceClass(wire: RaceClassProto): RaceClass {
	return {
		id: wire.id,
		name: wire.name,
		attributes: toAttributes(wire.attributes),
	};
}

function toRound(wire: RoundProto): Round {
	return {
		id: wire.id,
		roundNum: wire.roundNum,
		attributes: toAttributes(wire.attributes),
	};
}

function toHeat(wire: HeatProto): Heat {
	return {
		id: wire.id,
		heatNum: wire.heatNum,
		attributes: toAttributes(wire.attributes),
	};
}

/**
 * Fetches a single pilot by ID.
 *
 * @param id - Pilot ID.
 * @returns The pilot record, or `null` when the server responds with 204.
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getPilot(
	id: number,
	options?: HttpRequestOptions,
): Promise<Pilot | null> {
	const wire = await fetchOptionalProtobuf(
		`/api/pilots/${String(id)}`,
		(bytes) => fromBinary(PilotSchema, bytes),
		options,
	);
	return wire ? toPilot(wire) : null;
}

/**
 * Fetches a paginated list of pilots starting at `idCursor`.
 *
 * @param idCursor - Minimum pilot ID cursor.
 * @param limit - Maximum number of pilots to return.
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getPilots(
	idCursor = 0,
	limit = 25,
	options?: HttpRequestOptions,
): Promise<readonly Pilot[]> {
	const wire = await fetchProtobuf(
		buildCursorUrl("/api/pilots/", idCursor, limit),
		(bytes) => fromBinary(PilotsSchema, bytes),
		options,
	);
	return wire.pilots.map(toPilot);
}

/**
 * Fetches a single race event by ID.
 *
 * @param id - Race event ID.
 * @returns The race event record, or `null` when the server responds with 204.
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getRaceEvent(
	id: number,
	options?: HttpRequestOptions,
): Promise<RaceEvent | null> {
	const wire = await fetchOptionalProtobuf(
		`/api/events/${String(id)}`,
		(bytes) => fromBinary(RaceEventSchema, bytes),
		options,
	);
	return wire ? toRaceEvent(wire) : null;
}

/**
 * Fetches a paginated list of race events starting at `idCursor`.
 *
 * @param idCursor - Minimum race event ID cursor.
 * @param limit - Maximum number of race events to return.
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getRaceEvents(
	idCursor = 0,
	limit = 25,
	options?: HttpRequestOptions,
): Promise<readonly RaceEvent[]> {
	const wire = await fetchProtobuf(
		buildCursorUrl("/api/events/", idCursor, limit),
		(bytes) => fromBinary(RaceEventsSchema, bytes),
		options,
	);
	return wire.events.map(toRaceEvent);
}

/**
 * Fetches a single race class by ID.
 *
 * @param id - Race class ID.
 * @returns The race class record, or `null` when the server responds with 204.
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getRaceClass(
	id: number,
	options?: HttpRequestOptions,
): Promise<RaceClass | null> {
	const wire = await fetchOptionalProtobuf(
		`/api/raceclasses/${String(id)}`,
		(bytes) => fromBinary(RaceClassSchema, bytes),
		options,
	);
	return wire ? toRaceClass(wire) : null;
}

/**
 * Fetches a paginated list of race classes for a race event.
 *
 * @param eventId - Race event ID.
 * @param idCursor - Minimum race class ID cursor.
 * @param limit - Maximum number of race classes to return.
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getRaceClasses(
	eventId: number,
	idCursor = 0,
	limit = 25,
	options?: HttpRequestOptions,
): Promise<readonly RaceClass[]> {
	const wire = await fetchProtobuf(
		buildCursorUrl(
			`/api/events/${String(eventId)}/raceclasses`,
			idCursor,
			limit,
		),
		(bytes) => fromBinary(RaceClassesSchema, bytes),
		options,
	);
	return wire.raceclasses.map(toRaceClass);
}

/**
 * Fetches a single round by ID.
 *
 * @param id - Round ID.
 * @returns The round record, or `null` when the server responds with 204.
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getRound(
	id: number,
	options?: HttpRequestOptions,
): Promise<Round | null> {
	const wire = await fetchOptionalProtobuf(
		`/api/rounds/${String(id)}`,
		(bytes) => fromBinary(RoundSchema, bytes),
		options,
	);
	return wire ? toRound(wire) : null;
}

/**
 * Fetches a paginated list of rounds for a race class.
 *
 * @param raceclassId - Race class ID.
 * @param idCursor - Minimum round ID cursor.
 * @param limit - Maximum number of rounds to return.
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getRounds(
	raceclassId: number,
	idCursor = 0,
	limit = 25,
	options?: HttpRequestOptions,
): Promise<readonly Round[]> {
	const wire = await fetchProtobuf(
		buildCursorUrl(
			`/api/raceclasses/${String(raceclassId)}/rounds`,
			idCursor,
			limit,
		),
		(bytes) => fromBinary(RoundsSchema, bytes),
		options,
	);
	return wire.rounds.map(toRound);
}

/**
 * Fetches a single heat by ID.
 *
 * @param id - Heat ID.
 * @returns The heat record, or `null` when the server responds with 204.
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getHeat(
	id: number,
	options?: HttpRequestOptions,
): Promise<Heat | null> {
	const wire = await fetchOptionalProtobuf(
		`/api/heats/${String(id)}`,
		(bytes) => fromBinary(HeatSchema, bytes),
		options,
	);
	return wire ? toHeat(wire) : null;
}

/**
 * Fetches a paginated list of heats for a round.
 *
 * @param roundId - Round ID.
 * @param idCursor - Minimum heat ID cursor.
 * @param limit - Maximum number of heats to return.
 * @throws {HttpApiError} When the request fails or returns a non-OK status.
 */
export async function getHeats(
	roundId: number,
	idCursor = 0,
	limit = 25,
	options?: HttpRequestOptions,
): Promise<readonly Heat[]> {
	const wire = await fetchProtobuf(
		buildCursorUrl(`/api/rounds/${String(roundId)}/heats`, idCursor, limit),
		(bytes) => fromBinary(HeatsSchema, bytes),
		options,
	);
	return wire.heats.map(toHeat);
}
