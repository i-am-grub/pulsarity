import { fromBinary, toBinary } from "@bufbuild/protobuf";
import { computed, readonly, shallowRef } from "vue";
import {
	type WebsocketEvent,
	WebsocketEventSchema,
} from "@/protobuf/websocket_pb";
import {
	type ClockSyncSnapshot,
	serverTimeToLocalMs as translateServerTimeToLocalMs,
} from "./clockSync";
import { createWebSocketConnection } from "./connection";
import {
	assertNever,
	type ClientToWorkerMessage,
	toOwnedUint8Array,
	WebSocketConnectionState,
	type WebSocketConnectionStateType,
	WebSocketMode,
	type WebSocketModeType,
	type WorkerToClientMessage,
} from "./types";

export type WsEventDispatcher = (message: WebsocketEvent) => void;
export type WsPermissionsRevokedHandler = () => void;

export interface ClockSyncClientState {
	readonly isSynced: boolean;
	readonly offsetMs: number | null;
	readonly rttMs: number | null;
	readonly minRttMs: number | null;
	readonly jitterMs: number | null;
	readonly sampleCount: number;
}

const UNSYNCED_CLIENT_STATE: ClockSyncClientState = {
	isSynced: false,
	offsetMs: null,
	rttMs: null,
	minRttMs: null,
	jitterMs: null,
	sampleCount: 0,
};

const wsModeState = shallowRef<WebSocketModeType>(WebSocketMode.OFF);
const wsConnectionStateRef = shallowRef<WebSocketConnectionStateType>(
	WebSocketConnectionState.DISCONNECTED,
);
const clockSyncRef = shallowRef<ClockSyncClientState>(UNSYNCED_CLIENT_STATE);
const isAudioLeaderRef = shallowRef<boolean>(false);

let eventDispatcher: WsEventDispatcher | null = null;
let permissionsRevokedHandler: WsPermissionsRevokedHandler | null = null;

/**
 * Active WebSocket access mode (`OFF`, `SIMPLEX`, or `DUPLEX`).
 */
export const wsMode = readonly(wsModeState);

/**
 * Active WebSocket transport lifecycle state.
 */
export const wsConnectionState = readonly(wsConnectionStateRef);

/**
 * Smoothed client-server clock synchronization state anchored to this tab's
 * `performance.now()` clock.
 */
export const clockSyncState = readonly(clockSyncRef);

/**
 * Whether this tab is currently elected as the single audio-leader tab across
 * the SharedWorker.
 */
export const isAudioLeader = readonly(isAudioLeaderRef);

/**
 * Whether the client currently has an open duplex connection capable of sending
 * events back to the server.
 */
export const isDuplexConnected = computed(
	() =>
		wsModeState.value === WebSocketMode.DUPLEX &&
		wsConnectionStateRef.value === WebSocketConnectionState.CONNECTED,
);

/**
 * Register the single router callback that handles decoded incoming events.
 */
export function setEventDispatcher(dispatcher: WsEventDispatcher | null): void {
	eventDispatcher = dispatcher;
}

/**
 * Register a callback invoked when the server closes the WebSocket with code
 * 4403 due to revoked or insufficient permissions.
 */
export function setPermissionsRevokedHandler(
	handler: WsPermissionsRevokedHandler | null,
): void {
	permissionsRevokedHandler = handler;
}

function applyStatus(
	mode: WebSocketModeType,
	connectionState: WebSocketConnectionStateType,
): void {
	wsModeState.value = mode;
	wsConnectionStateRef.value = connectionState;
}

function applyClockSyncFromSnapshot(snapshot: ClockSyncSnapshot): void {
	clockSyncRef.value = {
		isSynced: snapshot.isSynced,
		offsetMs: snapshot.offsetMs,
		rttMs: snapshot.rttMs,
		minRttMs: snapshot.minRttMs,
		jitterMs: snapshot.jitterMs,
		sampleCount: snapshot.sampleCount,
	};
}

