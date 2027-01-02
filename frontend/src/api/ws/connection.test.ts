import { create, fromBinary, toBinary } from "@bufbuild/protobuf";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EventID, WebsocketEventSchema } from "@/protobuf/websocket_pb";
import {
	CLOCK_SYNC_BURST_COUNT,
	CLOCK_SYNC_BURST_INTERVAL_MS,
	CLOCK_SYNC_STEADY_INTERVAL_MS,
	type ClockSyncSnapshot,
} from "./clockSync";
import {
	computeReconnectDelayMs,
	createWebSocketConnection,
	WS_CLOSE_CODE_PERMISSIONS_REVOKED,
} from "./connection";
import {
	WebSocketConnectionState,
	WebSocketMode,
	type WebSocketStatus,
} from "./types";

class FakeWebSocket {
	static readonly CONNECTING = 0;
	static readonly OPEN = 1;
	static readonly CLOSING = 2;
	static readonly CLOSED = 3;

	static instances: FakeWebSocket[] = [];

	readonly url: string;
	binaryType: BinaryType = "blob";
	readyState: number = FakeWebSocket.CONNECTING;
	onopen: ((ev: Event) => void) | null = null;
	onmessage: ((ev: MessageEvent<unknown>) => void) | null = null;
	onclose: ((ev: CloseEvent) => void) | null = null;
	onerror: ((ev: Event) => void) | null = null;

	readonly sentPayloads: Uint8Array[] = [];
	readonly closeCalls: { code?: number; reason?: string }[] = [];

	constructor(url: string) {
		this.url = url;
		FakeWebSocket.instances.push(this);
	}

	send(data: Uint8Array): void {
		this.sentPayloads.push(data);
	}

	close(code?: number, reason?: string): void {
		this.closeCalls.push({ code, reason });
		if (
			this.readyState === FakeWebSocket.CLOSED ||
			this.readyState === FakeWebSocket.CLOSING
		) {
			return;
		}
		this.readyState = FakeWebSocket.CLOSED;
		this.onclose?.({
			code: code ?? 1005,
			reason: reason ?? "",
		} as CloseEvent);
	}

	emitOpen(): void {
		this.readyState = FakeWebSocket.OPEN;
		this.onopen?.(new Event("open"));
	}

	emitMessage(data: unknown): void {
		this.onmessage?.({ data } as MessageEvent<unknown>);
	}

	emitClose(code = 1006, reason = ""): void {
		this.readyState = FakeWebSocket.CLOSED;
		this.onclose?.({ code, reason } as CloseEvent);
	}

	emitError(): void {
		this.onerror?.(new Event("error"));
	}
}

function encodeEvent(eventId: EventID): ArrayBuffer {
	const encoded = toBinary(
		WebsocketEventSchema,
		create(WebsocketEventSchema, { eventId }),
	);
	const copy = new Uint8Array(new ArrayBuffer(encoded.byteLength));
	copy.set(encoded);
	return copy.buffer;
}

describe("computeReconnectDelayMs", () => {
	it.each([
		{ label: "attempt 0 midpoint", attempt: 0, random: 0.5, expected: 1_000 },
		{ label: "attempt 1 midpoint", attempt: 1, random: 0.5, expected: 2_000 },
		{ label: "attempt 2 midpoint", attempt: 2, random: 0.5, expected: 4_000 },
		{
			label: "just below 30s cap (attempt 4)",
			attempt: 4,
			random: 0.5,
			expected: 16_000,
		},
		{
			label: "capped at 30s (attempt 5)",
			attempt: 5,
			random: 0.5,
			expected: 30_000,
		},
		{
			label: "capped at 30s (attempt 10)",
			attempt: 10,
			random: 0.5,
			expected: 30_000,
		},
		{ label: "min jitter (-25%)", attempt: 0, random: 0, expected: 750 },
		{ label: "max jitter (+25%)", attempt: 0, random: 1, expected: 1_250 },
		{
			label: "fractional midpoint rounds to nearest integer",
			attempt: 0,
			random: 0.501,
			expected: 1_001,
		},
		{
			label: "negative attempt clamped to 0",
			attempt: -3,
			random: 0.5,
			expected: 1_000,
		},
		{
			label: "out-of-domain negative random clamped to 0ms floor",
			attempt: 0,
			random: -2,
			expected: 0,
		},
		{ label: "capped min jitter", attempt: 10, random: 0, expected: 22_500 },
		{ label: "capped max jitter", attempt: 10, random: 1, expected: 37_500 },
	])("computes $expected ms for $label", ({ attempt, random, expected }) => {
		expect(computeReconnectDelayMs(attempt, random)).toBe(expected);
	});

	it("uses Math.random() when randomValue is omitted", () => {
		const randomSpy = vi.spyOn(Math, "random").mockReturnValueOnce(0.5);

		expect(computeReconnectDelayMs(0)).toBe(1_000);
		expect(randomSpy).toHaveBeenCalledTimes(1);
	});
});

