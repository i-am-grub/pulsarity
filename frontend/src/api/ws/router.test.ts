import { create } from "@bufbuild/protobuf";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { UIElementType } from "@/protobuf/ui_pb";
import { EventID, WebsocketEventSchema } from "@/protobuf/websocket_pb";
import { useAuthenticationStore } from "@/stores/auth";
import { RacePhase, useRaceStore } from "@/stores/race";
import { useUIElementStore } from "@/stores/ui_elements";
import * as wsClient from "./client";
import { initWebsocketRouter, routeWebsocketEvent } from "./router";

const customHandledEventIds = new Set<number>([
	EventID.EVENT_PERMISSIONS_UPDATE,
	EventID.EVENT_UI_ELEMENT_UPDATE,
	EventID.EVENT_UI_MAPPING_UPDATE,
	EventID.EVENT_RACE_SCHEDULE,
	EventID.EVENT_RACE_STAGE,
	EventID.EVENT_RACE_START,
	EventID.EVENT_RACE_FINISH,
	EventID.EVENT_RACE_STOP,
	EventID.EVENT_RACE_PAUSE,
	EventID.EVENT_RACE_RESUME,
]);
const placeholderEventIds = Object.values(EventID).filter(
	(id) => !customHandledEventIds.has(id),
);

describe("routeWebsocketEvent", () => {
	beforeEach(() => {
		setActivePinia(createPinia());
	});

	it.each(placeholderEventIds)(
		"dispatches placeholder EventID %i without warning or throwing",
		(eventId) => {
			const logSpy = vi
				.spyOn(console, "log")
				.mockImplementation(() => undefined);
			const warnSpy = vi
				.spyOn(console, "warn")
				.mockImplementation(() => undefined);
			const message = create(WebsocketEventSchema, { eventId });

			expect(() => {
				routeWebsocketEvent(message);
			}).not.toThrow();
			expect(logSpy).toHaveBeenCalledTimes(1);
			expect(warnSpy).not.toHaveBeenCalled();
		},
	);

	it("routes EVENT_UI_ELEMENT_UPDATE and EVENT_UI_MAPPING_UPDATE into useUIElementStore", () => {
		const store = useUIElementStore();

		routeWebsocketEvent(
			create(WebsocketEventSchema, {
				eventId: EventID.EVENT_UI_ELEMENT_UPDATE,
				eventData: {
					case: "uiElementUpdate",
					value: {
						elementType: UIElementType.ELEMENT_TYPE_MARKDOWN,
						elementId: 42,
						field: {
							case: "markdown",
							value: {
								elementId: 42,
								visible: true,
								text: { value: { case: "literal", value: "Live" } },
							},
						},
					},
				},
			}),
		);
		routeWebsocketEvent(
			create(WebsocketEventSchema, {
				eventId: EventID.EVENT_UI_MAPPING_UPDATE,
				eventData: {
					case: "uiMappingUpdate",
					value: { pageName: "timers", elementIds: [7] },
				},
			}),
		);

		expect(store.markdownFields.get(42)?.text?.value).toStrictEqual({
			case: "literal",
			value: "Live",
		});
		expect(store.elementTreeMapping.get("timers")).toStrictEqual([7]);
	});

	it("routes EVENT_PERMISSIONS_UPDATE to authStore.checkUserAuthenticated()", () => {
		const authStore = useAuthenticationStore();
		const checkSpy = vi
			.spyOn(authStore, "checkUserAuthenticated")
			.mockResolvedValueOnce(undefined);

		routeWebsocketEvent(
			create(WebsocketEventSchema, {
				eventId: EventID.EVENT_PERMISSIONS_UPDATE,
			}),
		);

		expect(checkSpy).toHaveBeenCalledTimes(1);
	});

	it("routes race lifecycle events into useRaceStore", () => {
		const raceStore = useRaceStore();

		routeWebsocketEvent(
			create(WebsocketEventSchema, { eventId: EventID.EVENT_RACE_SCHEDULE }),
		);
		expect(raceStore.phase).toBe(RacePhase.SCHEDULED);

		routeWebsocketEvent(
			create(WebsocketEventSchema, {
				eventId: EventID.EVENT_RACE_STAGE,
				eventData: {
					case: "raceStage",
					value: {
						stageStartMs: 1_000,
						targetStartMs: 4_000,
						stageTimeSec: 3,
						randomStageDelayMs: 0,
					},
				},
			}),
		);
		expect(raceStore.phase).toBe(RacePhase.STAGING);

		routeWebsocketEvent(
			create(WebsocketEventSchema, { eventId: EventID.EVENT_RACE_START }),
		);
		expect(raceStore.phase).toBe(RacePhase.RACING);

		routeWebsocketEvent(
			create(WebsocketEventSchema, { eventId: EventID.EVENT_RACE_PAUSE }),
		);
		expect(raceStore.phase).toBe(RacePhase.PAUSED);

		routeWebsocketEvent(
			create(WebsocketEventSchema, { eventId: EventID.EVENT_RACE_RESUME }),
		);
		expect(raceStore.phase).toBe(RacePhase.RACING);

		routeWebsocketEvent(
			create(WebsocketEventSchema, { eventId: EventID.EVENT_RACE_FINISH }),
		);
		expect(raceStore.phase).toBe(RacePhase.OVERTIME);

		routeWebsocketEvent(
			create(WebsocketEventSchema, { eventId: EventID.EVENT_RACE_STOP }),
		);
		expect(raceStore.phase).toBe(RacePhase.STOPPED);
	});

	it.each([
		{ label: "out-of-range positive ID", eventId: 9999 },
		{ label: "negative ID", eventId: -1 },
		{ label: "NaN", eventId: Number.NaN },
	])("warns and returns safely on unknown EventID ($label)", ({ eventId }) => {
		const warnSpy = vi
			.spyOn(console, "warn")
			.mockImplementation(() => undefined);
		const message = create(WebsocketEventSchema);
		Object.assign(message, { eventId });

		expect(() => {
			routeWebsocketEvent(message);
		}).not.toThrow();
		expect(warnSpy).toHaveBeenCalledWith(
			"Received WebSocket message with unhandled event id:",
			eventId,
		);
	});

	it.each<{ label: string; thrown: unknown; expectedMessage: string }>([
		{
			label: "Error instance",
			thrown: new Error("handler exploded"),
			expectedMessage: "handler exploded",
		},
		{
			label: "non-Error value",
			thrown: "string failure",
			expectedMessage: "n/a",
		},
	])(
		"catches and logs $label thrown by a route handler",
		({ thrown, expectedMessage }) => {
			const errorSpy = vi
				.spyOn(console, "error")
				.mockImplementation(() => undefined);
			vi.spyOn(console, "log").mockImplementationOnce(() => {
				throw thrown;
			});
			const message = create(WebsocketEventSchema, {
				eventId: EventID.EVENT_STARTUP,
			});

			expect(() => {
				routeWebsocketEvent(message);
			}).not.toThrow();
			expect(errorSpy).toHaveBeenCalledWith(
				"Failed to process WebSocket message:",
				EventID.EVENT_STARTUP,
				expectedMessage,
			);
		},
	);
});