function applyClockSyncFromWorker(
	message: Extract<WorkerToClientMessage, { readonly action: "clock_sync" }>,
): void {
	const tabNowMs = performance.now();
	clockSyncRef.value = {
		isSynced: message.isSynced,
		offsetMs:
			message.serverNowMs !== null ? message.serverNowMs - tabNowMs : null,
		rttMs: message.rttMs,
		minRttMs: message.minRttMs,
		jitterMs: message.jitterMs,
		sampleCount: message.sampleCount,
	};
}

function dispatchEventPayload(payload: Uint8Array): void {
	let message: WebsocketEvent;
	try {
		message = fromBinary(WebsocketEventSchema, payload);
	} catch (error) {
		console.error("Failed to decode WebSocket event payload:", error);
		return;
	}

	if (eventDispatcher === null) {
		console.warn(
			"Received WebSocket message before event router was initialized:",
			message.eventId,
		);
		return;
	}

	eventDispatcher(message);
}

interface WsTransport {
	setMode(mode: WebSocketModeType): void;
	send(payload: Uint8Array<ArrayBuffer>): boolean;
	setAudioEligible(eligible: boolean): void;
	close(): void;
}

function createTabId(): string {
	if (
		typeof crypto !== "undefined" &&
		typeof crypto.randomUUID === "function"
	) {
		return `pulsarity-ws-tab:${crypto.randomUUID()}`;
	}
	return `pulsarity-ws-tab:${String(Date.now())}-${String(Math.random())}`;
}

function createSharedWorkerTransport(): WsTransport {
	const worker = new SharedWorker(new URL("./worker.ts", import.meta.url), {
		name: "pulsarity-websocket-worker",
		type: "module",
	});
	let closed = false;
	let releaseTabLock: (() => void) | null = null;

	function postToWorker(
		message: ClientToWorkerMessage,
		transfer?: Transferable[],
	): void {
		if (closed) {
			return;
		}
		if (transfer !== undefined) {
			worker.port.postMessage(message, transfer);
		} else {
			worker.port.postMessage(message);
		}
	}

	worker.port.onmessage = (event: MessageEvent<WorkerToClientMessage>) => {
		const message = event.data;
		switch (message.action) {
			case "status":
				applyStatus(message.wsMode, message.connectionState);
				break;
			case "ping":
				postToWorker({ action: "pong" });
				break;
			case "event":
				dispatchEventPayload(message.payload);
				break;
			case "permissions_revoked":
				permissionsRevokedHandler?.();
				break;
			case "clock_sync":
				applyClockSyncFromWorker(message);
				break;
			case "audio_leader":
				isAudioLeaderRef.value = message.isLeader;
				break;
			default:
				assertNever(message);
		}
	};
	worker.port.start();

	const locks: LockManager | undefined = (navigator as { locks?: LockManager })
		.locks;
	if (locks !== undefined) {
		const tabId = createTabId();
		void locks
			.request(tabId, () => {
				postToWorker({ action: "register", tabId });
				return new Promise<void>((resolve) => {
					if (closed) {
						resolve();
						return;
					}
					releaseTabLock = resolve;
				});
			})
			.catch(() => undefined);
	}

	function handleVisibilityChange(): void {
		if (document.visibilityState === "visible") {
			postToWorker({ action: "wake" });
		}
	}

	function close(): void {
		if (closed) {
			return;
		}
		window.removeEventListener("pagehide", close);
		document.removeEventListener("visibilitychange", handleVisibilityChange);
		postToWorker({ action: "disconnect" });
		closed = true;
		releaseTabLock?.();
		releaseTabLock = null;
		worker.port.onmessage = null;
		// Defer port.close() so the queued "disconnect" message flushes to the
		// worker before Chromium disentangles the MessagePort.
		setTimeout(() => {
			worker.port.close();
		}, 0);
		applyStatus(WebSocketMode.OFF, WebSocketConnectionState.DISCONNECTED);
		clockSyncRef.value = UNSYNCED_CLIENT_STATE;
		isAudioLeaderRef.value = false;
	}

	window.addEventListener("pagehide", close);
	document.addEventListener("visibilitychange", handleVisibilityChange);

	return {
		setMode(mode: WebSocketModeType): void {
			postToWorker({ action: "set_mode", wsMode: mode });
		},
		send(payload: Uint8Array<ArrayBuffer>): boolean {
			if (closed) {
				return false;
			}
			postToWorker({ action: "send", payload }, [payload.buffer]);
			return true;
		},
		setAudioEligible(eligible: boolean): void {
			postToWorker({ action: "audio_eligible", eligible });
		},
		close,
	};
}

