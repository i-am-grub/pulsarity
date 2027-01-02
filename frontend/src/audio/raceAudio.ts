export interface RaceStageTiming {
	readonly stageStartMs: number;
	readonly targetStartMs: number;
	readonly stageTimeSec: number;
	readonly randomStageDelayMs: number;
}

export interface ScheduledToneCue {
	readonly kind: "countdown" | "start";
	readonly startTimeSec: number;
	readonly durationSec: number;
	readonly frequencyHz: number;
}

export interface AudioParamLike {
	value: number;
	setValueAtTime(value: number, startTime: number): void;
	linearRampToValueAtTime(value: number, endTime: number): void;
}

export interface AudioNodeLike {
	connect(destination: AudioNodeLike): void;
	disconnect(): void;
}

export interface OscillatorNodeLike extends AudioNodeLike {
	type: OscillatorType;
	readonly frequency: AudioParamLike;
	addEventListener(type: "ended", listener: () => void): void;
	removeEventListener(type: "ended", listener: () => void): void;
	start(when?: number): void;
	stop(when?: number): void;
}

export interface GainNodeLike extends AudioNodeLike {
	readonly gain: AudioParamLike;
}

export interface AudioContextLike {
	readonly currentTime: number;
	readonly state: AudioContextState;
	readonly destination: AudioNodeLike;
	createOscillator(): OscillatorNodeLike;
	createGain(): GainNodeLike;
	resume(): Promise<void>;
	close(): Promise<void>;
}

const COUNTDOWN_FREQUENCY_HZ = 440;
const COUNTDOWN_DURATION_SEC = 0.15;
const COUNTDOWN_LATE_TOLERANCE_MS = 150;

const START_FREQUENCY_HZ = 880;
const START_DURATION_SEC = 0.5;
const START_LATE_TOLERANCE_MS = 500;

const ENVELOPE_RAMP_SEC = 0.005;
const PEAK_GAIN = 0.25;
const FLOOR_GAIN = 0.0001;

/**
 * Compute hardware-clock `AudioContext` cue timings for a staged race.
 *
 * Countdown beeps are scheduled only over the deterministic `stageTimeSec`
 * window (`[stageStartMs, stageStartMs + stageTimeSec * 1000)`), leaving any
 * `randomStageDelayMs` period silent before the `targetStartMs` GO tone.
 */
export function computeStageAudioCues(
	stage: RaceStageTiming,
	serverNowMs: number,
	audioCurrentTime: number,
): readonly ScheduledToneCue[] {
	if (!Number.isFinite(serverNowMs) || !Number.isFinite(audioCurrentTime)) {
		return [];
	}

	const cues: ScheduledToneCue[] = [];
	const stageSeconds = Math.max(0, Math.floor(stage.stageTimeSec));

	for (let i = 0; i < stageSeconds; i += 1) {
		const cueServerMs = stage.stageStartMs + i * 1_000;
		const delayMs = cueServerMs - serverNowMs;
		if (delayMs >= 0) {
			cues.push({
				kind: "countdown",
				startTimeSec: audioCurrentTime + delayMs / 1_000,
				durationSec: COUNTDOWN_DURATION_SEC,
				frequencyHz: COUNTDOWN_FREQUENCY_HZ,
			});
		} else if (delayMs >= -COUNTDOWN_LATE_TOLERANCE_MS) {
			cues.push({
				kind: "countdown",
				startTimeSec: audioCurrentTime,
				durationSec: COUNTDOWN_DURATION_SEC,
				frequencyHz: COUNTDOWN_FREQUENCY_HZ,
			});
		}
	}

	const startDelayMs = stage.targetStartMs - serverNowMs;
	if (startDelayMs >= 0) {
		cues.push({
			kind: "start",
			startTimeSec: audioCurrentTime + startDelayMs / 1_000,
			durationSec: START_DURATION_SEC,
			frequencyHz: START_FREQUENCY_HZ,
		});
	} else if (startDelayMs >= -START_LATE_TOLERANCE_MS) {
		cues.push({
			kind: "start",
			startTimeSec: audioCurrentTime,
			durationSec: START_DURATION_SEC,
			frequencyHz: START_FREQUENCY_HZ,
		});
	}

	return cues;
}

export interface RaceAudioSchedulerOptions {
	readonly createAudioContext?: () => AudioContextLike | null;
}

export interface RaceAudioScheduler {
	unlock(): Promise<boolean>;
	isUnlocked(): boolean;
	scheduleStageCues(stage: RaceStageTiming, serverNowMs: number): boolean;
	playStartToneNow(): boolean;
	cancelScheduled(): void;
	hasPendingStartTone(): boolean;
	clearPendingStartTone(): void;
	dispose(): void;
}

