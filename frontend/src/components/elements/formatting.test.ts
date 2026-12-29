import { create } from "@bufbuild/protobuf";
import { TimestampSchema } from "@bufbuild/protobuf/wkt";
import { describe, expect, it } from "vitest";
import {
	formatLocalDatetime,
	formatUtcDate,
	formatUtcTime,
	parseLocalDatetime,
	parseUtcDate,
	parseUtcTime,
	timestampToMs,
	type TimestampInput,
} from "./formatting";

describe("elements formatting helpers", () => {
	describe("timestampToMs", () => {
		it.each([null, undefined])("returns undefined for %s", (ts) => {
			expect(timestampToMs(ts)).toBeUndefined();
		});

		it.each<{ label: string; input: TimestampInput; expected: number }>([
			{
				label: "omitted seconds and nanos default to 0",
				input: {},
				expected: 0,
			},
			{
				label: "sub-millisecond nanos (< 1_000_000) truncate to 0ms",
				input: { seconds: 10n, nanos: 999_999 },
				expected: 10_000,
			},
			{
				label: "exact millisecond boundary (1_000_000 nanos === 1ms)",
				input: { seconds: 10n, nanos: 1_000_000 },
				expected: 10_001,
			},
			{
				label: "high nanos truncate toward zero",
				input: { seconds: 1_700_000_000n, nanos: 123_999_999 },
				expected: 1_700_000_000_123,
			},
			{
				label: "pre-1970 negative seconds with positive nanos",
				input: { seconds: -1n, nanos: 500_000_000 },
				expected: -500,
			},
			{
				label: "negative seconds and negative nanos truncate toward zero",
				input: { seconds: -1n, nanos: -1_500_000 },
				expected: -1_001,
			},
		])("converts $label", ({ input, expected }) => {
			expect(timestampToMs(input)).toBe(expected);
		});

		it("accepts decoded protobuf Timestamp messages", () => {
			const ts = create(TimestampSchema, {
				seconds: 3661n,
				nanos: 500_000_000,
			});
			expect(timestampToMs(ts)).toBe(3_661_500);
		});

		it.each<{ label: string; input: TimestampInput }>([
			{ label: "overflowing bigint seconds", input: { seconds: 10n ** 400n } },
			{
				label: "positive infinity nanos",
				input: { seconds: 10n, nanos: Number.POSITIVE_INFINITY },
			},
			{
				label: "NaN nanos",
				input: { seconds: 10n, nanos: Number.NaN },
			},
		])("returns undefined for non-finite $label", ({ input }) => {
			expect(timestampToMs(input)).toBeUndefined();
		});
	});

	describe("formatUtcDate", () => {
		it.each([null, undefined])("returns empty string for %s", (ts) => {
			expect(formatUtcDate(ts)).toBe("");
		});

		it.each<{ label: string; seconds: bigint; expected: string }>([
			{
				label: "Unix epoch 0",
				seconds: 0n,
				expected: "1970-01-01",
			},
			{
				label: "single-digit month and day padding",
				seconds: BigInt(Math.trunc(Date.UTC(2026, 6, 4) / 1000)),
				expected: "2026-07-04",
			},
			{
				label: "pre-1970 date",
				seconds: BigInt(Math.trunc(Date.UTC(1969, 11, 31) / 1000)),
				expected: "1969-12-31",
			},
			{
				label: "year below 1000 zero-padded to 4 digits",
				seconds: BigInt(Math.trunc(Date.UTC(950, 0, 5) / 1000)),
				expected: "0950-01-05",
			},
		])("formats $label without timezone shift", ({ seconds, expected }) => {
			expect(formatUtcDate({ seconds })).toBe(expected);
		});

		it("returns empty string for out-of-range Date timestamps", () => {
			expect(formatUtcDate({ seconds: 10n ** 15n })).toBe("");
		});
	});

	describe("formatUtcTime", () => {
		it.each([null, undefined])("returns empty string for %s", (ts) => {
			expect(formatUtcTime(ts)).toBe("");
		});

		it.each<{ label: string; seconds: bigint; expected: string }>([
			{ label: "midnight (0s)", seconds: 0n, expected: "00:00:00" },
			{
				label: "single-digit hours, minutes, and seconds",
				seconds: BigInt(9 * 3600 + 5 * 60 + 7),
				expected: "09:05:07",
			},
			{
				label: "end of day (23:59:59)",
				seconds: BigInt(23 * 3600 + 59 * 60 + 59),
				expected: "23:59:59",
			},
		])("formats $label as HH:MM:SS", ({ seconds, expected }) => {
			expect(formatUtcTime({ seconds })).toBe(expected);
		});

		it("returns empty string for out-of-range Date timestamps", () => {
			expect(formatUtcTime({ seconds: 10n ** 15n })).toBe("");
		});
	});

	describe("formatLocalDatetime", () => {
		it.each([null, undefined])("returns empty string for %s", (ts) => {
			expect(formatLocalDatetime(ts)).toBe("");
		});

		it("formats a local timestamp as YYYY-MM-DDTHH:MM", () => {
			const localDate = new Date(2026, 2, 9, 8, 5, 42);
			const seconds = BigInt(Math.trunc(localDate.getTime() / 1000));
			expect(formatLocalDatetime({ seconds })).toBe("2026-03-09T08:05");
		});

		it("returns empty string for out-of-range Date timestamps", () => {
			expect(formatLocalDatetime({ seconds: 10n ** 15n })).toBe("");
		});
	});

	describe("parseUtcDate", () => {
		it("parses valid YYYY-MM-DD dates into UTC midnight timestamps", () => {
			const ts = parseUtcDate("2026-07-04");
			expect(ts?.seconds).toBe(BigInt(Math.trunc(Date.UTC(2026, 6, 4) / 1000)));
			expect(ts?.nanos).toBe(0);
		});

		it.each(["", "2026-02-31", "2026-13-01", "not-a-date"])(
			"returns undefined for invalid date %j",
			(raw) => {
				expect(parseUtcDate(raw)).toBeUndefined();
			},
		);
	});

	describe("parseUtcTime", () => {
		it("parses HH:MM and HH:MM:SS into seconds-since-midnight timestamps", () => {
			expect(parseUtcTime("09:05")?.seconds).toBe(BigInt(9 * 3600 + 5 * 60));
			expect(parseUtcTime("09:05:07")?.seconds).toBe(
				BigInt(9 * 3600 + 5 * 60 + 7),
			);
		});

		it.each(["", "24:00:00", "12:60:00", "12:00:60", "abc"])(
			"returns undefined for invalid time %j",
			(raw) => {
				expect(parseUtcTime(raw)).toBeUndefined();
			},
		);
	});

	describe("parseLocalDatetime", () => {
		it("parses YYYY-MM-DDTHH:MM and round-trips through formatLocalDatetime", () => {
			const ts = parseLocalDatetime("2026-03-09T08:05");
			expect(ts).toBeDefined();
			expect(formatLocalDatetime(ts)).toBe("2026-03-09T08:05");
		});

		it.each(["", "2026-02-30T10:00", "2026-03-09T25:00", "bad"])(
			"returns undefined for invalid datetime %j",
			(raw) => {
				expect(parseLocalDatetime(raw)).toBeUndefined();
			},
		);
	});
});
