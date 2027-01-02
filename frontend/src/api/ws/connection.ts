import { create, fromBinary, toBinary } from "@bufbuild/protobuf";
import { EventID, WebsocketEventSchema } from "@/protobuf/websocket_pb";
import {
	CLOCK_SYNC_BURST_COUNT,
	CLOCK_SYNC_BURST_INTERVAL_MS,
	CLOCK_SYNC_MAX_SAMPLE_RTT_MS,
	CLOCK_SYNC_STALE_MS,
	CLOCK_SYNC_STEADY_INTERVAL_MS,
	type ClockSyncSnapshot,
	createClockSyncEstimator,
} from "./clockSync";
import {
	WebSocketConnectionState,
	type WebSocketConnectionStateType,
	WebSocketMode,
	type WebSocketModeType,
	type WebSocketStatus,
} from "./types";

const INITIAL_RECONNECT_DELAY_MS = 1_000;
const MAX_RECONNECT_DELAY_MS = 30_000;
const RECONNECT_JITTER_RATIO = 0.25;
const RESYNC_DEBOUNCE_MS = 2_000;
const PENDING_PING_TTL_MS = CLOCK_SYNC_MAX_SAMPLE_RTT_MS * 2;

/**
 * Application-defined WebSocket close code sent when permissions are revoked
 * or insufficient for the requested endpoint.
 */
export const WS_CLOSE_CODE_PERMISSIONS_REVOKED = 4403;

type ActiveWebSocketMode = Exclude<WebSocketModeType, typeof WebSocketMode.OFF>;

const WS_ENDPOINTS = {
	[WebSocketMode.SIMPLEX]: "/api/ws/simplex",
	[WebSocketMode.DUPLEX]: "/api/ws/duplex",
} as const satisfies Record<ActiveWebSocketMode, string>;

/**
 * Compute capped exponential backoff delay in milliseconds with symmetric jitter.
 */
export function computeReconnectDelayMs(
	attempt: number,
	randomValue = Math.random(),
): number {
	const baseDelay = Math.min(
		INITIAL_RECONNECT_DELAY_MS * 2 ** Math.max(0, attempt),
		MAX_RECONNECT_DELAY_MS,
	);
	const jitterOffset =
		(randomValue * 2 - 1) * RECONNECT_JITTER_RATIO * baseDelay;
	return Math.max(0, Math.round(baseDelay + jitterOffset));
}

function createRandomUuidBytes(): Uint8Array<ArrayBuffer> {
	const bytes = new Uint8Array(new ArrayBuffer(16));
	if (
		typeof crypto !== "undefined" &&
		typeof crypto.getRandomValues === "function"
	) {
		crypto.getRandomValues(bytes);
	} else {
		for (let i = 0; i < bytes.length; i += 1) {
			bytes[i] = Math.floor(Math.random() * 256);
		}
	}
	return bytes;
}

function bytesToHex(bytes: Uint8Array): string {
	let out = "";
	for (const byte of bytes) {
		out += byte.toString(16).padStart(2, "0");
	}
	return out;
}

export interface WebSocketConnectionCallbacks {
	readonly onStatusChange: (status: WebSocketStatus) => void;
	readonly onEventPayload: (payload: Uint8Array<ArrayBuffer>) => void;
	readonly onPermissionsRevoked?: () => void;
	readonly onClockSyncChange?: (snapshot: ClockSyncSnapshot) => void;
	readonly nowMs?: () => number;
}

export interface WebSocketConnection {
	setMode(nextMode: WebSocketModeType): void;
	send(payload: Uint8Array<ArrayBuffer>): boolean;
	getStatus(): WebSocketStatus;
	getClockSyncSnapshot(): ClockSyncSnapshot;
	triggerClockResync(): void;
	dispose(): void;
}

/**
 * Create a managed WebSocket connection supporting mode switching, capped
 * exponential backoff, heartbeat filtering, and clean teardown.
 */
