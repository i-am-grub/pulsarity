import { pulsarity } from "@/protobuf/pulsarity_pb";
import { setEventDispatcher } from "./client";

export type WsEventHandler = (message: pulsarity.ws.WebsocketEvent) => void;

/**
 * Temporary placeholder handler until event-specific routing logic is added.
 *
 * Remove this function (and its re-export in `index.ts`) once all active
 * `EventID` entries in `wsRoutes` are wired to dedicated handlers.
 */
export function logWebsocketEvent(message: pulsarity.ws.WebsocketEvent): void {
	// eslint-disable-next-line no-console -- placeholder until event-specific logic is added
	console.log(
		`Processed websocket message with event id ${String(message.eventId)}`,
	);
}

/**
 * Map each `EventID` to its single handler function.
 */
const wsRoutes: Readonly<Record<pulsarity.ws.EventID, WsEventHandler>> = {
	// Throwaway
	[pulsarity.ws.EventID.EVENT_UNSPECIFIED]: logWebsocketEvent,

	// System Events
	// Filtered in `connection.ts` before reaching `router.ts`; kept for exhaustiveness.
	[pulsarity.ws.EventID.EVENT_HEARTBEAT]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_PERMISSIONS_UPDATE]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_STARTUP]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_RESTART]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_SHUTDOWN]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_UI_UPDATE]: logWebsocketEvent,

	// Database Updates
	[pulsarity.ws.EventID.EVENT_PILOT_ADD]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_PILOT_ALTER]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_PILOT_DELETE]: logWebsocketEvent,

	// Race Sequence
	[pulsarity.ws.EventID.EVENT_RACE_SCHEDULE]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_RACE_STAGE]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_RACE_START]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_RACE_FINISH]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_RACE_STOP]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_RACE_PAUSE]: logWebsocketEvent,
	[pulsarity.ws.EventID.EVENT_RACE_RESUME]: logWebsocketEvent,
};

/**
 * Route a decoded WebSocket event to its registered 1-to-1 handler.
 */
export function routeWebsocketEvent(
	message: pulsarity.ws.WebsocketEvent,
): void {
	if (!Object.hasOwn(wsRoutes, message.eventId)) {
		console.warn(
			"Received WebSocket message with unhandled event id:",
			message.eventId,
		);
		return;
	}

	try {
		wsRoutes[message.eventId](message);
	} catch (error) {
		const errorMessage = error instanceof Error ? error.message : "n/a";
		console.error(
			"Failed to process WebSocket message:",
			message.eventId,
			errorMessage,
		);
	}
}

/**
 * Wire the WebSocket event router into the WebSocket transport client.
 *
 * Call once during app bootstrap after Pinia is installed.
 */
export function initWebsocketRouter(): void {
	setEventDispatcher(routeWebsocketEvent);
}
