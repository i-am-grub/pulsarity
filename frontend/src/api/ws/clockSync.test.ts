import { describe, expect, it } from "vitest";
import {
	CLOCK_SYNC_MAX_SAMPLE_RTT_MS,
	CLOCK_SYNC_STALE_MS,
	CLOCK_SYNC_WINDOW_SIZE,
	computeClockSyncSample,
	computeJitterMs,
	createClockSyncEstimator,
	estimateClockOffset,
	localTimeToServerMs,
	serverTimeToLocalMs,
	UNSYNCED_CLOCK_SNAPSHOT,
} from "./clockSync";

describe("computeClockSyncSample", () => {
	it("computes NTP RTT and offset subtracting server processing time", () => {
		// Client clock = 1000..1024 (24ms total), server clock = 5010..5014 (4ms processing)
		// Network RTT = 24 - 4 = 20ms, one-way = 10ms
		// Server is 4000ms ahead of client: t2 = 1000 + 10 + 4000 = 5010, t3 = 5014, t4 = 1024
		const sample = computeClockSyncSample({
			clientSendMs: 1_000,
			serverRecvMs: 5_010,
			serverSendMs: 5_014,
			clientRecvMs: 1_024,
		});

		expect(sample).toStrictEqual({
			offsetMs: 4_000,
			rttMs: 20,
			receivedAtMs: 1_024,
		});
	});

	it("handles asymmetric delays using standard NTP midpoint estimate", () => {
		const sample = computeClockSyncSample({
			clientSendMs: 100,
			serverRecvMs: 1_130, // 30ms uplink + 1000ms offset
			serverSendMs: 1_130,
			clientRecvMs: 140, // 10ms downlink
		});

		expect(sample).toStrictEqual({
			offsetMs: 1_010,
			rttMs: 40,
			receivedAtMs: 140,
		});
	});

	it("clamps minor negative RTT from browser timer coarsening on localhost", () => {
		const sample = computeClockSyncSample({
			clientSendMs: 1_000,
			serverRecvMs: 2_000,
			serverSendMs: 2_002,
			clientRecvMs: 1_000,
		});

		expect(sample).toStrictEqual({
			offsetMs: 1_001,
			rttMs: 0,
			receivedAtMs: 1_000,
		});
	});

	it.each([
		{
			label: "NaN timestamp",
			input: {
				clientSendMs: Number.NaN,
				serverRecvMs: 10,
				serverSendMs: 10,
				clientRecvMs: 20,
			},
		},
		{
			label: "Infinity timestamp",
			input: {
				clientSendMs: 10,
				serverRecvMs: Number.POSITIVE_INFINITY,
				serverSendMs: 20,
				clientRecvMs: 20,
			},
		},
		{
			label: "clientRecvMs < clientSendMs",
			input: {
				clientSendMs: 100,
				serverRecvMs: 10,
				serverSendMs: 10,
				clientRecvMs: 99,
			},
		},
		{
			label: "serverSendMs < serverRecvMs",
			input: {
				clientSendMs: 10,
				serverRecvMs: 100,
				serverSendMs: 99,
				clientRecvMs: 20,
			},
		},
		{
			label: "rawRtt < -5ms anomaly",
			input: {
				clientSendMs: 100,
				serverRecvMs: 100,
				serverSendMs: 110,
				clientRecvMs: 104,
			},
		},
		{
			label: "RTT exceeding max sample threshold",
			input: {
				clientSendMs: 0,
				serverRecvMs: 10,
				serverSendMs: 10,
				clientRecvMs: CLOCK_SYNC_MAX_SAMPLE_RTT_MS + 1,
			},
		},
	])("returns null for $label", ({ input }) => {
		expect(computeClockSyncSample(input)).toBeNull();
	});
});

describe("computeJitterMs", () => {
	it("returns null for fewer than 2 samples", () => {
		expect(computeJitterMs([])).toBeNull();
		expect(
			computeJitterMs([{ offsetMs: 0, rttMs: 10, receivedAtMs: 100 }]),
		).toBeNull();
	});

	it("computes mean absolute RTT delta across consecutive samples", () => {
		expect(
			computeJitterMs([
				{ offsetMs: 0, rttMs: 10, receivedAtMs: 100 },
				{ offsetMs: 0, rttMs: 16, receivedAtMs: 200 },
				{ offsetMs: 0, rttMs: 12, receivedAtMs: 300 },
			]),
		).toBe(5);
	});
});

