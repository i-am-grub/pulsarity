import type { google } from "@/protobuf/pulsarity_pb";

function pad2(value: number): string {
	return String(value).padStart(2, "0");
}

function pad4(value: number): string {
	return String(value).padStart(4, "0");
}

function toValidDate(
	ts: google.protobuf.Timestamp.$Properties | null | undefined,
): Date | undefined {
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
	ts: google.protobuf.Timestamp.$Properties | null | undefined,
): number | undefined {
	if (ts === null || ts === undefined) {
		return undefined;
	}
	const seconds = Number(ts.seconds ?? 0);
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
export function formatUtcDate(
	ts: google.protobuf.Timestamp.$Properties | null | undefined,
): string {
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
export function formatUtcTime(
	ts: google.protobuf.Timestamp.$Properties | null | undefined,
): string {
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
	ts: google.protobuf.Timestamp.$Properties | null | undefined,
): string {
	const date = toValidDate(ts);
	if (!date) {
		return "";
	}
	return `${pad4(date.getFullYear())}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}T${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}
