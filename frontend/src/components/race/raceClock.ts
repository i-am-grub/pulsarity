import type { RaceStageTiming } from "@/audio/raceAudio";

export type ClockDisplayPhase =
	| "ready"
	| "scheduled"
	| "staging"
	| "racing"
	| "overtime"
	| "paused"
	| "stopped";

export interface DisplayedClockInput {
	readonly phase: ClockDisplayPhase;
	readonly staging: RaceStageTiming | null;
	readonly stagingReceivedLocalMs: number | null;
	readonly raceStartLocalMs: number | null;
	readonly estimatedServerNowMs: number | null;
	readonly localNowMs: number;
}

/**
 * Format milliseconds as `MM:SS` using ceiling for countdowns and floor for
 * elapsed race timers.
 */
export function formatClockMs(
	ms: number,
	mode: "countdown" | "elapsed",
): string {
	const clampedMs = Number.isFinite(ms) ? Math.max(0, ms) : 0;
	const totalSeconds =
		mode === "countdown"
			? Math.ceil(clampedMs / 1_000)
			: Math.floor(clampedMs / 1_000);
	const minutes = Math.floor(totalSeconds / 60);
	const seconds = totalSeconds % 60;
	return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

/**
 * Compute the milliseconds to display on `RaceClock` for the active race phase.
 *
 * During `staging`, only the deterministic `stageTimeSec` window is counted
 * down so any `randomStageDelayMs` holds cleanly at `00:00` without leaking
 * the rolled start time.
 */
export function computeDisplayedClockMs(input: DisplayedClockInput): number {
	const {
		phase,
		staging,
		stagingReceivedLocalMs,
		raceStartLocalMs,
		estimatedServerNowMs,
		localNowMs,
	} = input;

	if (phase === "staging" && staging !== null) {
		const deterministicDurationMs = Math.max(0, staging.stageTimeSec * 1_000);
		if (estimatedServerNowMs !== null) {
			const deterministicEndMs = staging.stageStartMs + deterministicDurationMs;
			return Math.max(0, deterministicEndMs - estimatedServerNowMs);
		}
		if (stagingReceivedLocalMs !== null) {
			const fallbackEndMs = stagingReceivedLocalMs + deterministicDurationMs;
			return Math.max(0, fallbackEndMs - localNowMs);
		}
		return 0;
	}

	if (
		(phase === "racing" || phase === "overtime") &&
		raceStartLocalMs !== null
	) {
		return Math.max(0, localNowMs - raceStartLocalMs);
	}

	return 0;
}