describe("initWebsocketRouter", () => {
	it("registers routeWebsocketEvent and permissions-revoked handler", () => {
		setActivePinia(createPinia());
		const authStore = useAuthenticationStore();
		const checkSpy = vi
			.spyOn(authStore, "checkUserAuthenticated")
			.mockResolvedValue(undefined);
		const setDispatcherSpy = vi
			.spyOn(wsClient, "setEventDispatcher")
			.mockImplementation(() => undefined);
		const setRevokedSpy = vi
			.spyOn(wsClient, "setPermissionsRevokedHandler")
			.mockImplementation(() => undefined);

		initWebsocketRouter();

		expect(setDispatcherSpy).toHaveBeenCalledWith(routeWebsocketEvent);
		expect(setRevokedSpy).toHaveBeenCalledTimes(1);
		const handler = setRevokedSpy.mock.calls[0]?.[0];
		expect(handler).toBeTypeOf("function");
		handler?.();
		expect(checkSpy).toHaveBeenCalledTimes(1);
	});

	it("routes race lifecycle events into useRaceStore", () => {
		const raceStore = useRaceStore();

		routeWebsocketEvent(
			create(WebsocketEventSchema, { eventId: EventID.EVENT_RACE_SCHEDULE }),
		);
		expect(raceStore.phase).toBe(RacePhase.SCHEDULED);

		routeWebsocketEvent(
			create(WebsocketEventSchema, {
				eventId: EventID.EVENT_RACE_STAGE,
				eventData: {
					case: "raceStage",
					value: {
						stageStartMs: 1_000,
						targetStartMs: 4_000,
						stageTimeSec: 3,
						randomStageDelayMs: 0,
					},
				},
			}),
		);
		expect(raceStore.phase).toBe(RacePhase.STAGING);

		routeWebsocketEvent(
			create(WebsocketEventSchema, { eventId: EventID.EVENT_RACE_START }),
		);
		expect(raceStore.phase).toBe(RacePhase.RACING);

		routeWebsocketEvent(
			create(WebsocketEventSchema, { eventId: EventID.EVENT_RACE_PAUSE }),
		);
		expect(raceStore.phase).toBe(RacePhase.PAUSED);

		routeWebsocketEvent(
			create(WebsocketEventSchema, { eventId: EventID.EVENT_RACE_RESUME }),
		);
		expect(raceStore.phase).toBe(RacePhase.RACING);

		routeWebsocketEvent(
			create(WebsocketEventSchema, { eventId: EventID.EVENT_RACE_FINISH }),
		);
		expect(raceStore.phase).toBe(RacePhase.OVERTIME);

		routeWebsocketEvent(
			create(WebsocketEventSchema, { eventId: EventID.EVENT_RACE_STOP }),
		);
		expect(raceStore.phase).toBe(RacePhase.STOPPED);
	});
});
