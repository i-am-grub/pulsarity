export const CLOCK_SYNC_WINDOW_SIZE = 8;
export const CLOCK_SYNC_MIN_SAMPLES = 3;
export const CLOCK_SYNC_MAX_SAMPLE_RTT_MS = 2_000;
export const CLOCK_SYNC_MAX_SYNC_RTT_MS = 1_000;
export const CLOCK_SYNC_STALE_MS = 60_000;
export const CLOCK_SYNC_STEP_RESET_MS = 500;
export const CLOCK_SYNC_STEP_MAX_RTT_MS = 250;
export const CLOCK_SYNC_BURST_COUNT = 5;
export const CLOCK_SYNC_BURST_INTERVAL_MS = 200;
export const CLOCK_SYNC_STEADY_INTERVAL_MS = 5_000;

const CLOCK_COARSENING_TOLERANCE_MS = 5;

export interface ClockSyncSampleInput {
	readonly clientSendMs: number;
	readonly serverRecvMs: number;
	readonly serverSendMs: number;
	readonly clientRecvMs: number;
}

export interface ClockSyncSample {
	readonly offsetMs: number;
	readonly rttMs: number;
	readonly receivedAtMs: number;
}

export interface ClockSyncSnapshot {
	readonly isSynced: boolean;
	readonly offsetMs: number | null;
	readonly rttMs: number | null;
	readonly minRttMs: number | null;
	readonly jitterMs: number | null;
	readonly sampleCount: number;
	readonly lastSampleAtMs: number | null;
}

export const UNSYNCED_CLOCK_SNAPSHOT: ClockSyncSnapshot = {
	isSynced: false,
	offsetMs: null,
	rttMs: null,
	minRttMs: null,
	jitterMs: null,
	sampleCount: 0,
	lastSampleAtMs: null,
};

function computeMedian(values: readonly number[]): number | null {
	if (values.length === 0) {
		return null;
	}
	const sorted = [...values].sort((a, b) => a - b);
	const mid = Math.floor(sorted.length / 2);
	const upper = sorted[mid];
	if (upper === undefined) {
		return null;
	}
	if (sorted.length % 2 === 1) {
		return upper;
	}
	const lower = sorted[mid - 1];
	if (lower === undefined) {
		return upper;
	}
	return (lower + upper) / 2;
}

/**
 * Compute a single NTP-style RTT and clock offset sample (`serverMs - clientMs`).
 * Returns `null` when timestamps are invalid or RTT exceeds the outlier threshold.
 */
export function computeClockSyncSample(
	input: ClockSyncSampleInput,
): ClockSyncSample | null {
	const { clientSendMs, serverRecvMs, serverSendMs, clientRecvMs } = input;
	if (
		!Number.isFinite(clientSendMs) ||
		!Number.isFinite(serverRecvMs) ||
		!Number.isFinite(serverSendMs) ||
		!Number.isFinite(clientRecvMs)
	) {
		return null;
	}

	if (clientRecvMs < clientSendMs || serverSendMs < serverRecvMs) {
		return null;
	}

	const rawRtt = clientRecvMs - clientSendMs - (serverSendMs - serverRecvMs);
	if (rawRtt < -CLOCK_COARSENING_TOLERANCE_MS) {
		return null;
	}

	const rttMs = Math.max(0, rawRtt);
	if (rttMs > CLOCK_SYNC_MAX_SAMPLE_RTT_MS) {
		return null;
	}

	const offsetMs =
		(serverRecvMs - clientSendMs + (serverSendMs - clientRecvMs)) / 2;

	return {
		offsetMs,
		rttMs,
		receivedAtMs: clientRecvMs,
	};
}

/**
 * Compute mean absolute RTT variation across consecutive samples in milliseconds.
 */
export function computeJitterMs(
	samples: readonly ClockSyncSample[],
): number | null {
	if (samples.length < 2) {
		return null;
	}

	let totalDiff = 0;
	for (let i = 1; i < samples.length; i += 1) {
		const prev = samples[i - 1];
		const curr = samples[i];
		if (prev !== undefined && curr !== undefined) {
			totalDiff += Math.abs(curr.rttMs - prev.rttMs);
		}
	}

	return totalDiff / (samples.length - 1);
}

