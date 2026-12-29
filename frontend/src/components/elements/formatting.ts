import { create } from "@bufbuild/protobuf";
import { type Timestamp, TimestampSchema } from "@bufbuild/protobuf/wkt";

/**
 * Timestamp-like shape accepted by formatting helpers.
 */
export type TimestampInput = Partial<Pick<Timestamp, "seconds" | "nanos">>;

function pad2(value: number): string {
	return String(value).padStart(2, "0");
}

function pad4(value: number): string {
	return String(value).padStart(4, "0");
}

function toValidDate(ts: TimestampInput | null | undefined): Date | undefined {
	const ms = timestampToMs(ts);
	if (ms === undefined) {
		return undefined;
	}
	const date = new Date(ms);
	return Number.isNaN(date.getTime()) ? undefined : date;
}

/**
 * Converts a Protocol Buffer Timestamp to epoch milliseconds.
 *
 * Returns `undefined` when the timestamp is absent or non-finite.
 */
export function timestampToMs(
	ts: TimestampInput | null | undefined,
): number | undefined {
	if (ts === null || ts === undefined) {
		return undefined;
	}
	const seconds = Number(ts.seconds ?? 0n);
	const nanos = ts.nanos ?? 0;
	if (!Number.isFinite(seconds) || !Number.isFinite(nanos)) {
		return undefined;
	}
	return seconds * 1000 + Math.trunc(nanos / 1_000_000);
}

/**
 * Formats a UTC-midnight Protocol Buffer Timestamp as an HTML `date` value
 * (`YYYY-MM-DD`), or `""` when unset or out of range.
 */
export function formatUtcDate(ts: TimestampInput | null | undefined): string {
	const date = toValidDate(ts);
	if (!date) {
		return "";
	}
	return `${pad4(date.getUTCFullYear())}-${pad2(date.getUTCMonth() + 1)}-${pad2(date.getUTCDate())}`;
}

/**
 * Formats a UTC seconds-since-midnight Protocol Buffer Timestamp as an HTML
 * `time` value (`HH:MM:SS`), or `""` when unset or out of range.
 */
export function formatUtcTime(ts: TimestampInput | null | undefined): string {
	const date = toValidDate(ts);
	if (!date) {
		return "";
	}
	return `${pad2(date.getUTCHours())}:${pad2(date.getUTCMinutes())}:${pad2(date.getUTCSeconds())}`;
}

/**
 * Formats a Protocol Buffer Timestamp in the user's local timezone as an HTML
 * `datetime-local` value (`YYYY-MM-DDTHH:MM`), or `""` when unset or out of
 * range.
 */
export function formatLocalDatetime(
	ts: TimestampInput | null | undefined,
): string {
	const date = toValidDate(ts);
	if (!date) {
		return "";
	}
	return `${pad4(date.getFullYear())}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}T${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}

/**
 * Parses an HTML `date` value (`YYYY-MM-DD`) into a UTC-midnight Protocol
 * Buffer Timestamp, or `undefined` when empty or invalid.
 */
export function parseUtcDate(value: string): Timestamp | undefined {
	const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim());
	if (!match) {
		return undefined;
	}
	const year = Number(match[1]);
	const month = Number(match[2]);
	const day = Number(match[3]);
	const ms = Date.UTC(year, month - 1, day);
	const date = new Date(ms);
	if (
		Number.isNaN(date.getTime()) ||
		date.getUTCFullYear() !== year ||
		date.getUTCMonth() !== month - 1 ||
		date.getUTCDate() !== day
	) {
		return undefined;
	}
	return create(TimestampSchema, {
		seconds: BigInt(Math.trunc(ms / 1000)),
		nanos: 0,
	});
}

/**
 * Parses an HTML `time` value (`HH:MM` or `HH:MM:SS`) into a UTC
 * seconds-since-midnight Protocol Buffer Timestamp, or `undefined` when empty
 * or invalid.
 */
export function parseUtcTime(value: string): Timestamp | undefined {
	const match = /^(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(value.trim());
	if (!match) {
		return undefined;
	}
	const hour = Number(match[1]);
	const minute = Number(match[2]);
	const second = match[3] !== undefined ? Number(match[3]) : 0;
	if (hour > 23 || minute > 59 || second > 59) {
		return undefined;
	}
	const totalSeconds = hour * 3600 + minute * 60 + second;
	return create(TimestampSchema, {
		seconds: BigInt(totalSeconds),
		nanos: 0,
	});
}

/**
 * Parses an HTML `datetime-local` value (`YYYY-MM-DDTHH:MM` or
 * `YYYY-MM-DDTHH:MM:SS`) in the user's local timezone into a Protocol Buffer
 * Timestamp, or `undefined` when empty or invalid.
 */
export function parseLocalDatetime(value: string): Timestamp | undefined {
	const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(
		value.trim(),
	);
	if (!match) {
		return undefined;
	}
	const year = Number(match[1]);
	const month = Number(match[2]);
	const day = Number(match[3]);
	const hour = Number(match[4]);
	const minute = Number(match[5]);
	const second = match[6] !== undefined ? Number(match[6]) : 0;
	if (hour > 23 || minute > 59 || second > 59) {
		return undefined;
	}
	const date = new Date(year, month - 1, day, hour, minute, second, 0);
	if (
		Number.isNaN(date.getTime()) ||
		date.getFullYear() !== year ||
		date.getMonth() !== month - 1 ||
		date.getDate() !== day ||
		date.getHours() !== hour ||
		date.getMinutes() !== minute ||
		date.getSeconds() !== second
	) {
		return undefined;
	}
	return create(TimestampSchema, {
		seconds: BigInt(Math.floor(date.getTime() / 1000)),
		nanos: 0,
	});
}
