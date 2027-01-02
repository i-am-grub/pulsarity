import { create } from "@bufbuild/protobuf";
import { mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { nextTick } from "vue";
import { createI18n } from "vue-i18n";
import { RaceStageDataSchema } from "@/protobuf/websocket_pb";
import { useRaceStore } from "@/stores/race";
import { computeDisplayedClockMs, formatClockMs } from "./raceClock";
import RaceClock from "./RaceClock.vue";

function makeI18n() {
	return createI18n({
		legacy: false,
		locale: "en-us",
		messages: {
			"en-us": {
				messages: {
					audio_mute: "Mute audio",
					audio_unmute: "Unmute audio",
					race_clock: "Race clock",
				},
			},
		},
	});
}

describe("formatClockMs", () => {
	it("formats countdown with ceiling and elapsed with floor", () => {
		expect(formatClockMs(2_100, "countdown")).toBe("00:03");
		expect(formatClockMs(2_000, "countdown")).toBe("00:02");
		expect(formatClockMs(2_999, "elapsed")).toBe("00:02");
		expect(formatClockMs(65_000, "elapsed")).toBe("01:05");
		expect(formatClockMs(-500, "countdown")).toBe("00:00");
	});
});

describe("computeDisplayedClockMs", () => {
	it("holds at 0 during random delay window without leaking targetStartMs", () => {
		// stageStartMs=10_000, stageTimeSec=3 -> deterministic end at 13_000, targetStartMs=15_000
		expect(
			computeDisplayedClockMs({
				phase: "staging",
				staging: {
					stageStartMs: 10_000,
					targetStartMs: 15_000,
					stageTimeSec: 3,
					randomStageDelayMs: 2_000,
				},
				stagingReceivedLocalMs: 1_000,
				raceStartLocalMs: null,
				estimatedServerNowMs: 13_500,
				localNowMs: 4_500,
			}),
		).toBe(0);
	});

	it("uses local arrival fallback when clock sync is unavailable", () => {
		expect(
			computeDisplayedClockMs({
				phase: "staging",
				staging: {
					stageStartMs: 10_000,
					targetStartMs: 13_000,
					stageTimeSec: 3,
					randomStageDelayMs: 0,
				},
				stagingReceivedLocalMs: 1_000,
				raceStartLocalMs: null,
				estimatedServerNowMs: null,
				localNowMs: 2_200,
			}),
		).toBe(1_800);
	});
});

describe("RaceClock.vue", () => {
	let wrapper: VueWrapper | undefined;

	beforeEach(() => {
		vi.useFakeTimers();
	});

	afterEach(() => {
		wrapper?.unmount();
		wrapper = undefined;
		vi.useRealTimers();
	});

	it("renders countdown during staging, resets on stop, and toggles accessible mute button", async () => {
		const pinia = createPinia();
		setActivePinia(pinia);

		wrapper = mount(RaceClock, {
			global: {
				plugins: [pinia, makeI18n()],
			},
		});

		const timer = wrapper.get('[role="timer"]');
		expect(timer.text()).toBe("00:00");

		const raceStore = useRaceStore();
		raceStore.applyRaceStage(
			create(RaceStageDataSchema, {
				stageStartMs: 10_000,
				targetStartMs: 14_000,
				stageTimeSec: 4,
				randomStageDelayMs: 0,
			}),
		);
		await nextTick();
		expect(timer.text()).toBe("00:04");

		raceStore.applyRaceStop();
		await nextTick();
		expect(timer.text()).toBe("00:00");

		const muteBtn = wrapper.get('button[type="button"]');
		expect(muteBtn.attributes("aria-pressed")).toBe("false");
		expect(muteBtn.text()).toBe("Mute audio");

		await muteBtn.trigger("click");
		expect(muteBtn.attributes("aria-pressed")).toBe("true");
		expect(muteBtn.text()).toBe("Unmute audio");
	});
});
