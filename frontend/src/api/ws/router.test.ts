import { create } from "@bufbuild/protobuf";
import { describe, expect, it, vi } from "vitest";
import { EventID, WebsocketEventSchema } from "@/protobuf/websocket_pb";
import * as wsClient from "./client";
import { initWebsocketRouter, routeWebsocketEvent } from "./router";

const allEventIds = Object.values(EventID);

describe("routeWebsocketEvent", () => {
	it.each(allEventIds)(
		"dispatches registered EventID %i without warning or throwing",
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
