import { describe, expect, it, vi } from "vitest";
import {
	type AudioContextLike,
	type AudioNodeLike,
	computeStageAudioCues,
	createRaceAudioScheduler,
	type GainNodeLike,
	type OscillatorNodeLike,
} from "./raceAudio";

class FakeOscillator implements OscillatorNodeLike {
	type: OscillatorType = "sine";
	readonly frequency = {
		value: 0,
		setValueAtTime: vi.fn(),
		linearRampToValueAtTime: vi.fn(),
	};
	private endedListeners = new Set<() => void>();
	readonly start = vi.fn();
	readonly stop = vi.fn();
	readonly connect = vi.fn();
	readonly disconnect = vi.fn();

	addEventListener(_type: "ended", listener: () => void): void {
		this.endedListeners.add(listener);
	}

	removeEventListener(_type: "ended", listener: () => void): void {
		this.endedListeners.delete(listener);
	}

	triggerEnded(): void {
		for (const listener of Array.from(this.endedListeners)) {
			listener();
		}
	}
}

class FakeGain implements GainNodeLike {
	readonly gain = {
		value: 0,
		setValueAtTime: vi.fn(),
		linearRampToValueAtTime: vi.fn(),
	};
	readonly connect = vi.fn();
	readonly disconnect = vi.fn();
}

function createFakeAudioContext(initialState: AudioContextState = "running") {
	let state: AudioContextState = initialState;
	const oscillators: FakeOscillator[] = [];
	const gains: FakeGain[] = [];
	const destination: AudioNodeLike = {
		connect: vi.fn(),
		disconnect: vi.fn(),
	};

	const ctx: AudioContextLike = {
		currentTime: 10.0,
		get state() {
			return state;
		},
		destination,
		createOscillator() {
			const osc = new FakeOscillator();
			oscillators.push(osc);
			return osc;
		},
		createGain() {
			const gain = new FakeGain();
			gains.push(gain);
			return gain;
		},
		resume() {
			state = "running";
			return Promise.resolve();
		},
		close() {
			state = "closed";
			return Promise.resolve();
		},
	};

	return { ctx, oscillators, gains };
}

describe("computeStageAudioCues", () => {
	it("schedules countdown beeps over stageTimeSec only and leaves random delay silent", () => {
		const cues = computeStageAudioCues(
			{
				stageStartMs: 10_000,
				targetStartMs: 14_500, // 3s fixed + 1.5s random delay
				stageTimeSec: 3,
				randomStageDelayMs: 2_000,
			},
			10_000,
			5.0,
		);

		expect(cues).toStrictEqual([
			{
				kind: "countdown",
				startTimeSec: 5.0,
				durationSec: 0.15,
				frequencyHz: 440,
			},
			{
				kind: "countdown",
				startTimeSec: 6.0,
				durationSec: 0.15,
				frequencyHz: 440,
			},
			{
				kind: "countdown",
				startTimeSec: 7.0,
				durationSec: 0.15,
				frequencyHz: 440,
			},
			{ kind: "start", startTimeSec: 9.5, durationSec: 0.5, frequencyHz: 880 },
		]);
	});

	it("clamps slightly late first countdown beep and skips already-passed beeps", () => {
		// Arrived 50ms after stageStartMs -> beep 0 clamps to audioCurrentTime, beeps 1..2 future
		const cuesEarly = computeStageAudioCues(
			{
				stageStartMs: 10_000,
				targetStartMs: 13_000,
				stageTimeSec: 3,
				randomStageDelayMs: 0,
			},
			10_050,
			2.0,
		);
		expect(cuesEarly.map((c) => c.startTimeSec)).toStrictEqual([
			2.0, 2.95, 3.95, 4.95,
		]);

		// Arrived 1200ms after stageStartMs -> beep 0 skipped, beeps 1..2 + start scheduled
		const cuesMid = computeStageAudioCues(
			{
				stageStartMs: 10_000,
				targetStartMs: 13_000,
				stageTimeSec: 3,
				randomStageDelayMs: 0,
			},
			11_200,
			2.0,
		);
		expect(cuesMid.map((c) => c.startTimeSec)).toStrictEqual([2.8, 3.8]);
	});

	it("handles zero-second staging and skips start tone far in the past", () => {
		const zeroStage = computeStageAudioCues(
			{
				stageStartMs: 10_000,
				targetStartMs: 10_500,
				stageTimeSec: 0,
				randomStageDelayMs: 500,
			},
			10_000,
			1.0,
		);
		expect(zeroStage).toStrictEqual([
			{ kind: "start", startTimeSec: 1.5, durationSec: 0.5, frequencyHz: 880 },
		]);

		const stale = computeStageAudioCues(
			{
				stageStartMs: 10_000,
				targetStartMs: 11_000,
				stageTimeSec: 1,
				randomStageDelayMs: 0,
			},
			12_000,
			1.0,
		);
		expect(stale).toStrictEqual([]);
	});
});

describe("createRaceAudioScheduler", () => {
	it("unlocks suspended AudioContext, schedules cues, and cancels cleanly", async () => {
		const { ctx, oscillators, gains } = createFakeAudioContext("suspended");
		const scheduler = createRaceAudioScheduler({
			createAudioContext: () => ctx,
		});

		expect(scheduler.isUnlocked()).toBe(false);
		expect(await scheduler.unlock()).toBe(true);
		expect(scheduler.isUnlocked()).toBe(true);

		const scheduled = scheduler.scheduleStageCues(
			{
				stageStartMs: 5_000,
				targetStartMs: 7_000,
				stageTimeSec: 2,
				randomStageDelayMs: 0,
			},
			5_000,
		);

		expect(scheduled).toBe(true);
		expect(scheduler.hasPendingStartTone()).toBe(true);
		expect(oscillators).toHaveLength(3);
		expect(oscillators[0]?.start).toHaveBeenCalledWith(10.0);
		expect(oscillators[1]?.start).toHaveBeenCalledWith(11.0);
		expect(oscillators[2]?.start).toHaveBeenCalledWith(12.0);
		expect(oscillators[2]?.frequency.value).toBe(880);

		scheduler.cancelScheduled();
		expect(scheduler.hasPendingStartTone()).toBe(false);
		for (const osc of oscillators) {
			expect(osc.stop).toHaveBeenCalledTimes(2);
			expect(osc.stop).toHaveBeenLastCalledWith();
			expect(osc.disconnect).toHaveBeenCalledTimes(1);
		}
		for (const gain of gains) {
			expect(gain.disconnect).toHaveBeenCalledTimes(1);
		}
	});

	it("plays immediate fallback start tone and cleans up ended nodes", async () => {
		const { ctx, oscillators } = createFakeAudioContext("running");
		const scheduler = createRaceAudioScheduler({
			createAudioContext: () => ctx,
		});
		await scheduler.unlock();

		expect(scheduler.playStartToneNow()).toBe(true);
		expect(oscillators).toHaveLength(1);
		expect(oscillators[0]?.frequency.value).toBe(880);
		expect(oscillators[0]?.start).toHaveBeenCalledWith(10.0);
		expect(oscillators[0]?.stop).toHaveBeenCalledWith(10.5);

		oscillators[0]?.triggerEnded();
		expect(oscillators[0]?.disconnect).toHaveBeenCalledTimes(1);

		scheduler.dispose();
		expect(scheduler.playStartToneNow()).toBe(false);
	});
});
