/// <reference lib="WebWorker" />

// SharedWorker entry point managing a single WebSocket connection across tabs.

import { createWebSocketConnection } from "./connection";
import {
	assertNever,
	type ClientToWorkerMessage,
	resolveEffectiveMode,
	WebSocketMode,
	type WebSocketModeType,
	type WorkerToClientMessage,
} from "./types";

const PORT_PING_INTERVAL_MS = 10_000;
const MAX_MISSED_PONGS = 2;

interface PortState {
	mode: WebSocketModeType;
	tabId: string | null;
	lockWatched: boolean;
	missedPongs: number;
}

const ctx = self as unknown as SharedWorkerGlobalScope;
const ports = new Map<MessagePort, PortState>();
let pingTimer: ReturnType<typeof setInterval> | null = null;

function stopPingLoop(): void {
	if (pingTimer !== null) {
		clearInterval(pingTimer);
		pingTimer = null;
	}
}

function ensurePingLoop(): void {
	if (pingTimer !== null) {
		return;
	}
	pingTimer = setInterval(() => {
		for (const [port, state] of Array.from(ports.entries())) {
			if (state.lockWatched) {
				continue;
			}
			if (state.missedPongs >= MAX_MISSED_PONGS) {
				removePort(port);
				continue;
			}
			state.missedPongs += 1;
			postToPort(port, { action: "ping" });
		}
	}, PORT_PING_INTERVAL_MS);
}

function postToPort(port: MessagePort, message: WorkerToClientMessage): void {
	try {
		port.postMessage(message);
	} catch {
		removePort(port);
	}
}

function broadcast(message: WorkerToClientMessage): void {
	for (const port of Array.from(ports.keys())) {
		postToPort(port, message);
	}
}

const connection = createWebSocketConnection({
	onStatusChange(status) {
		broadcast({
			action: "status",
			wsMode: status.mode,
			connectionState: status.connectionState,
		});
	},
	onEventPayload(payload) {
		broadcast({
			action: "event",
			payload,
		});
	},
	onPermissionsRevoked() {
		for (const state of ports.values()) {
			state.mode = WebSocketMode.OFF;
		}
		broadcast({ action: "permissions_revoked" });
	},
});

function syncEffectiveMode(): void {
	const modes: WebSocketModeType[] = [];
	for (const state of ports.values()) {
		modes.push(state.mode);
	}
	connection.setMode(resolveEffectiveMode(modes));
}

function removePort(port: MessagePort): void {
	if (!ports.has(port)) {
		return;
	}
	ports.delete(port);
	port.onmessage = null;
	port.close();

	if (ports.size === 0) {
		stopPingLoop();
		connection.dispose();
		ctx.close();
		return;
	}

	syncEffectiveMode();
}

function watchTabLock(
	port: MessagePort,
	state: PortState,
	tabId: string,
): void {
	const locks: LockManager | undefined = (navigator as { locks?: LockManager })
		.locks;
	if (locks === undefined) {
		return;
	}

	state.lockWatched = true;

	// The tab holds an exclusive lock on `tabId` for its lifetime. Once the tab
	// closes or crashes, the browser releases the lock and this callback fires.
	void locks
		.request(tabId, () => {
			removePort(port);
		})
		.catch(() => {
			state.lockWatched = false;
		});
}

function handleClientMessage(
	port: MessagePort,
	evt: MessageEvent<ClientToWorkerMessage>,
): void {
	const state = ports.get(port);
	if (state === undefined) {
		return;
	}

	const message = evt.data;
	switch (message.action) {
		case "register":
			state.tabId = message.tabId;
			watchTabLock(port, state, message.tabId);
			break;
		case "set_mode":
			state.mode = message.wsMode;
			syncEffectiveMode();
			break;
		case "send":
			connection.send(message.payload);
			break;
		case "pong":
			state.missedPongs = 0;
			break;
		case "disconnect":
			removePort(port);
			break;
		default:
			assertNever(message);
	}
}

ctx.onconnect = (event: MessageEvent) => {
	const port = event.ports[0];
	if (port === undefined) {
		return;
	}

	ports.set(port, {
		mode: WebSocketMode.OFF,
		tabId: null,
		lockWatched: false,
		missedPongs: 0,
	});
	ensurePingLoop();

	port.onmessage = (evt: MessageEvent<ClientToWorkerMessage>) => {
		handleClientMessage(port, evt);
	};
	port.start();

	const status = connection.getStatus();
	postToPort(port, {
		action: "status",
		wsMode: status.mode,
		connectionState: status.connectionState,
	});
};
