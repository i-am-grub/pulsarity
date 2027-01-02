<!-- Admin/RD base view -->

<script setup lang="ts">
	import { computed, onScopeDispose, shallowRef, watch } from "vue";
	import { useI18n } from "vue-i18n";
	import { getEstimatedServerNowMs } from "@/api/ws";
	import { RacePhase, useRaceStore } from "@/stores/race";
	import { computeDisplayedClockMs, formatClockMs } from "./raceClock";

	const raceStore = useRaceStore();
	const { t } = useI18n();

	const localNowMs = shallowRef(performance.now());
	const serverNowMs = shallowRef<number | null>(getEstimatedServerNowMs());
	let rafId: number | null = null;

	const isRunning = computed(
		() =>
			raceStore.phase === RacePhase.STAGING ||
			raceStore.phase === RacePhase.RACING ||
			raceStore.phase === RacePhase.OVERTIME,
	);

	function refreshClockSample(): void {
		const now = performance.now();
		localNowMs.value = now;
		serverNowMs.value = getEstimatedServerNowMs(now);
	}

	function stopLoop(): void {
		if (rafId !== null) {
			cancelAnimationFrame(rafId);
			rafId = null;
		}
	}

	function tick(): void {
		refreshClockSample();
		if (isRunning.value) {
			rafId = requestAnimationFrame(tick);
		} else {
			rafId = null;
		}
	}

	watch(
		isRunning,
		(running) => {
			refreshClockSample();
			stopLoop();
			if (running) {
				rafId = requestAnimationFrame(tick);
			}
		},
		{ immediate: true },
	);

	onScopeDispose(stopLoop);

	const formattedClock = computed(() => {
		const mode =
			raceStore.phase === RacePhase.STAGING ? "countdown" : "elapsed";
		const ms = computeDisplayedClockMs({
			phase: raceStore.phase,
			staging: raceStore.staging,
			stagingReceivedLocalMs: raceStore.stagingReceivedLocalMs,
			raceStartLocalMs: raceStore.raceStartLocalMs,
			estimatedServerNowMs: serverNowMs.value,
			localNowMs: localNowMs.value,
		});
		return formatClockMs(ms, mode);
	});

	const muteLabel = computed(() =>
		raceStore.audioMuted
			? t("messages.audio_unmute")
			: t("messages.audio_mute"),
	);
</script>

<template>
	<div class="race-clock-container">
		<div class="race-clock" role="timer" :aria-label="t('messages.race_clock')">
			{{ formattedClock }}
		</div>
		<button
			type="button"
			class="race-clock-mute"
			:aria-pressed="raceStore.audioMuted"
			:aria-label="muteLabel"
			@click="raceStore.toggleMute()"
		>
			{{ muteLabel }}
		</button>
	</div>
</template>

<style scoped>
	.race-clock-container {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 0.75rem;
	}

	.race-clock {
		text-align: center;
		font-weight: 700;
		font-variant-numeric: tabular-nums;
	}

	.race-clock-mute {
		padding-block: 0.25rem;
		padding-inline: 0.625rem;
		border: 1px solid
			light-dark(
				hsl(var(--hue_0), var(--sat_0), 75%),
				hsl(var(--hue_0), var(--sat_0), 35%)
			);
		border-radius: 0.25rem;
		background: transparent;
		color: inherit;
		cursor: pointer;
	}

	.race-clock-mute:focus-visible {
		outline: 2px solid
			light-dark(
				hsl(var(--hue_1), var(--sat_1), 35%),
				hsl(var(--hue_1), var(--sat_1), 65%)
			);
		outline-offset: 2px;
	}
</style>