export function createWebSocketConnection(
	callbacks: WebSocketConnectionCallbacks,
): WebSocketConnection {
	let socket: WebSocket | null = null;
	let targetMode: WebSocketModeType = WebSocketMode.OFF;
	let connectionState: WebSocketConnectionStateType =
		WebSocketConnectionState.DISCONNECTED;
	let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
	let heartbeatTimer: ReturnType<typeof setTimeout> | null = null;
	let burstRemaining = 0;
	let lastResyncAtMs = -Infinity;
	let reconnectAttempt = 0;
	let disposed = false;

	const getNowMs = callbacks.nowMs ?? (() => performance.now());
	const clockEstimator = createClockSyncEstimator();
	const pendingPings = new Map<string, number>();

	let lastEmittedMode: WebSocketModeType = targetMode;
	let lastEmittedState: WebSocketConnectionStateType = connectionState;

	function emitClockSync(snapshot: ClockSyncSnapshot): void {
		callbacks.onClockSyncChange?.(snapshot);
	}

	function clearHeartbeatTimer(): void {
		if (heartbeatTimer !== null) {
			clearTimeout(heartbeatTimer);
			heartbeatTimer = null;
		}
	}

	function resetClockSync(): void {
		clearHeartbeatTimer();
		burstRemaining = 0;
		pendingPings.clear();
		emitClockSync(clockEstimator.reset());
	}

	function prunePendingPings(nowMs: number): void {
		for (const [id, sentAtMs] of pendingPings.entries()) {
			if (nowMs - sentAtMs > PENDING_PING_TTL_MS) {
				pendingPings.delete(id);
			}
		}
	}

	function sendHeartbeatPing(): void {
		if (disposed || socket?.readyState !== WebSocket.OPEN) {
			return;
		}

		const nowMs = getNowMs();
		prunePendingPings(nowMs);

		const uuid = createRandomUuidBytes();
		pendingPings.set(bytesToHex(uuid), nowMs);

		const pingEvent = create(WebsocketEventSchema, {
			uuid,
			eventId: EventID.EVENT_HEARTBEAT,
			eventData: {
				case: "heartbeat",
				value: {
					clientSendMs: nowMs,
				},
			},
		});
		socket.send(toBinary(WebsocketEventSchema, pingEvent));
	}

	function scheduleNextHeartbeat(): void {
		clearHeartbeatTimer();
		if (disposed || socket?.readyState !== WebSocket.OPEN) {
			return;
		}

		const delayMs =
			burstRemaining > 0
				? CLOCK_SYNC_BURST_INTERVAL_MS
				: CLOCK_SYNC_STEADY_INTERVAL_MS;

		heartbeatTimer = setTimeout(() => {
			heartbeatTimer = null;
			if (disposed || socket?.readyState !== WebSocket.OPEN) {
				return;
			}
			if (burstRemaining > 0) {
				burstRemaining -= 1;
			}
			sendHeartbeatPing();
			scheduleNextHeartbeat();
		}, delayMs);
	}

	function startHeartbeatBurst(): void {
		if (disposed || socket?.readyState !== WebSocket.OPEN) {
			return;
		}
		burstRemaining = Math.max(0, CLOCK_SYNC_BURST_COUNT - 1);
		sendHeartbeatPing();
		scheduleNextHeartbeat();
	}

	function emitStatusIfChanged(): void {
		if (
			targetMode === lastEmittedMode &&
			connectionState === lastEmittedState
		) {
			return;
		}
		lastEmittedMode = targetMode;
		lastEmittedState = connectionState;
		callbacks.onStatusChange({
			mode: targetMode,
			connectionState,
		});
	}

	function clearReconnectTimer(): void {
		if (reconnectTimer !== null) {
			clearTimeout(reconnectTimer);
			reconnectTimer = null;
		}
	}

	function detachSocket(ws: WebSocket): void {
		ws.onopen = null;
		ws.onmessage = null;
		ws.onclose = null;
		ws.onerror = null;
	}

	function closeCurrentSocket(reason: string): void {
		if (socket === null) {
			return;
		}
		const current = socket;
		socket = null;
		detachSocket(current);

		if (
			current.readyState === WebSocket.OPEN ||
			current.readyState === WebSocket.CONNECTING
		) {
			current.close(1000, reason);
		}
	}

	function scheduleReconnect(): void {
		clearReconnectTimer();
		if (disposed || targetMode === WebSocketMode.OFF) {
			return;
		}

		const modeToConnect = targetMode;
		const delayMs = computeReconnectDelayMs(reconnectAttempt);
		reconnectAttempt += 1;
		connectionState = WebSocketConnectionState.RECONNECTING;
		emitStatusIfChanged();

		console.warn(
			`WebSocket disconnected. Attempting to reconnect in ${String(delayMs)}ms...`,
		);

		reconnectTimer = setTimeout(() => {
			reconnectTimer = null;
			if (disposed || targetMode !== modeToConnect) {
				return;
			}
			connect(modeToConnect, true);
		}, delayMs);
	}

	function handleIncomingMessage(evt: MessageEvent<unknown>): void {
		if (!(evt.data instanceof ArrayBuffer)) {
			console.warn("Ignoring non-binary WebSocket frame.");
			return;
		}

		const recvMs = getNowMs();
		const payload = new Uint8Array(evt.data);
		try {
			const decoded = fromBinary(WebsocketEventSchema, payload);
			if (decoded.eventId === EventID.EVENT_HEARTBEAT) {
				if (decoded.eventData.case === "heartbeat") {
					const pingId = bytesToHex(decoded.uuid);
					const clientSendMs = pendingPings.get(pingId);
					if (clientSendMs !== undefined) {
						pendingPings.delete(pingId);
						const snapshot = clockEstimator.addSample({
							clientSendMs,
							serverRecvMs: decoded.eventData.value.serverRecvMs,
							serverSendMs: decoded.eventData.value.serverSendMs,
							clientRecvMs: recvMs,
						});
						emitClockSync(snapshot);
					}
				}
				return;
			}
		} catch (error) {
			console.error("Failed to decode WebSocket event payload:", error);
			return;
		}

		callbacks.onEventPayload(payload);
	}

	function connect(mode: ActiveWebSocketMode, isReconnect: boolean): void {
		clearReconnectTimer();
		closeCurrentSocket("Replacing client websocket");

		const ws = new WebSocket(WS_ENDPOINTS[mode]);
		ws.binaryType = "arraybuffer";
		socket = ws;
		connectionState = isReconnect
			? WebSocketConnectionState.RECONNECTING
			: WebSocketConnectionState.CONNECTING;
		emitStatusIfChanged();

		ws.onopen = () => {
			if (ws !== socket || disposed) {
				return;
			}
			reconnectAttempt = 0;
			connectionState = WebSocketConnectionState.CONNECTED;
			emitStatusIfChanged();
			resetClockSync();
			startHeartbeatBurst();
		};

		ws.onmessage = (evt: MessageEvent<unknown>) => {
			if (ws !== socket || disposed) {
				return;
			}
			handleIncomingMessage(evt);
		};

		ws.onclose = (evt: CloseEvent) => {
			if (ws !== socket || disposed) {
				return;
			}
			detachSocket(ws);
			socket = null;
			resetClockSync();

			if (targetMode === WebSocketMode.OFF) {
				connectionState = WebSocketConnectionState.DISCONNECTED;
				emitStatusIfChanged();
				return;
			}

			if (evt.code === WS_CLOSE_CODE_PERMISSIONS_REVOKED) {
				targetMode = WebSocketMode.OFF;
				connectionState = WebSocketConnectionState.DISCONNECTED;
				emitStatusIfChanged();
				callbacks.onPermissionsRevoked?.();
				return;
			}

			console.warn(
				`WebSocket closed. Code: ${String(evt.code)}, Reason: ${evt.reason || "none"}.`,
			);
			scheduleReconnect();
		};

		ws.onerror = (error) => {
			if (ws !== socket || disposed) {
				return;
			}
			console.error("WebSocket error:", error);
			if (
				ws.readyState === WebSocket.OPEN ||
				ws.readyState === WebSocket.CONNECTING
			) {
				ws.close();
			}
		};
	}

	function setMode(nextMode: WebSocketModeType): void {
		if (disposed || nextMode === targetMode) {
			return;
		}

		targetMode = nextMode;
		clearReconnectTimer();
		resetClockSync();
		reconnectAttempt = 0;
		closeCurrentSocket("Closing client websocket");

		if (nextMode === WebSocketMode.OFF) {
			connectionState = WebSocketConnectionState.DISCONNECTED;
			emitStatusIfChanged();
			return;
		}

		connect(nextMode, false);
	}

	function send(payload: Uint8Array<ArrayBuffer>): boolean {
		if (
			disposed ||
			targetMode !== WebSocketMode.DUPLEX ||
			socket?.readyState !== WebSocket.OPEN
		) {
			return false;
		}
		socket.send(payload);
		return true;
	}

	function getStatus(): WebSocketStatus {
		return {
			mode: targetMode,
			connectionState,
		};
	}

	function getClockSyncSnapshot(): ClockSyncSnapshot {
		return clockEstimator.getSnapshot(getNowMs());
	}

	function triggerClockResync(): void {
		if (disposed || socket?.readyState !== WebSocket.OPEN) {
			return;
		}

		const nowMs = getNowMs();
		if (nowMs - lastResyncAtMs < RESYNC_DEBOUNCE_MS) {
			return;
		}
		lastResyncAtMs = nowMs;

		const current = clockEstimator.getSnapshot(nowMs);
		if (
			current.lastSampleAtMs !== null &&
			nowMs - current.lastSampleAtMs > CLOCK_SYNC_STALE_MS
		) {
			emitClockSync(clockEstimator.reset());
		}

		startHeartbeatBurst();
	}

	function dispose(): void {
		if (disposed) {
			return;
		}
		disposed = true;
		targetMode = WebSocketMode.OFF;
		clearReconnectTimer();
		resetClockSync();
		closeCurrentSocket("Disposing client websocket");
		connectionState = WebSocketConnectionState.DISCONNECTED;
		emitStatusIfChanged();
	}

	return {
		setMode,
		send,
		getStatus,
		getClockSyncSnapshot,
		triggerClockResync,
		dispose,
	};
}