function createDirectTransport(): WsTransport {
	const connection = createWebSocketConnection({
		onStatusChange(status) {
			applyStatus(status.mode, status.connectionState);
		},
		onEventPayload(payload) {
			dispatchEventPayload(payload);
		},
		onPermissionsRevoked() {
			permissionsRevokedHandler?.();
		},
		onClockSyncChange(snapshot) {
			applyClockSyncFromSnapshot(snapshot);
		},
	});

	function handleVisibilityChange(): void {
		if (document.visibilityState === "visible") {
			connection.triggerClockResync();
		}
	}

	function close(): void {
		window.removeEventListener("pagehide", close);
		document.removeEventListener("visibilitychange", handleVisibilityChange);
		connection.dispose();
		clockSyncRef.value = UNSYNCED_CLIENT_STATE;
		isAudioLeaderRef.value = false;
	}

	window.addEventListener("pagehide", close);
	document.addEventListener("visibilitychange", handleVisibilityChange);

	return {
		setMode(mode: WebSocketModeType): void {
			connection.setMode(mode);
		},
		send(payload: Uint8Array<ArrayBuffer>): boolean {
			return connection.send(payload);
		},
		setAudioEligible(eligible: boolean): void {
			isAudioLeaderRef.value = eligible;
		},
		close,
	};
}

const transport: WsTransport =
	typeof SharedWorker !== "undefined"
		? createSharedWorkerTransport()
		: createDirectTransport();

/**
 * Close this tab's WebSocket transport connection and release resources.
 */
export function closeWebsocketConnection(): void {
	transport.close();
}

/**
 * Update this tab's requested WebSocket access mode.
 */
export function setWebsocketMode(mode: WebSocketModeType): void {
	transport.setMode(mode);
}

/**
 * Notify the WebSocket transport whether this tab is eligible to play race
 * audio cues (unlocked and unmuted).
 */
export function setAudioEligible(eligible: boolean): void {
	transport.setAudioEligible(eligible);
}

/**
 * Estimate current server monotonic time in milliseconds, or `null` when
 * clock synchronization has not converged.
 */
export function getEstimatedServerNowMs(
	localNowMs = performance.now(),
): number | null {
	const sync = clockSyncRef.value;
	if (!sync.isSynced || sync.offsetMs === null) {
		return null;
	}
	return localNowMs + sync.offsetMs;
}

/**
 * Translate a server monotonic timestamp (ms) into local `performance.now()` ms,
 * or `null` when clock synchronization has not converged.
 */
export function serverTimeToLocalMs(serverMs: number): number | null {
	const sync = clockSyncRef.value;
	if (!sync.isSynced || sync.offsetMs === null) {
		return null;
	}
	return translateServerTimeToLocalMs(serverMs, sync.offsetMs);
}

/**
 * Encode and send a WebSocket event to the server.
 *
 * Returns `true` when the message was dispatched over an open duplex
 * connection, or `false` if the client is not currently connected in duplex
 * mode.
 */
export function sendEventMessage(event: WebsocketEvent): boolean {
	if (!isDuplexConnected.value) {
		return false;
	}

	const encoded = toBinary(WebsocketEventSchema, event);
	return transport.send(toOwnedUint8Array(encoded));
}
