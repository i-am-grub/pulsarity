import { fromBinary } from "@bufbuild/protobuf";
import { EventID, WebsocketEventSchema } from "@/protobuf/websocket_pb";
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

export interface WebSocketConnectionCallbacks {
	readonly onStatusChange: (status: WebSocketStatus) => void;
	readonly onEventPayload: (payload: Uint8Array<ArrayBuffer>) => void;
	readonly onPermissionsRevoked?: () => void;
}

export interface WebSocketConnection {
	setMode(nextMode: WebSocketModeType): void;
	send(payload: Uint8Array<ArrayBuffer>): boolean;
	getStatus(): WebSocketStatus;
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
	let reconnectAttempt = 0;
	let disposed = false;

	let lastEmittedMode: WebSocketModeType = targetMode;
	let lastEmittedState: WebSocketConnectionStateType = connectionState;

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

		const payload = new Uint8Array(evt.data);
		try {
			const decoded = fromBinary(WebsocketEventSchema, payload);
			if (decoded.eventId === EventID.EVENT_HEARTBEAT) {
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

	function dispose(): void {
		if (disposed) {
			return;
		}
		disposed = true;
		targetMode = WebSocketMode.OFF;
		clearReconnectTimer();
		closeCurrentSocket("Disposing client websocket");
		connectionState = WebSocketConnectionState.DISCONNECTED;
		emitStatusIfChanged();
	}

	return {
		setMode,
		send,
		getStatus,
		dispose,
	};
}
