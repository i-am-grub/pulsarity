import { create } from "@bufbuild/protobuf";
import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { UIElementType } from "@/protobuf/ui_pb";
import { EventID, WebsocketEventSchema } from "@/protobuf/websocket_pb";
import { useUIElementStore } from "@/stores/ui_elements";
import * as wsClient from "./client";
import { initWebsocketRouter, routeWebsocketEvent } from "./router";

const uiHandledEventIds = new Set<number>([
	EventID.EVENT_UI_ELEMENT_UPDATE,
	EventID.EVENT_UI_MAPPING_UPDATE,
]);
const placeholderEventIds = Object.values(EventID).filter(
	(id) => !uiHandledEventIds.has(id),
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
							value: { elementId: 42, visible: true, text: "Live" },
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

		expect(store.markdownFields.get(42)?.text).toBe("Live");
		expect(store.elementTreeMapping.get("timers")).toStrictEqual([7]);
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
	it("registers routeWebsocketEvent as the WebSocket client event dispatcher", () => {
		const setDispatcherSpy = vi
			.spyOn(wsClient, "setEventDispatcher")
			.mockImplementation(() => undefined);

		initWebsocketRouter();

		expect(setDispatcherSpy).toHaveBeenCalledWith(routeWebsocketEvent);
	});
});
