import { beforeEach, describe, expect, it, vi } from "vitest";
import { pulsarity } from "@/protobuf/pulsarity_pb";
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
		const pilotBytes = pulsarity.db.Pilot.encode({
			id: 7,
			displayCallsign: "VIPER",
			displayName: "Viper One",
			attributes: [{ name: "pro" }, { name: "local" }],
		}).finish();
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
		const pilotsBytes = pulsarity.db.Pilots.encode({
			pilots: [
				{ id: 1, displayCallsign: "A", displayName: "Alpha" },
				{ id: 2, displayCallsign: "B", displayName: "Bravo" },
			],
		}).finish();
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
			date: { seconds: 0, nanos: 0 },
			expected: new Date(0),
		},
		{
			label: "empty Timestamp message defaults to epoch zero",
			date: {},
			expected: new Date(0),
		},
		{
			label: "sub-millisecond nanos (< 1_000_000) truncate to 0ms",
			date: { seconds: 10, nanos: 999_999 },
			expected: new Date(10_000),
		},
		{
			label: "exact millisecond boundary (1_000_000 nanos === 1ms)",
			date: { seconds: 10, nanos: 1_000_000 },
			expected: new Date(10_001),
		},
		{
			label: "high nanos (123_999_999) truncate toward zero",
			date: { seconds: 1_700_000_000, nanos: 123_999_999 },
			expected: new Date(1_700_000_000 * 1000 + 123),
		},
		{
			label: "max valid nanos (999_999_999 === 999ms)",
			date: { seconds: 10, nanos: 999_999_999 },
			expected: new Date(10_999),
		},
		{
			label: "pre-1970 negative seconds with positive nanos",
			date: { seconds: -1, nanos: 500_000_000 },
			expected: new Date(-500),
		},
		{
			label: "negative seconds and negative nanos truncate toward zero",
			date: { seconds: -1, nanos: -1_500_000 },
			expected: new Date(-1_001),
		},
	])("decodes RaceEvent timestamp for $label", async ({ date, expected }) => {
		const encoded = pulsarity.db.RaceEvent.encode({
			id: 3,
			name: "Spring Cup",
			date,
			attributes: [{ name: "outdoor" }],
		}).finish();
		fetchMock.mockResolvedValueOnce(protobufResponse(encoded));

		expect(await getRaceEvent(3)).toStrictEqual({
			id: 3,
			name: "Spring Cup",
			date: expected,
			attributes: ["outdoor"],
		});
	});

	it("decodes paginated race events with omitted dates", async () => {
		const eventsWithoutDate = pulsarity.db.RaceEvents.encode({
			events: [{ id: 4, name: "TBD Event" }],
		}).finish();
		fetchMock.mockResolvedValueOnce(protobufResponse(eventsWithoutDate));

		expect(await getRaceEvents()).toStrictEqual([
			{ id: 4, name: "TBD Event", date: null, attributes: [] },
		]);
		expect(fetchMock).toHaveBeenLastCalledWith(
			"/api/events/?cursor=0&limit=25",
			{ signal: undefined },
		);
	});

	it("decodes single and paginated race classes", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				pulsarity.db.RaceClass.encode({ id: 11, name: "Open" }).finish(),
			),
		);
		expect(await getRaceClass(11)).toStrictEqual({
			id: 11,
			name: "Open",
			attributes: [],
		});

		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				pulsarity.db.RaceClasses.encode({
					raceclasses: [{ id: 12, name: "Spec" }],
				}).finish(),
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

	it("decodes single and paginated rounds", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				pulsarity.db.Round.encode({
					id: 20,
					roundNum: 1,
					attributes: [{ name: "seed" }],
				}).finish(),
			),
		);
		expect(await getRound(20)).toStrictEqual({
			id: 20,
			roundNum: 1,
			attributes: ["seed"],
		});

		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				pulsarity.db.Rounds.encode({
					rounds: [{ id: 21, roundNum: 2, attributes: [{ name: "qual" }] }],
				}).finish(),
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

	it("decodes single and paginated heats", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				pulsarity.db.Heat.encode({ id: 31, heatNum: 4 }).finish(),
			),
		);
		expect(await getHeat(31)).toStrictEqual({
			id: 31,
			heatNum: 4,
			attributes: [],
		});

		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				pulsarity.db.Heats.encode({
					heats: [{ id: 32, heatNum: 5 }],
				}).finish(),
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
			bytes: () => pulsarity.db.Pilots.encode({}).finish(),
			call: () => getPilots(),
		},
		{
			label: "getRaceEvents",
			bytes: () => pulsarity.db.RaceEvents.encode({}).finish(),
			call: () => getRaceEvents(),
		},
		{
			label: "getRaceClasses",
			bytes: () => pulsarity.db.RaceClasses.encode({}).finish(),
			call: () => getRaceClasses(1),
		},
		{
			label: "getRounds",
			bytes: () => pulsarity.db.Rounds.encode({}).finish(),
			call: () => getRounds(1),
		},
		{
			label: "getHeats",
			bytes: () => pulsarity.db.Heats.encode({}).finish(),
			call: () => getHeats(1),
		},
	])(
		"$label returns an empty array for empty payloads",
		async ({ bytes, call }) => {
			fetchMock.mockResolvedValueOnce(protobufResponse(bytes()));

			await expect(call()).resolves.toStrictEqual([]);
		},
	);

	it("normalizes omitted wire fields to zero/empty defaults and preserves empty-string attribute names", async () => {
		fetchMock.mockResolvedValueOnce(
			protobufResponse(
				pulsarity.db.Pilot.encode({
					attributes: [{ name: "" }, { name: "tag" }],
				}).finish(),
			),
		);
		expect(await getPilot(0)).toStrictEqual({
			id: 0,
			displayCallsign: "",
			displayName: "",
			attributes: ["", "tag"],
		});

		fetchMock.mockResolvedValueOnce(
			protobufResponse(pulsarity.db.RaceEvent.encode({}).finish()),
		);
		expect(await getRaceEvent(0)).toStrictEqual({
			id: 0,
			name: "",
			date: null,
			attributes: [],
		});

		fetchMock.mockResolvedValueOnce(
			protobufResponse(pulsarity.db.RaceClass.encode({}).finish()),
		);
		expect(await getRaceClass(0)).toStrictEqual({
			id: 0,
			name: "",
			attributes: [],
		});

		fetchMock.mockResolvedValueOnce(
			protobufResponse(pulsarity.db.Round.encode({}).finish()),
		);
		expect(await getRound(0)).toStrictEqual({
			id: 0,
			roundNum: 0,
			attributes: [],
		});

		fetchMock.mockResolvedValueOnce(
			protobufResponse(pulsarity.db.Heat.encode({}).finish()),
		);
		expect(await getHeat(0)).toStrictEqual({
			id: 0,
			heatNum: 0,
			attributes: [],
		});
	});
});
