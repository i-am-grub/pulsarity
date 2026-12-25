import { describe, expect, it } from "vitest";
import { google } from "@/protobuf/pulsarity_pb";
import {
	formatLocalDatetime,
	formatUtcDate,
	formatUtcTime,
	timestampToMs,
} from "./formatting";

describe("elements formatting helpers", () => {
	describe("timestampToMs", () => {
		it.each([null, undefined])("returns undefined for %s", (ts) => {
			expect(timestampToMs(ts)).toBeUndefined();
		});

		it("converts seconds and truncates nanos to milliseconds", () => {
			expect(
				timestampToMs({ seconds: 1_700_000_000, nanos: 123_999_999 }),
			).toBe(1_700_000_000_123);
		});

		it("defaults omitted seconds and nanos to 0", () => {
			expect(timestampToMs({})).toBe(0);
		});

		it("accepts decoded protobuf Timestamp messages", () => {
			const ts = google.protobuf.Timestamp.create({
				seconds: 3661,
				nanos: 500_000_000,
			});
			expect(timestampToMs(ts)).toBe(3_661_500);
		});

		it("returns undefined for non-finite values", () => {
			expect(timestampToMs({ seconds: Number.NaN })).toBeUndefined();
			expect(
				timestampToMs({ seconds: 10, nanos: Number.POSITIVE_INFINITY }),
			).toBeUndefined();
		});
	});

	describe("formatUtcDate", () => {
		it.each([null, undefined])("returns empty string for %s", (ts) => {
			expect(formatUtcDate(ts)).toBe("");
		});

		it("formats UTC midnight without shifting across local timezones", () => {
			// 2026-07-04T00:00:00Z
			const seconds = Math.trunc(Date.UTC(2026, 6, 4) / 1000);
			expect(formatUtcDate({ seconds })).toBe("2026-07-04");
		});

		it("formats Unix epoch 0 when explicitly provided", () => {
			expect(formatUtcDate({ seconds: 0 })).toBe("1970-01-01");
		});

		it("returns empty string for out-of-range Date timestamps", () => {
			expect(formatUtcDate({ seconds: 1e15 })).toBe("");
		});
	});

	describe("formatUtcTime", () => {
		it.each([null, undefined])("returns empty string for %s", (ts) => {
			expect(formatUtcTime(ts)).toBe("");
		});

		it("formats UTC seconds-since-midnight as HH:MM:SS", () => {
			// 09:05:07
			const seconds = 9 * 3600 + 5 * 60 + 7;
			expect(formatUtcTime({ seconds })).toBe("09:05:07");
		});

		it("formats midnight (0 seconds) as 00:00:00", () => {
			expect(formatUtcTime({ seconds: 0 })).toBe("00:00:00");
		});

		it("formats 23:59:59 correctly", () => {
			const seconds = 23 * 3600 + 59 * 60 + 59;
			expect(formatUtcTime({ seconds })).toBe("23:59:59");
		});

		it("returns empty string for out-of-range Date timestamps", () => {
			expect(formatUtcTime({ seconds: 1e15 })).toBe("");
		});
	});

	describe("formatLocalDatetime", () => {
		it.each([null, undefined])("returns empty string for %s", (ts) => {
			expect(formatLocalDatetime(ts)).toBe("");
		});

		it("formats a local timestamp as YYYY-MM-DDTHH:MM", () => {
			const localDate = new Date(2026, 2, 9, 8, 5, 42);
			const seconds = Math.trunc(localDate.getTime() / 1000);
			expect(formatLocalDatetime({ seconds })).toBe("2026-03-09T08:05");
		});

		it("returns empty string for out-of-range Date timestamps", () => {
			expect(formatLocalDatetime({ seconds: 1e15 })).toBe("");
		});
	});
});
