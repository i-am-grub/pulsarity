export const WebSocketMode = {
	OFF: 0,
	SIMPLEX: 1,
	DUPLEX: 2,
} as const;

export type WebSocketModeType =
	(typeof WebSocketMode)[keyof typeof WebSocketMode];

export const WebSocketConnectionState = {
	DISCONNECTED: "disconnected",
	CONNECTING: "connecting",
	CONNECTED: "connected",
	RECONNECTING: "reconnecting",
} as const;

export type WebSocketConnectionStateType =
	(typeof WebSocketConnectionState)[keyof typeof WebSocketConnectionState];

/**
 * Snapshot of the active WebSocket access mode and socket lifecycle state.
 */
export interface WebSocketStatus {
	readonly mode: WebSocketModeType;
	readonly connectionState: WebSocketConnectionStateType;
}

/**
 * Messages sent from a browser tab to the shared WebSocket worker.
 */
export type ClientToWorkerMessage =
	| {
			readonly action: "register";
			readonly tabId: string;
	  }
	| {
			readonly action: "set_mode";
			readonly wsMode: WebSocketModeType;
	  }
	| {
			readonly action: "send";
			readonly payload: Uint8Array<ArrayBuffer>;
	  }
	| {
			readonly action: "pong";
	  }
	| {
			readonly action: "wake";
	  }
	| {
			readonly action: "audio_eligible";
			readonly eligible: boolean;
	  }
	| {
			readonly action: "disconnect";
	  };

/**
 * Messages sent from the shared WebSocket worker to connected browser tabs.
 */
export type WorkerToClientMessage =
	| {
			readonly action: "status";
			readonly wsMode: WebSocketModeType;
			readonly connectionState: WebSocketConnectionStateType;
	  }
	| {
			readonly action: "ping";
	  }
	| {
			readonly action: "event";
			readonly payload: Uint8Array<ArrayBuffer>;
	  }
	| {
			readonly action: "permissions_revoked";
	  }
	| {
			readonly action: "clock_sync";
			readonly isSynced: boolean;
			readonly rttMs: number | null;
			readonly minRttMs: number | null;
			readonly jitterMs: number | null;
			readonly sampleCount: number;
			readonly serverNowMs: number | null;
	  }
	| {
			readonly action: "audio_leader";
			readonly isLeader: boolean;
	  };

/**
 * Resolve the highest-privilege WebSocket mode requested across active tabs.
 *
 * Priority order: `DUPLEX` > `SIMPLEX` > `OFF`.
 */
export function resolveEffectiveMode(
	modes: Iterable<WebSocketModeType>,
): WebSocketModeType {
	let effectiveMode: WebSocketModeType = WebSocketMode.OFF;

	for (const mode of modes) {
		if (mode > effectiveMode) {
			effectiveMode = mode;
			if (effectiveMode === WebSocketMode.DUPLEX) {
				break;
			}
		}
	}

	return effectiveMode;
}

/**
 * Copy a byte slice into an owned `ArrayBuffer`-backed `Uint8Array` so it can
 * be safely transferred across a `MessagePort` without detaching a shared view.
 */
export function toOwnedUint8Array(bytes: Uint8Array): Uint8Array<ArrayBuffer> {
	const copy = new Uint8Array(new ArrayBuffer(bytes.byteLength));
	copy.set(bytes);
	return copy;
}

/**
 * Compile-time exhaustiveness helper for discriminated unions.
 */
export function assertNever(value: never): never {
	throw new Error(`Unhandled WebSocket message variant: ${String(value)}`);
}
