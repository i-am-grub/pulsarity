import { describe, expect, it } from "vitest";
import {
	assertNever,
	resolveEffectiveMode,
	toOwnedUint8Array,
	WebSocketMode,
	type WebSocketModeType,
} from "./types";

describe("resolveEffectiveMode", () => {
	it.each<{
		label: string;
		modes: readonly WebSocketModeType[];
		expected: WebSocketModeType;
	}>([
		{ label: "empty iterable", modes: [], expected: WebSocketMode.OFF },
		{
			label: "single OFF mode",
			modes: [WebSocketMode.OFF],
			expected: WebSocketMode.OFF,
		},
		{
			label: "single SIMPLEX mode",
			modes: [WebSocketMode.SIMPLEX],
			expected: WebSocketMode.SIMPLEX,
		},
		{
			label: "single DUPLEX mode",
			modes: [WebSocketMode.DUPLEX],
			expected: WebSocketMode.DUPLEX,
		},
		{
			label: "only duplicate OFF modes",
			modes: [WebSocketMode.OFF, WebSocketMode.OFF],
			expected: WebSocketMode.OFF,
		},
		{
			label: "duplicate SIMPLEX modes",
			modes: [WebSocketMode.SIMPLEX, WebSocketMode.SIMPLEX],
			expected: WebSocketMode.SIMPLEX,
		},
		{
			label: "duplicate DUPLEX modes",
			modes: [WebSocketMode.DUPLEX, WebSocketMode.DUPLEX],
			expected: WebSocketMode.DUPLEX,
		},
		{
			label: "SIMPLEX mixed with OFF",
			modes: [WebSocketMode.OFF, WebSocketMode.SIMPLEX, WebSocketMode.OFF],
			expected: WebSocketMode.SIMPLEX,
		},
		{
			label: "descending order starting with DUPLEX",
			modes: [WebSocketMode.DUPLEX, WebSocketMode.SIMPLEX, WebSocketMode.OFF],
			expected: WebSocketMode.DUPLEX,
		},
		{
			label: "DUPLEX overrides SIMPLEX and OFF",
			modes: [WebSocketMode.OFF, WebSocketMode.SIMPLEX, WebSocketMode.DUPLEX],
			expected: WebSocketMode.DUPLEX,
		},
	])("returns expected mode for $label", ({ modes, expected }) => {
		expect(resolveEffectiveMode(modes)).toBe(expected);
	});

	it("accepts non-array iterables such as Set", () => {
		const modes = new Set<WebSocketModeType>([
			WebSocketMode.OFF,
			WebSocketMode.SIMPLEX,
		]);

		expect(resolveEffectiveMode(modes)).toBe(WebSocketMode.SIMPLEX);
	});

	it("short-circuits iteration once DUPLEX is encountered", () => {
		let yielded = 0;
		function* modeStream(): Generator<WebSocketModeType> {
			yielded += 1;
			yield WebSocketMode.SIMPLEX;
			yielded += 1;
			yield WebSocketMode.DUPLEX;
			yielded += 1;
			yield WebSocketMode.OFF;
		}

		expect(resolveEffectiveMode(modeStream())).toBe(WebSocketMode.DUPLEX);
		expect(yielded).toBe(2);
	});
});

describe("toOwnedUint8Array", () => {
	it("copies a subarray into an isolated ArrayBuffer of exact byteLength", () => {
		const backing = new Uint8Array([10, 20, 30, 40, 50]);
		const slice = backing.subarray(1, 4);

		const owned = toOwnedUint8Array(slice);

		expect(Array.from(owned)).toStrictEqual([20, 30, 40]);
		expect(owned.byteLength).toBe(3);
		expect(owned.buffer.byteLength).toBe(3);
		expect(owned.buffer).not.toBe(backing.buffer);

		backing[2] = 99;
		expect(owned[1]).toBe(30);

		owned[0] = 77;
		expect(backing[1]).toBe(20);
	});

	it.each([
		{ label: "empty byte array", bytes: [] },
		{ label: "single-byte array", bytes: [42] },
		{ label: "full-buffer array", bytes: [1, 2, 3, 4] },
	])("copies $label into a distinct owned buffer", ({ bytes }) => {
		const source = new Uint8Array(bytes);
		const owned = toOwnedUint8Array(source);

		expect(Array.from(owned)).toStrictEqual(bytes);
		expect(owned.byteLength).toBe(bytes.length);
		expect(owned.buffer.byteLength).toBe(bytes.length);
		expect(owned.buffer).not.toBe(source.buffer);
	});
});

describe("assertNever", () => {
	it.each([
		{ label: "string", value: "unexpected", expected: "unexpected" },
		{ label: "null", value: null, expected: "null" },
		{ label: "undefined", value: undefined, expected: "undefined" },
		{ label: "number", value: 42, expected: "42" },
		{
			label: "object",
			value: { action: "unknown" },
			expected: "[object Object]",
		},
	])(
		"throws an Error describing unexpected $label value",
		({ value, expected }) => {
			expect(() => assertNever(value as never)).toThrow(
				`Unhandled WebSocket message variant: ${expected}`,
			);
		},
	);
});
