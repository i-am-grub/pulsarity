import { create } from "@bufbuild/protobuf";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ClockSyncClientState } from "@/api/ws";
import type { RaceAudioScheduler } from "@/audio/raceAudio";
import { RaceStageDataSchema } from "@/protobuf/websocket_pb";
import { RacePhase, useRaceStore } from "./race";

const UNSYNCED: ClockSyncClientState = {
	isSynced: false,
	offsetMs: null,
	rttMs: null,
	minRttMs: null,
	jitterMs: null,
	sampleCount: 0,
};

const mockState = vi.hoisted(() => {
	const clockSyncValue: ClockSyncClientState = {
		isSynced: false,
		offsetMs: null,
		rttMs: null,
		minRttMs: null,
		jitterMs: null,
		sampleCount: 0,
	};
	return {
		clockSyncValue,
		isLeaderValue: false,
		localNowMs: 1_000,
		setClockSync: vi.fn<(next: ClockSyncClientState) => void>(),
		setLeader: vi.fn<(next: boolean) => void>(),
		setAudioEligible: vi.fn(),
	};
});

vi.mock("@/api/ws", async () => {
	const { readonly, ref } = await import("vue");
	const clockSyncRef = ref<ClockSyncClientState>(mockState.clockSyncValue);
	const leaderRef = ref<boolean>(mockState.isLeaderValue);

	mockState.setClockSync.mockImplementation((next) => {
		mockState.clockSyncValue = next;
		clockSyncRef.value = next;
	});
	mockState.setLeader.mockImplementation((next) => {
		mockState.isLeaderValue = next;
		leaderRef.value = next;
	});

	return {
		clockSyncState: readonly(clockSyncRef),
		isAudioLeader: readonly(leaderRef),
		setAudioEligible: (eligible: boolean) => {
			mockState.setAudioEligible(eligible);
		},
		getEstimatedServerNowMs: (localNowMs = mockState.localNowMs) => {
			const sync = clockSyncRef.value;
			if (!sync.isSynced || sync.offsetMs === null) {
				return null;
			}
			return localNowMs + sync.offsetMs;
		},
		serverTimeToLocalMs: (serverMs: number) => {
			const sync = clockSyncRef.value;
			if (!sync.isSynced || sync.offsetMs === null) {
				return null;
			}
			return serverMs - sync.offsetMs;
		},
	};
});

function makeFakeScheduler(unlocked = true) {
	let pending = false;
	const unlock = vi.fn(() => Promise.resolve(unlocked));
	const isUnlocked = vi.fn(() => unlocked);
	const scheduleStageCues = vi.fn(() => {
		pending = true;
		return true;
	});
	const playStartToneNow = vi.fn(() => true);
	const cancelScheduled = vi.fn(() => {
		pending = false;
	});
	const hasPendingStartTone = vi.fn(() => pending);
	const clearPendingStartTone = vi.fn(() => {
		pending = false;
	});
	const dispose = vi.fn();

	const scheduler: RaceAudioScheduler = {
		unlock,
		isUnlocked,
		scheduleStageCues,
		playStartToneNow,
		cancelScheduled,
		hasPendingStartTone,
		clearPendingStartTone,
		dispose,
	};
	return {
		scheduler,
		scheduleStageCues,
		playStartToneNow,
		cancelScheduled,
		clearPendingStartTone,
	};
}

