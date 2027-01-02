import { defineStore } from "pinia";
import { readonly, shallowRef, watch } from "vue";
import {
	clockSyncState,
	getEstimatedServerNowMs,
	isAudioLeader,
	serverTimeToLocalMs,
	setAudioEligible,
} from "@/api/ws";
import {
	createRaceAudioScheduler,
	type RaceAudioScheduler,
	type RaceStageTiming,
} from "@/audio/raceAudio";
import type { RaceStageData } from "@/protobuf/websocket_pb";

export const RacePhase = {
	READY: "ready",
	SCHEDULED: "scheduled",
	STAGING: "staging",
	RACING: "racing",
	OVERTIME: "overtime",
	PAUSED: "paused",
	STOPPED: "stopped",
} as const;

export type RacePhaseType = (typeof RacePhase)[keyof typeof RacePhase];

function normalizeRaceStageTiming(data: RaceStageData): RaceStageTiming {
	return {
		stageStartMs: data.stageStartMs,
		targetStartMs: data.targetStartMs,
		stageTimeSec: data.stageTimeSec,
		randomStageDelayMs: data.randomStageDelayMs,
	};
}

export const useRaceStore = defineStore("race", () => {
	const phase = shallowRef<RacePhaseType>(RacePhase.READY);
	const staging = shallowRef<RaceStageTiming | null>(null);
	const stagingReceivedLocalMs = shallowRef<number | null>(null);
	const raceStartLocalMs = shallowRef<number | null>(null);
	const audioMuted = shallowRef<boolean>(false);
	const audioUnlocked = shallowRef<boolean>(false);

	let scheduler: RaceAudioScheduler = createRaceAudioScheduler();
	let unlockListenersAttached = false;

	function syncAudioEligibility(): void {
		setAudioEligible(audioUnlocked.value && !audioMuted.value);
	}

	function scheduleCurrentStagingAudio(): void {
		const currentStaging = staging.value;
		if (
			phase.value !== RacePhase.STAGING ||
			currentStaging === null ||
			!clockSyncState.value.isSynced ||
			!isAudioLeader.value ||
			audioMuted.value ||
			!audioUnlocked.value
		) {
			return;
		}
		const serverNowMs = getEstimatedServerNowMs();
		if (serverNowMs === null) {
			return;
		}
		scheduler.scheduleStageCues(currentStaging, serverNowMs);
	}

	watch([isAudioLeader, audioMuted], ([leader, muted]) => {
		if (!leader || muted) {
			scheduler.cancelScheduled();
			return;
		}
		if (
			phase.value === RacePhase.STAGING &&
			staging.value !== null &&
			!scheduler.hasPendingStartTone()
		) {
			scheduleCurrentStagingAudio();
		}
	});

	async function unlockAudio(): Promise<boolean> {
		const unlocked = await scheduler.unlock();
		audioUnlocked.value = unlocked;
		syncAudioEligibility();
		if (unlocked) {
			disposeAudioUnlock();
		}
		return unlocked;
	}

	function handleUserGesture(): void {
		void unlockAudio();
	}

	function initAudioUnlock(): void {
		if (unlockListenersAttached || audioUnlocked.value) {
			return;
		}
		unlockListenersAttached = true;
		window.addEventListener("pointerdown", handleUserGesture, {
			capture: true,
			passive: true,
		});
		window.addEventListener("keydown", handleUserGesture, {
			capture: true,
			passive: true,
		});
	}

	function disposeAudioUnlock(): void {
		if (!unlockListenersAttached) {
			return;
		}
		unlockListenersAttached = false;
		window.removeEventListener("pointerdown", handleUserGesture, {
			capture: true,
		});
		window.removeEventListener("keydown", handleUserGesture, {
			capture: true,
		});
	}

	function setMuted(muted: boolean): void {
		audioMuted.value = muted;
		if (muted) {
			scheduler.cancelScheduled();
		}
		syncAudioEligibility();
	}

	function toggleMute(): void {
		const nextMuted = !audioMuted.value;
		setMuted(nextMuted);
		if (!nextMuted && !audioUnlocked.value) {
			void unlockAudio();
		}
	}

	function applyRaceSchedule(): void {
		scheduler.cancelScheduled();
		staging.value = null;
		stagingReceivedLocalMs.value = null;
		raceStartLocalMs.value = null;
		phase.value = RacePhase.SCHEDULED;
	}

	function applyRaceStage(data: RaceStageData | null): void {
		scheduler.cancelScheduled();
		phase.value = RacePhase.STAGING;
		stagingReceivedLocalMs.value = performance.now();
		raceStartLocalMs.value = null;

		if (data === null) {
			staging.value = null;
			return;
		}

		staging.value = normalizeRaceStageTiming(data);
		scheduleCurrentStagingAudio();
	}

	function applyRaceStart(): void {
		const currentStaging = staging.value;
		const mappedStart =
			currentStaging !== null
				? serverTimeToLocalMs(currentStaging.targetStartMs)
				: null;

		phase.value = RacePhase.RACING;
		raceStartLocalMs.value = mappedStart ?? performance.now();
		staging.value = null;
		stagingReceivedLocalMs.value = null;

		if (scheduler.hasPendingStartTone()) {
			scheduler.clearPendingStartTone();
			return;
		}

		if (isAudioLeader.value && !audioMuted.value && audioUnlocked.value) {
			scheduler.playStartToneNow();
		}
	}

	function applyRaceFinish(): void {
		phase.value = RacePhase.OVERTIME;
	}

	function applyRacePause(): void {
		phase.value = RacePhase.PAUSED;
	}

	function applyRaceResume(): void {
		phase.value = RacePhase.RACING;
	}

	function applyRaceStop(): void {
		scheduler.cancelScheduled();
		const wasPreparation =
			phase.value === RacePhase.SCHEDULED || phase.value === RacePhase.STAGING;
		staging.value = null;
		stagingReceivedLocalMs.value = null;
		phase.value = wasPreparation ? RacePhase.READY : RacePhase.STOPPED;
	}

	function setAudioSchedulerForTest(nextScheduler: RaceAudioScheduler): void {
		scheduler.dispose();
		scheduler = nextScheduler;
		audioUnlocked.value = scheduler.isUnlocked();
		syncAudioEligibility();
	}

	function clear(): void {
		scheduler.cancelScheduled();
		phase.value = RacePhase.READY;
		staging.value = null;
		stagingReceivedLocalMs.value = null;
		raceStartLocalMs.value = null;
	}

	return {
		phase: readonly(phase),
		staging: readonly(staging),
		stagingReceivedLocalMs: readonly(stagingReceivedLocalMs),
		raceStartLocalMs: readonly(raceStartLocalMs),
		audioMuted: readonly(audioMuted),
		audioUnlocked: readonly(audioUnlocked),
		clockSync: clockSyncState,
		isAudioLeader,
		initAudioUnlock,
		disposeAudioUnlock,
		unlockAudio,
		setMuted,
		toggleMute,
		applyRaceSchedule,
		applyRaceStage,
		applyRaceStart,
		applyRaceFinish,
		applyRacePause,
		applyRaceResume,
		applyRaceStop,
		setAudioSchedulerForTest,
		clear,
	};
});