describe("createWebSocketConnection", () => {
	beforeEach(() => {
		FakeWebSocket.instances = [];
		vi.useFakeTimers();
		vi.stubGlobal("WebSocket", FakeWebSocket);
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it("opens endpoints per mode, sets arraybuffer binaryType, and deduplicates status updates", () => {
		const statuses: WebSocketStatus[] = [];
		const conn = createWebSocketConnection({
			onStatusChange: (status) => statuses.push(status),
			onEventPayload: () => undefined,
		});

		expect(conn.getStatus()).toStrictEqual({
			mode: WebSocketMode.OFF,
			connectionState: WebSocketConnectionState.DISCONNECTED,
		});

		conn.setMode(WebSocketMode.OFF);
		expect(statuses).toHaveLength(0);

		conn.setMode(WebSocketMode.SIMPLEX);
		const first = FakeWebSocket.instances[0];
		expect(first?.url).toBe("/api/ws/simplex");
		expect(first?.binaryType).toBe("arraybuffer");

		first?.emitOpen();
		conn.setMode(WebSocketMode.SIMPLEX);

		conn.setMode(WebSocketMode.DUPLEX);
		expect(first?.closeCalls).toStrictEqual([
			{ code: 1000, reason: "Closing client websocket" },
		]);
		const second = FakeWebSocket.instances[1];
		expect(second?.url).toBe("/api/ws/duplex");
		second?.emitOpen();

		conn.setMode(WebSocketMode.OFF);
		expect(second?.closeCalls).toStrictEqual([
			{ code: 1000, reason: "Closing client websocket" },
		]);

		expect(statuses).toStrictEqual([
			{
				mode: WebSocketMode.SIMPLEX,
				connectionState: WebSocketConnectionState.CONNECTING,
			},
			{
				mode: WebSocketMode.SIMPLEX,
				connectionState: WebSocketConnectionState.CONNECTED,
			},
			{
				mode: WebSocketMode.DUPLEX,
				connectionState: WebSocketConnectionState.CONNECTING,
			},
			{
				mode: WebSocketMode.DUPLEX,
				connectionState: WebSocketConnectionState.CONNECTED,
			},
			{
				mode: WebSocketMode.OFF,
				connectionState: WebSocketConnectionState.DISCONNECTED,
			},
		]);
	});

	it("ignores late events from a stale socket after mode switch", () => {
		const payloads: Uint8Array[] = [];
		const statuses: WebSocketStatus[] = [];
		const conn = createWebSocketConnection({
			onStatusChange: (status) => statuses.push(status),
			onEventPayload: (payload) => payloads.push(payload),
		});

		conn.setMode(WebSocketMode.SIMPLEX);
		const first = FakeWebSocket.instances[0];
		const staleOnOpen = first?.onopen;
		const staleOnMessage = first?.onmessage;
		const staleOnClose = first?.onclose;
		const staleOnError = first?.onerror;

		conn.setMode(WebSocketMode.DUPLEX);
		const statusCountBeforeStale = statuses.length;

		staleOnOpen?.(new Event("open"));
		staleOnMessage?.({
			data: encodeEvent(EventID.EVENT_RACE_START),
		} as MessageEvent<unknown>);
		staleOnError?.(new Event("error"));
		staleOnClose?.({ code: 1006, reason: "" } as CloseEvent);

		expect(statuses).toHaveLength(statusCountBeforeStale);
		expect(payloads).toHaveLength(0);
	});

	it("reconnects with exponential backoff, resets attempt on open, and cancels pending timer on OFF", async () => {
		vi.spyOn(Math, "random").mockReturnValue(0.5);
		const warnSpy = vi
			.spyOn(console, "warn")
			.mockImplementation(() => undefined);
		const conn = createWebSocketConnection({
			onStatusChange: () => undefined,
			onEventPayload: () => undefined,
		});

		conn.setMode(WebSocketMode.SIMPLEX);
		FakeWebSocket.instances[0]?.emitClose(1006, "dropped");

		expect(conn.getStatus().connectionState).toBe(
			WebSocketConnectionState.RECONNECTING,
		);
		expect(FakeWebSocket.instances).toHaveLength(1);

		await vi.advanceTimersByTimeAsync(999);
		expect(FakeWebSocket.instances).toHaveLength(1);
		await vi.advanceTimersByTimeAsync(1);
		expect(FakeWebSocket.instances).toHaveLength(2);

		FakeWebSocket.instances[1]?.emitClose(1006, "dropped again");
		await vi.advanceTimersByTimeAsync(1_999);
		expect(FakeWebSocket.instances).toHaveLength(2);
		await vi.advanceTimersByTimeAsync(1);
		expect(FakeWebSocket.instances).toHaveLength(3);

		FakeWebSocket.instances[2]?.emitOpen();
		expect(conn.getStatus().connectionState).toBe(
			WebSocketConnectionState.CONNECTED,
		);
		FakeWebSocket.instances[2]?.emitClose(1006, "dropped after open");
		await vi.advanceTimersByTimeAsync(1_000);
		expect(FakeWebSocket.instances).toHaveLength(4);

		FakeWebSocket.instances[3]?.emitClose(1006, "dropped before off");
		conn.setMode(WebSocketMode.OFF);
		await vi.advanceTimersByTimeAsync(60_000);
		expect(FakeWebSocket.instances).toHaveLength(4);
		expect(warnSpy).toHaveBeenCalled();
	});

	it("resets to OFF without reconnecting and invokes onPermissionsRevoked on close code 4403", async () => {
		const statuses: WebSocketStatus[] = [];
		const onPermissionsRevoked = vi.fn();
		const conn = createWebSocketConnection({
			onStatusChange: (status) => statuses.push(status),
			onEventPayload: () => undefined,
			onPermissionsRevoked,
		});

		conn.setMode(WebSocketMode.DUPLEX);
		const first = FakeWebSocket.instances[0];
		first?.emitOpen();
		first?.emitClose(WS_CLOSE_CODE_PERMISSIONS_REVOKED, "permissions revoked");

		expect(onPermissionsRevoked).toHaveBeenCalledTimes(1);
		expect(conn.getStatus()).toStrictEqual({
			mode: WebSocketMode.OFF,
			connectionState: WebSocketConnectionState.DISCONNECTED,
		});

		await vi.advanceTimersByTimeAsync(60_000);
		expect(FakeWebSocket.instances).toHaveLength(1);
	});

	it("logs error and closes active socket on onerror to trigger reconnect", async () => {
		vi.spyOn(Math, "random").mockReturnValue(0.5);
		const errorSpy = vi
			.spyOn(console, "error")
			.mockImplementation(() => undefined);
		vi.spyOn(console, "warn").mockImplementation(() => undefined);

		const conn = createWebSocketConnection({
			onStatusChange: () => undefined,
			onEventPayload: () => undefined,
		});

		conn.setMode(WebSocketMode.SIMPLEX);
		const first = FakeWebSocket.instances[0];
		first?.emitOpen();
		first?.emitError();

		expect(errorSpy).toHaveBeenCalled();
		expect(first?.closeCalls).toHaveLength(1);
		expect(conn.getStatus().connectionState).toBe(
			WebSocketConnectionState.RECONNECTING,
		);

		await vi.advanceTimersByTimeAsync(1_000);
		expect(FakeWebSocket.instances).toHaveLength(2);
	});

	it("filters non-binary, heartbeat, and malformed frames while forwarding valid events", () => {
		const warnSpy = vi
			.spyOn(console, "warn")
			.mockImplementation(() => undefined);
		const errorSpy = vi
			.spyOn(console, "error")
			.mockImplementation(() => undefined);
		const payloads: Uint8Array[] = [];

		const conn = createWebSocketConnection({
			onStatusChange: () => undefined,
			onEventPayload: (payload) => payloads.push(payload),
		});

		conn.setMode(WebSocketMode.SIMPLEX);
		const ws = FakeWebSocket.instances[0];
		ws?.emitOpen();

		ws?.emitMessage("text-frame");
		expect(warnSpy).toHaveBeenCalledWith(
			"Ignoring non-binary WebSocket frame.",
		);

		ws?.emitMessage(encodeEvent(EventID.EVENT_HEARTBEAT));

		const invalid = new Uint8Array([0x08, 0x80]).buffer;
		ws?.emitMessage(invalid);
		expect(errorSpy).toHaveBeenCalled();

		ws?.emitMessage(encodeEvent(EventID.EVENT_RACE_START));

		expect(payloads).toHaveLength(1);
		const firstPayload = payloads[0];
		expect(firstPayload).toBeDefined();
		if (firstPayload) {
			const decoded = fromBinary(WebsocketEventSchema, firstPayload);
			expect(decoded.eventId).toBe(EventID.EVENT_RACE_START);
		}
	});

	it("gates send() to open DUPLEX sockets only", () => {
		const payload = new Uint8Array(new ArrayBuffer(2));
		payload.set([1, 2]);
		const conn = createWebSocketConnection({
			onStatusChange: () => undefined,
			onEventPayload: () => undefined,
		});

		expect(conn.send(payload)).toBe(false);

		conn.setMode(WebSocketMode.SIMPLEX);
		FakeWebSocket.instances[0]?.emitOpen();
		expect(conn.send(payload)).toBe(false);

		conn.setMode(WebSocketMode.DUPLEX);
		const duplexSocket = FakeWebSocket.instances[1];
		expect(conn.send(payload)).toBe(false);

		duplexSocket?.emitOpen();
		expect(conn.send(payload)).toBe(true);
		expect(duplexSocket?.sentPayloads.at(-1)).toStrictEqual(payload);
	});

	it("runs heartbeat burst on SIMPLEX and DUPLEX, updates clock sync, and resets on reconnect", async () => {
		let nowMs = 1_000;
		const syncSnapshots: ClockSyncSnapshot[] = [];
		const conn = createWebSocketConnection({
			onStatusChange: () => undefined,
			onEventPayload: () => undefined,
			onClockSyncChange: (snapshot) => syncSnapshots.push(snapshot),
			nowMs: () => nowMs,
		});

		conn.setMode(WebSocketMode.SIMPLEX);
		const ws = FakeWebSocket.instances[0];
		ws?.emitOpen();

		// First burst ping is sent immediately on open over SIMPLEX
		expect(ws?.sentPayloads).toHaveLength(1);

		for (let i = 0; i < CLOCK_SYNC_BURST_COUNT - 1; i += 1) {
			const sent = ws?.sentPayloads[i];
			expect(sent).toBeDefined();
			if (sent !== undefined && ws !== undefined) {
				const ping = fromBinary(WebsocketEventSchema, sent);
				expect(ping.eventId).toBe(EventID.EVENT_HEARTBEAT);
				expect(ping.eventData.case).toBe("heartbeat");
				if (ping.eventData.case === "heartbeat") {
					nowMs += 10;
					const echo = toBinary(
						WebsocketEventSchema,
						create(WebsocketEventSchema, {
							uuid: ping.uuid,
							eventId: EventID.EVENT_HEARTBEAT,
							eventData: {
								case: "heartbeat",
								value: {
									clientSendMs: ping.eventData.value.clientSendMs,
									serverRecvMs: ping.eventData.value.clientSendMs + 505,
									serverSendMs: ping.eventData.value.clientSendMs + 505,
								},
							},
						}),
					);
					const buf = new Uint8Array(new ArrayBuffer(echo.byteLength));
					buf.set(echo);
					ws.emitMessage(buf.buffer);
				}
			}

			nowMs += CLOCK_SYNC_BURST_INTERVAL_MS;
			await vi.advanceTimersByTimeAsync(CLOCK_SYNC_BURST_INTERVAL_MS);
		}

		expect(ws?.sentPayloads).toHaveLength(CLOCK_SYNC_BURST_COUNT);
		const latest = syncSnapshots.at(-1);
		expect(latest?.isSynced).toBe(true);
		expect(latest?.offsetMs).toBe(500);
		expect(latest?.rttMs).toBe(10);

		// Steady-state ping fires after CLOCK_SYNC_STEADY_INTERVAL_MS
		nowMs += CLOCK_SYNC_STEADY_INTERVAL_MS;
		await vi.advanceTimersByTimeAsync(CLOCK_SYNC_STEADY_INTERVAL_MS);
		expect(ws?.sentPayloads).toHaveLength(CLOCK_SYNC_BURST_COUNT + 1);

		// Debounced triggerClockResync starts another burst only after cooldown
		conn.triggerClockResync();
		expect(ws?.sentPayloads).toHaveLength(CLOCK_SYNC_BURST_COUNT + 2);
		conn.triggerClockResync();
		expect(ws?.sentPayloads).toHaveLength(CLOCK_SYNC_BURST_COUNT + 2);

		// Closing resets clock sync state
		ws?.emitClose(1006, "dropped");
		expect(syncSnapshots.at(-1)?.isSynced).toBe(false);
		expect(conn.getClockSyncSnapshot().isSynced).toBe(false);
	});

	it("cleans up on dispose() and ignores all subsequent operations", () => {
		const payload = new Uint8Array(new ArrayBuffer(2));
		const statuses: WebSocketStatus[] = [];
		const conn = createWebSocketConnection({
			onStatusChange: (status) => statuses.push(status),
			onEventPayload: () => undefined,
		});

		conn.setMode(WebSocketMode.DUPLEX);
		FakeWebSocket.instances[0]?.emitOpen();

		conn.dispose();
		const statusCountAfterDispose = statuses.length;

		expect(conn.getStatus()).toStrictEqual({
			mode: WebSocketMode.OFF,
			connectionState: WebSocketConnectionState.DISCONNECTED,
		});
		expect(conn.send(payload)).toBe(false);

		conn.setMode(WebSocketMode.DUPLEX);
		conn.dispose();
		expect(FakeWebSocket.instances).toHaveLength(1);
		expect(statuses).toHaveLength(statusCountAfterDispose);
	});
});