describe("useRaceStore", () => {
	beforeEach(() => {
		setActivePinia(createPinia());
		mockState.localNowMs = 1_000;
		mockState.setClockSync(UNSYNCED);
		mockState.setLeader(false);
		mockState.setAudioEligible.mockClear();
	});

	it("pre-schedules audio on EVENT_RACE_STAGE when synced + leader and avoids double-play on start", () => {
		const store = useRaceStore();
		const {
			scheduler,
			scheduleStageCues,
			playStartToneNow,
			clearPendingStartTone,
		} = makeFakeScheduler(true);
		store.setAudioSchedulerForTest(scheduler);

		mockState.setClockSync({
			isSynced: true,
			offsetMs: 5_000,
			rttMs: 10,
			minRttMs: 10,
			jitterMs: 1,
			sampleCount: 4,
		});
		mockState.setLeader(true);

		store.applyRaceStage(
			create(RaceStageDataSchema, {
				stageStartMs: 6_000,
				targetStartMs: 9_000,
				stageTimeSec: 3,
				randomStageDelayMs: 0,
			}),
		);

		expect(store.phase).toBe(RacePhase.STAGING);
		expect(scheduleStageCues).toHaveBeenCalledTimes(1);
		expect(scheduleStageCues).toHaveBeenCalledWith(
			{
				stageStartMs: 6_000,
				targetStartMs: 9_000,
				stageTimeSec: 3,
				randomStageDelayMs: 0,
			},
			6_000,
		);

		store.applyRaceStart();
		expect(store.phase).toBe(RacePhase.RACING);
		expect(clearPendingStartTone).toHaveBeenCalledTimes(1);
		expect(playStartToneNow).not.toHaveBeenCalled();
	});

	it("falls back to immediate playback on EVENT_RACE_START when clock sync has not converged", () => {
		const store = useRaceStore();
		const { scheduler, scheduleStageCues, playStartToneNow } =
			makeFakeScheduler(true);
		store.setAudioSchedulerForTest(scheduler);

		mockState.setLeader(true);

		store.applyRaceStage(
			create(RaceStageDataSchema, {
				stageStartMs: 6_000,
				targetStartMs: 9_000,
				stageTimeSec: 3,
				randomStageDelayMs: 0,
			}),
		);
		expect(scheduleStageCues).not.toHaveBeenCalled();

		store.applyRaceStart();
		expect(store.phase).toBe(RacePhase.RACING);
		expect(playStartToneNow).toHaveBeenCalledTimes(1);
	});

	it("cancels scheduled audio and resets to READY when EVENT_RACE_STOP arrives during staging", () => {
		const store = useRaceStore();
		const { scheduler, cancelScheduled } = makeFakeScheduler(true);
		store.setAudioSchedulerForTest(scheduler);

		mockState.setClockSync({
			isSynced: true,
			offsetMs: 5_000,
			rttMs: 10,
			minRttMs: 10,
			jitterMs: 1,
			sampleCount: 4,
		});
		mockState.setLeader(true);

		store.applyRaceStage(
			create(RaceStageDataSchema, {
				stageStartMs: 6_000,
				targetStartMs: 9_000,
				stageTimeSec: 3,
				randomStageDelayMs: 0,
			}),
		);
		store.applyRaceStop();

		expect(store.phase).toBe(RacePhase.READY);
		expect(store.staging).toBeNull();
		expect(cancelScheduled).toHaveBeenCalled();
		expect(scheduler.hasPendingStartTone()).toBe(false);
	});

	it("skips playback on non-leader tabs and cancels when muted", () => {
		const store = useRaceStore();
		const { scheduler, scheduleStageCues, playStartToneNow, cancelScheduled } =
			makeFakeScheduler(true);
		store.setAudioSchedulerForTest(scheduler);

		mockState.setClockSync({
			isSynced: true,
			offsetMs: 5_000,
			rttMs: 10,
			minRttMs: 10,
			jitterMs: 1,
			sampleCount: 4,
		});
		mockState.setLeader(false);

		store.applyRaceStage(
			create(RaceStageDataSchema, {
				stageStartMs: 6_000,
				targetStartMs: 9_000,
				stageTimeSec: 3,
				randomStageDelayMs: 0,
			}),
		);
		expect(scheduleStageCues).not.toHaveBeenCalled();

		store.applyRaceStart();
		expect(playStartToneNow).not.toHaveBeenCalled();

		store.setMuted(true);
		expect(mockState.setAudioEligible).toHaveBeenLastCalledWith(false);
		expect(cancelScheduled).toHaveBeenCalled();
	});
});