describe("estimateClockOffset", () => {
	it("requires at least 3 samples before marking isSynced true", () => {
		const twoSamples = [
			{ offsetMs: 500, rttMs: 10, receivedAtMs: 100 },
			{ offsetMs: 502, rttMs: 12, receivedAtMs: 200 },
		];

		const snapshot = estimateClockOffset(twoSamples, 250);
		expect(snapshot.isSynced).toBe(false);
		expect(snapshot.sampleCount).toBe(2);
		expect(snapshot.offsetMs).toBe(500);
		expect(snapshot.minRttMs).toBe(10);
		expect(snapshot.jitterMs).toBe(2);
	});

	it("filters out high-RTT outliers via min-RTT half median", () => {
		const samples = [
			{ offsetMs: 1_000, rttMs: 8, receivedAtMs: 100 },
			{ offsetMs: 1_004, rttMs: 10, receivedAtMs: 200 },
			{ offsetMs: 1_002, rttMs: 12, receivedAtMs: 300 },
			{ offsetMs: 1_650, rttMs: 450, receivedAtMs: 400 },
			{ offsetMs: 400, rttMs: 600, receivedAtMs: 500 },
			{ offsetMs: 1_001, rttMs: 14, receivedAtMs: 600 },
		];

		// Lowest-RTT half (3 of 6): rtts 8, 10, 12 -> offsets 1000, 1002, 1004 -> median 1002
		const snapshot = estimateClockOffset(samples, 650);
		expect(snapshot.isSynced).toBe(true);
		expect(snapshot.offsetMs).toBe(1_002);
		expect(snapshot.rttMs).toBe(10);
		expect(snapshot.minRttMs).toBe(8);
		expect(snapshot.sampleCount).toBe(6);
	});

	it("drops stale samples older than CLOCK_SYNC_STALE_MS", () => {
		const samples = [
			{ offsetMs: 1_000, rttMs: 10, receivedAtMs: 1_000 },
			{ offsetMs: 1_000, rttMs: 10, receivedAtMs: 2_000 },
			{ offsetMs: 1_000, rttMs: 10, receivedAtMs: 3_000 },
		];

		const expired = estimateClockOffset(
			samples,
			3_000 + CLOCK_SYNC_STALE_MS + 1,
		);
		expect(expired).toStrictEqual(UNSYNCED_CLOCK_SNAPSHOT);
	});
});

describe("createClockSyncEstimator", () => {
	it("retains a sliding window of CLOCK_SYNC_WINDOW_SIZE samples", () => {
		const estimator = createClockSyncEstimator();

		for (let i = 0; i < CLOCK_SYNC_WINDOW_SIZE + 4; i += 1) {
			const t1 = i * 1_000;
			estimator.addSample({
				clientSendMs: t1,
				serverRecvMs: t1 + 505,
				serverSendMs: t1 + 505,
				clientRecvMs: t1 + 10,
			});
		}

		const snapshot = estimator.getSnapshot(
			(CLOCK_SYNC_WINDOW_SIZE + 3) * 1_000 + 10,
		);
		expect(snapshot.isSynced).toBe(true);
		expect(snapshot.sampleCount).toBe(CLOCK_SYNC_WINDOW_SIZE);
		expect(snapshot.offsetMs).toBe(500);
	});

	it("resets the window on low-RTT step change (e.g. tab sleep / server restart)", () => {
		const estimator = createClockSyncEstimator();

		for (let i = 0; i < 4; i += 1) {
			const t1 = i * 1_000;
			estimator.addSample({
				clientSendMs: t1,
				serverRecvMs: t1 + 1_005,
				serverSendMs: t1 + 1_005,
				clientRecvMs: t1 + 10,
			});
		}
		expect(estimator.getSnapshot(3_010).offsetMs).toBe(1_000);

		// Sudden 2000ms offset shift with low RTT triggers window reset
		const afterStep = estimator.addSample({
			clientSendMs: 4_000,
			serverRecvMs: 7_005,
			serverSendMs: 7_005,
			clientRecvMs: 4_010,
		});
		expect(afterStep.sampleCount).toBe(1);
		expect(afterStep.isSynced).toBe(false);
		expect(afterStep.offsetMs).toBe(3_000);
	});

	it("translates timestamps symmetrically and resets cleanly", () => {
		expect(serverTimeToLocalMs(5_000, 1_200)).toBe(3_800);
		expect(localTimeToServerMs(3_800, 1_200)).toBe(5_000);

		const estimator = createClockSyncEstimator();
		estimator.addSample({
			clientSendMs: 0,
			serverRecvMs: 105,
			serverSendMs: 105,
			clientRecvMs: 10,
		});
		expect(estimator.reset()).toStrictEqual(UNSYNCED_CLOCK_SNAPSHOT);
		expect(estimator.getSnapshot(10)).toStrictEqual(UNSYNCED_CLOCK_SNAPSHOT);
	});
});
