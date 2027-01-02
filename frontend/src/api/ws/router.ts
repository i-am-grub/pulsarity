import { EventID, type WebsocketEvent } from "@/protobuf/websocket_pb";
import { useAuthenticationStore } from "@/stores/auth";
import { useRaceStore } from "@/stores/race";
import { useUIElementStore } from "@/stores/ui_elements";
import { setEventDispatcher, setPermissionsRevokedHandler } from "./client";

export type WsEventHandler = (message: WebsocketEvent) => void;

type KnownEventID = (typeof EventID)[keyof typeof EventID];

/**
 * Temporary placeholder handler until event-specific routing logic is added.
 *
 * Remove this function (and its re-export in `index.ts`) once all active
 * `EventID` entries in `wsRoutes` are wired to dedicated handlers.
 */
export function logWebsocketEvent(message: WebsocketEvent): void {
	// eslint-disable-next-line no-console -- placeholder until event-specific logic is added
	console.log(
		`Processed websocket message with event id ${String(message.eventId)}`,
	);
}

function handlePermissionsUpdate(): void {
	void useAuthenticationStore().checkUserAuthenticated();
}

function handleUIElementUpdate(message: WebsocketEvent): void {
	if (message.eventData.case === "uiElementUpdate") {
		useUIElementStore().applyElementUpdate(message.eventData.value);
	}
}

function handleUIMappingUpdate(message: WebsocketEvent): void {
	if (message.eventData.case === "uiMappingUpdate") {
		useUIElementStore().applyMappingUpdate(message.eventData.value);
	}
}

function handleRaceSchedule(): void {
	useRaceStore().applyRaceSchedule();
}

function handleRaceStage(message: WebsocketEvent): void {
	useRaceStore().applyRaceStage(
		message.eventData.case === "raceStage" ? message.eventData.value : null,
	);
}

function handleRaceStart(): void {
	useRaceStore().applyRaceStart();
}

function handleRaceFinish(): void {
	useRaceStore().applyRaceFinish();
}

function handleRaceStop(): void {
	useRaceStore().applyRaceStop();
}

function handleRacePause(): void {
	useRaceStore().applyRacePause();
}

function handleRaceResume(): void {
	useRaceStore().applyRaceResume();
}

/**
 * Map each `EventID` to its single handler function.
 */
const wsRoutes: Readonly<Record<KnownEventID, WsEventHandler>> = {
	// Throwaway
	[EventID.EVENT_UNSPECIFIED]: logWebsocketEvent,

	// System Events
	// Filtered in `connection.ts` before reaching `router.ts`; kept for exhaustiveness.
	[EventID.EVENT_HEARTBEAT]: logWebsocketEvent,
	[EventID.EVENT_PERMISSIONS_UPDATE]: handlePermissionsUpdate,
	[EventID.EVENT_STARTUP]: logWebsocketEvent,
	[EventID.EVENT_RESTART]: logWebsocketEvent,
	[EventID.EVENT_SHUTDOWN]: logWebsocketEvent,
	[EventID.EVENT_UI_ELEMENT_UPDATE]: handleUIElementUpdate,
	[EventID.EVENT_UI_MAPPING_UPDATE]: handleUIMappingUpdate,

	// Database Updates
	[EventID.EVENT_PILOT_ADD]: logWebsocketEvent,
	[EventID.EVENT_PILOT_ALTER]: logWebsocketEvent,
	[EventID.EVENT_PILOT_DELETE]: logWebsocketEvent,

	// Race Sequence
	[EventID.EVENT_RACE_SCHEDULE]: handleRaceSchedule,
	[EventID.EVENT_RACE_STAGE]: handleRaceStage,
	[EventID.EVENT_RACE_START]: handleRaceStart,
	[EventID.EVENT_RACE_FINISH]: handleRaceFinish,
	[EventID.EVENT_RACE_STOP]: handleRaceStop,
	[EventID.EVENT_RACE_PAUSE]: handleRacePause,
	[EventID.EVENT_RACE_RESUME]: handleRaceResume,
};

const wsRouteMap: ReadonlyMap<number, WsEventHandler> = new Map(
	Object.entries(wsRoutes).map(([id, handler]) => [Number(id), handler]),
);

/**
 * Route a decoded WebSocket event to its registered 1-to-1 handler.
 */
export function routeWebsocketEvent(message: WebsocketEvent): void {
	const handler = wsRouteMap.get(message.eventId);
	if (handler === undefined) {
		console.warn(
			"Received WebSocket message with unhandled event id:",
			message.eventId,
		);
		return;
	}

	try {
		handler(message);
	} catch (error) {
		console.error(
			"Failed to process WebSocket message:",
			message.eventId,
			error instanceof Error ? error.message : "n/a",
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
	setPermissionsRevokedHandler(() => {
		void useAuthenticationStore().checkUserAuthenticated();
	});
}