/**
 * Estimate the client-server clock offset from recent samples using min-RTT
 * subset median filtering.
 */
export function estimateClockOffset(
	samples: readonly ClockSyncSample[],
	nowMs: number,
): ClockSyncSnapshot {
	if (!Number.isFinite(nowMs)) {
		return UNSYNCED_CLOCK_SNAPSHOT;
	}

	const valid = samples.filter(
		(sample) =>
			nowMs - sample.receivedAtMs <= CLOCK_SYNC_STALE_MS &&
			sample.receivedAtMs <= nowMs + CLOCK_COARSENING_TOLERANCE_MS,
	);
	if (valid.length === 0) {
		return UNSYNCED_CLOCK_SNAPSHOT;
	}

	const sortedByRtt = [...valid].sort((a, b) => a.rttMs - b.rttMs);
	const bestCount = Math.max(1, Math.ceil(sortedByRtt.length / 2));
	const bestSubset = sortedByRtt.slice(0, bestCount);

	const offsetMs = computeMedian(bestSubset.map((sample) => sample.offsetMs));
	const rttMs = computeMedian(bestSubset.map((sample) => sample.rttMs));
	const minRttMs = sortedByRtt[0]?.rttMs ?? null;
	const lastSampleAtMs = valid[valid.length - 1]?.receivedAtMs ?? null;
	const jitterMs = computeJitterMs(valid);

	const isSynced =
		valid.length >= CLOCK_SYNC_MIN_SAMPLES &&
		minRttMs !== null &&
		minRttMs <= CLOCK_SYNC_MAX_SYNC_RTT_MS;

	return {
		isSynced,
		offsetMs,
		rttMs,
		minRttMs,
		jitterMs,
		sampleCount: valid.length,
		lastSampleAtMs,
	};
}

/**
 * Translate a server monotonic timestamp (ms) into local `performance.now()` ms.
 */
export function serverTimeToLocalMs(
	serverMs: number,
	offsetMs: number,
): number {
	return serverMs - offsetMs;
}

/**
 * Translate a local `performance.now()` timestamp (ms) into server monotonic ms.
 */
export function localTimeToServerMs(localMs: number, offsetMs: number): number {
	return localMs + offsetMs;
}

export interface ClockSyncEstimator {
	addSample(input: ClockSyncSampleInput): ClockSyncSnapshot;
	getSnapshot(nowMs: number): ClockSyncSnapshot;
	reset(): ClockSyncSnapshot;
}

/**
 * Stateful sliding-window clock offset estimator with outlier rejection and
 * post-sleep step recovery.
 */
export function createClockSyncEstimator(): ClockSyncEstimator {
	let samples: ClockSyncSample[] = [];

	function getSnapshot(nowMs: number): ClockSyncSnapshot {
		return estimateClockOffset(samples, nowMs);
	}

	function addSample(input: ClockSyncSampleInput): ClockSyncSnapshot {
		const sample = computeClockSyncSample(input);
		if (sample === null) {
			return getSnapshot(input.clientRecvMs);
		}

		const current = getSnapshot(sample.receivedAtMs);
		const stepDetected =
			current.offsetMs !== null &&
			Math.abs(sample.offsetMs - current.offsetMs) > CLOCK_SYNC_STEP_RESET_MS &&
			sample.rttMs <= CLOCK_SYNC_STEP_MAX_RTT_MS;

		if (current.sampleCount === 0 || stepDetected) {
			samples = [sample];
		} else {
			samples = [...samples, sample].slice(-CLOCK_SYNC_WINDOW_SIZE);
		}

		return getSnapshot(sample.receivedAtMs);
	}

	function reset(): ClockSyncSnapshot {
		samples = [];
		return UNSYNCED_CLOCK_SNAPSHOT;
	}

	return {
		addSample,
		getSnapshot,
		reset,
	};
}