interface ActiveCueNodes {
	readonly oscillator: OscillatorNodeLike;
	readonly gain: GainNodeLike;
	readonly onEnded: () => void;
}

function defaultCreateAudioContext(): AudioContextLike | null {
	if (typeof AudioContext === "undefined") {
		return null;
	}
	return new AudioContext();
}

/**
 * Web Audio cue scheduler driving synthesized countdown and start tones on the
 * browser's `AudioContext.currentTime` hardware clock.
 */
export function createRaceAudioScheduler(
	options?: RaceAudioSchedulerOptions,
): RaceAudioScheduler {
	const createCtx = options?.createAudioContext ?? defaultCreateAudioContext;
	let audioCtx: AudioContextLike | null = null;
	const activeNodes = new Set<ActiveCueNodes>();
	let pendingStartTone = false;
	let disposed = false;

	function ensureContext(): AudioContextLike | null {
		if (disposed) {
			return null;
		}
		audioCtx ??= createCtx();
		return audioCtx;
	}

	function scheduleCueNode(ctx: AudioContextLike, cue: ScheduledToneCue): void {
		const oscillator = ctx.createOscillator();
		const gain = ctx.createGain();
		const endTimeSec = cue.startTimeSec + cue.durationSec;
		const rampSec = Math.min(ENVELOPE_RAMP_SEC, cue.durationSec / 4);

		oscillator.type = "sine";
		oscillator.frequency.value = cue.frequencyHz;

		gain.gain.setValueAtTime(FLOOR_GAIN, cue.startTimeSec);
		gain.gain.linearRampToValueAtTime(PEAK_GAIN, cue.startTimeSec + rampSec);
		gain.gain.setValueAtTime(PEAK_GAIN, endTimeSec - rampSec);
		gain.gain.linearRampToValueAtTime(FLOOR_GAIN, endTimeSec);

		oscillator.connect(gain);
		gain.connect(ctx.destination);

		const onEnded = (): void => {
			activeNodes.delete(entry);
			try {
				oscillator.disconnect();
				gain.disconnect();
			} catch {
				// Ignore teardown errors on already-disconnected nodes
			}
		};
		const entry: ActiveCueNodes = { oscillator, gain, onEnded };
		activeNodes.add(entry);
		oscillator.addEventListener("ended", onEnded);

		oscillator.start(cue.startTimeSec);
		oscillator.stop(endTimeSec);
	}

	function cancelScheduled(): void {
		pendingStartTone = false;
		for (const entry of Array.from(activeNodes)) {
			entry.oscillator.removeEventListener("ended", entry.onEnded);
			try {
				entry.oscillator.stop();
			} catch {
				// Ignore if already stopped or not started
			}
			try {
				entry.oscillator.disconnect();
				entry.gain.disconnect();
			} catch {
				// Ignore teardown errors
			}
		}
		activeNodes.clear();
	}

	async function unlock(): Promise<boolean> {
		const ctx = ensureContext();
		if (ctx === null) {
			return false;
		}
		if (ctx.state === "suspended") {
			try {
				await ctx.resume();
			} catch {
				return false;
			}
		}
		return ctx.state === "running";
	}

	function isUnlocked(): boolean {
		return audioCtx?.state === "running";
	}

	function scheduleStageCues(
		stage: RaceStageTiming,
		serverNowMs: number,
	): boolean {
		cancelScheduled();
		const ctx = ensureContext();
		if (ctx?.state !== "running") {
			return false;
		}

		const cues = computeStageAudioCues(stage, serverNowMs, ctx.currentTime);
		for (const cue of cues) {
			scheduleCueNode(ctx, cue);
		}

		pendingStartTone = cues.some((cue) => cue.kind === "start");
		return pendingStartTone;
	}

	function playStartToneNow(): boolean {
		const ctx = ensureContext();
		if (ctx?.state !== "running") {
			return false;
		}

		scheduleCueNode(ctx, {
			kind: "start",
			startTimeSec: ctx.currentTime,
			durationSec: START_DURATION_SEC,
			frequencyHz: START_FREQUENCY_HZ,
		});
		return true;
	}

	function hasPendingStartTone(): boolean {
		return pendingStartTone;
	}

	function clearPendingStartTone(): void {
		pendingStartTone = false;
	}

	function dispose(): void {
		if (disposed) {
			return;
		}
		disposed = true;
		cancelScheduled();
		if (audioCtx !== null) {
			const ctxToClose = audioCtx;
			audioCtx = null;
			void ctxToClose.close().catch(() => undefined);
		}
	}

	return {
		unlock,
		isUnlocked,
		scheduleStageCues,
		playStartToneNow,
		cancelScheduled,
		hasPendingStartTone,
		clearPendingStartTone,
		dispose,
	};
}
