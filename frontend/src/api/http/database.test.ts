import { create, toBinary } from "@bufbuild/protobuf";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
	HeatSchema,
	HeatsSchema,
	PilotSchema,
	PilotsSchema,
	RaceClassSchema,
	RaceClassesSchema,
	RaceEventSchema,
	RaceEventsSchema,
	RoundSchema,
	RoundsSchema,
} from "@/protobuf/database_pb";
import {
	getHeat,
	getHeats,
	getPilot,
	getPilots,
	getRaceClass,
	getRaceClasses,
	getRaceEvent,
	getRaceEvents,
	getRound,
	getRounds,
} from "./database";

const fetchMock = vi.fn<typeof fetch>();

function protobufResponse(bytes: Uint8Array, status = 200): Response {
	const copy = new Uint8Array(new ArrayBuffer(bytes.byteLength));
	copy.set(bytes);
	return new Response(copy, { status });
}

describe("HTTP database API", () => {
	beforeEach(() => {
		fetchMock.mockReset();
		vi.stubGlobal("fetch", fetchMock);
	});

	it("decodes a single pilot with attributes", async () => {
		const pilotBytes = toBinary(
			PilotSchema,
			create(PilotSchema, {
				id: 7,
				displayCallsign: "VIPER",
				displayName: "Viper One",
				attributes: [{ name: "pro" }, { name: "local" }],
			}),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(pilotBytes));

		expect(await getPilot(7)).toStrictEqual({
			id: 7,
			displayCallsign: "VIPER",
			displayName: "Viper One",
			attributes: ["pro", "local"],
		});
		expect(fetchMock).toHaveBeenLastCalledWith("/api/pilots/7", {
			signal: undefined,
		});
	});

	it("decodes paginated pilots with custom cursor and limit", async () => {
		const pilotsBytes = toBinary(
			PilotsSchema,
			create(PilotsSchema, {
				pilots: [
					{ id: 1, displayCallsign: "A", displayName: "Alpha" },
					{ id: 2, displayCallsign: "B", displayName: "Bravo" },
				],
			}),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(pilotsBytes));

		expect(await getPilots(10, 50)).toStrictEqual([
			{ id: 1, displayCallsign: "A", displayName: "Alpha", attributes: [] },
			{ id: 2, displayCallsign: "B", displayName: "Bravo", attributes: [] },
		]);
		expect(fetchMock).toHaveBeenLastCalledWith(
			"/api/pilots/?cursor=10&limit=50",
			{ signal: undefined },
		);
	});

	it.each([
		{
			label: "epoch zero",
			date: { seconds: 0n, nanos: 0 },
			expected: new Date(0),
		},
		{
			label: "empty Timestamp message defaults to epoch zero",
			date: {},
			expected: new Date(0),
		},
		{
			label: "sub-millisecond nanos (< 1_000_000) truncate to 0ms",
			date: { seconds: 10n, nanos: 999_999 },
			expected: new Date(10_000),
		},
		{
			label: "exact millisecond boundary (1_000_000 nanos === 1ms)",
			date: { seconds: 10n, nanos: 1_000_000 },
			expected: new Date(10_001),
		},
		{
			label: "high nanos (123_999_999) truncate toward zero",
			date: { seconds: 1_700_000_000n, nanos: 123_999_999 },
			expected: new Date(1_700_000_000 * 1000 + 123),
		},
		{
			label: "max valid nanos (999_999_999 === 999ms)",
			date: { seconds: 10n, nanos: 999_999_999 },
			expected: new Date(10_999),
		},
		{
			label: "pre-1970 negative seconds with positive nanos",
			date: { seconds: -1n, nanos: 500_000_000 },
			expected: new Date(-500),
		},
		{
			label: "negative seconds and negative nanos truncate toward zero",
			date: { seconds: -1n, nanos: -1_500_000 },
			expected: new Date(-1_001),
		},
	])("decodes RaceEvent timestamp for $label", async ({ date, expected }) => {
		const encoded = toBinary(
			RaceEventSchema,
			create(RaceEventSchema, {
				id: 3,
				name: "Spring Cup",
				date,
				attributes: [{ name: "outdoor" }],
			}),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(encoded));

		expect(await getRaceEvent(3)).toStrictEqual({
			id: 3,
			name: "Spring Cup",
			date: expected,
			attributes: ["outdoor"],
		});
	});

	it("decodes paginated race events with omitted dates", async () => {
		const eventsWithoutDate = toBinary(
			RaceEventsSchema,
			create(RaceEventsSchema, {
				events: [{ id: 4, name: "TBD Event" }],
			}),
		);
		fetchMock.mockResolvedValueOnce(protobufResponse(eventsWithoutDate));

		expect(await getRaceEvents()).toStrictEqual([
			{ id: 4, name: "TBD Event", date: null, attributes: [] },
		]);
		expect(fetchMock).toHaveBeenLastCalledWith(
			"/api/events/?cursor=0&limit=25",
			{ signal: undefined },
		);
	});

	it("decodes a single race class", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				toBinary(
					RaceClassSchema,
					create(RaceClassSchema, { id: 11, name: "Open" }),
				),
			),
		);

		expect(await getRaceClass(11)).toStrictEqual({
			id: 11,
			name: "Open",
			attributes: [],
		});
		expect(fetchMock).toHaveBeenLastCalledWith("/api/raceclasses/11", {
			signal: undefined,
		});
	});

	it("decodes paginated race classes with custom cursor and limit", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				toBinary(
					RaceClassesSchema,
					create(RaceClassesSchema, {
						raceclasses: [{ id: 12, name: "Spec" }],
					}),
				),
			),
		);

		expect(await getRaceClasses(3, 5, 10)).toStrictEqual([
			{ id: 12, name: "Spec", attributes: [] },
		]);
		expect(fetchMock).toHaveBeenLastCalledWith(
			"/api/events/3/raceclasses?cursor=5&limit=10",
			{ signal: undefined },
		);
	});

	it("decodes a single round with attributes", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				toBinary(
					RoundSchema,
					create(RoundSchema, {
						id: 20,
						roundNum: 1,
						attributes: [{ name: "seed" }],
					}),
				),
			),
		);

		expect(await getRound(20)).toStrictEqual({
			id: 20,
			roundNum: 1,
			attributes: ["seed"],
		});
		expect(fetchMock).toHaveBeenLastCalledWith("/api/rounds/20", {
			signal: undefined,
		});
	});

	it("decodes paginated rounds with default cursor and limit", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				toBinary(
					RoundsSchema,
					create(RoundsSchema, {
						rounds: [{ id: 21, roundNum: 2, attributes: [{ name: "qual" }] }],
					}),
				),
			),
		);

		expect(await getRounds(11)).toStrictEqual([
			{ id: 21, roundNum: 2, attributes: ["qual"] },
		]);
		expect(fetchMock).toHaveBeenLastCalledWith(
			"/api/raceclasses/11/rounds?cursor=0&limit=25",
			{ signal: undefined },
		);
	});

	it("decodes a single heat", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				toBinary(HeatSchema, create(HeatSchema, { id: 31, heatNum: 4 })),
			),
		);

		expect(await getHeat(31)).toStrictEqual({
			id: 31,
			heatNum: 4,
			attributes: [],
		});
		expect(fetchMock).toHaveBeenLastCalledWith("/api/heats/31", {
			signal: undefined,
		});
	});

	it("decodes paginated heats with custom cursor and limit", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				toBinary(
					HeatsSchema,
					create(HeatsSchema, {
						heats: [{ id: 32, heatNum: 5 }],
					}),
				),
			),
		);

		expect(await getHeats(21, 1, 15)).toStrictEqual([
			{ id: 32, heatNum: 5, attributes: [] },
		]);
		expect(fetchMock).toHaveBeenLastCalledWith(
			"/api/rounds/21/heats?cursor=1&limit=15",
			{ signal: undefined },
		);
	});

	it.each([
		{ label: "getPilot", call: () => getPilot(999) },
		{ label: "getRaceEvent", call: () => getRaceEvent(999) },
		{ label: "getRaceClass", call: () => getRaceClass(999) },
		{ label: "getRound", call: () => getRound(999) },
		{ label: "getHeat", call: () => getHeat(999) },
	])("$label returns null on 204 No Content", async ({ call }) => {
		fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));

		await expect(call()).resolves.toBeNull();
	});

	it.each([
		{
			label: "getPilots",
			bytes: () => toBinary(PilotsSchema, create(PilotsSchema)),
			call: () => getPilots(),
		},
		{
			label: "getRaceEvents",
			bytes: () => toBinary(RaceEventsSchema, create(RaceEventsSchema)),
			call: () => getRaceEvents(),
		},
		{
			label: "getRaceClasses",
			bytes: () => toBinary(RaceClassesSchema, create(RaceClassesSchema)),
			call: () => getRaceClasses(1),
		},
		{
			label: "getRounds",
			bytes: () => toBinary(RoundsSchema, create(RoundsSchema)),
			call: () => getRounds(1),
		},
		{
			label: "getHeats",
			bytes: () => toBinary(HeatsSchema, create(HeatsSchema)),
			call: () => getHeats(1),
		},
	])(
		"$label returns an empty array for empty payloads",
		async ({ bytes, call }) => {
			fetchMock.mockResolvedValueOnce(protobufResponse(bytes()));

			await expect(call()).resolves.toStrictEqual([]);
		},
	);

	it.each<{
		label: string;
		bytes: () => Uint8Array;
		call: () => Promise<unknown>;
		expected: unknown;
	}>([
		{
			label: "getPilot (preserving empty-string attribute names)",
			bytes: () =>
				toBinary(
					PilotSchema,
					create(PilotSchema, {
						attributes: [{ name: "" }, { name: "tag" }],
					}),
				),
			call: () => getPilot(0),
			expected: {
				id: 0,
				displayCallsign: "",
				displayName: "",
				attributes: ["", "tag"],
			},
		},
		{
			label: "getRaceEvent",
			bytes: () => toBinary(RaceEventSchema, create(RaceEventSchema)),
			call: () => getRaceEvent(0),
			expected: {
				id: 0,
				name: "",
				date: null,
				attributes: [],
			},
		},
		{
			label: "getRaceClass",
			bytes: () => toBinary(RaceClassSchema, create(RaceClassSchema)),
			call: () => getRaceClass(0),
			expected: {
				id: 0,
				name: "",
				attributes: [],
			},
		},
		{
			label: "getRound",
			bytes: () => toBinary(RoundSchema, create(RoundSchema)),
			call: () => getRound(0),
			expected: {
				id: 0,
				roundNum: 0,
				attributes: [],
			},
		},
		{
			label: "getHeat",
			bytes: () => toBinary(HeatSchema, create(HeatSchema)),
			call: () => getHeat(0),
			expected: {
				id: 0,
				heatNum: 0,
				attributes: [],
			},
		},
	])(
		"normalizes omitted wire fields to defaults for $label",
		async ({ bytes, call, expected }) => {
			fetchMock.mockResolvedValueOnce(protobufResponse(bytes()));

			await expect(call()).resolves.toStrictEqual(expected);
		},
	);
});
