import { create, fromBinary, toBinary } from "@bufbuild/protobuf";
import { describe, expect, it, vi } from "vitest";
import {
	ActiveTimerSchema,
	ActiveTimersSchema,
	CreateTimerRequestSchema,
	CreateTimerResponseSchema,
	RegisteredTimerSchema,
	RegisteredTimersSchema,
	ReorderTimersRequestSchema,
} from "@/protobuf/http_pb";
import {
	FieldType,
	TextFieldDataSchema,
	UIFormEntrySchema,
	UIFormFieldSchema,
	UIFormSchemaSchema,
	UIFormSubmissionSchema,
	UIFormValueSchema,
	UIValueFieldSchema,
} from "@/protobuf/ui_pb";
import {
	createTimer,
	getActiveTimers,
	getRegisteredTimers,
	getTimerConfigForm,
	removeTimer,
	reorderTimers,
} from "./timers";

function protobufResponse(bytes: Uint8Array, status = 200): Response {
	return new Response(new Uint8Array(bytes), {
		status,
		headers: { "Content-Type": "application/x-protobuf" },
	});
}

describe("api/http/timers", () => {
	it("fetches and normalizes registered timers", async () => {
		const wire = create(RegisteredTimersSchema, {
			timers: [
				create(RegisteredTimerSchema, {
					uid: "demo",
					displayNameKey: "demo_plugin:timer_name",
					descriptionKey: "demo_plugin:timer_desc",
				}),
			],
		});
		const fetchMock = vi
			.fn<typeof fetch>()
			.mockResolvedValueOnce(
				protobufResponse(toBinary(RegisteredTimersSchema, wire)),
			);
		vi.stubGlobal("fetch", fetchMock);

		const result = await getRegisteredTimers();
		expect(fetchMock).toHaveBeenCalledWith("/api/timers/registered", {
			signal: undefined,
		});
		expect(result).toStrictEqual([
			{
				uid: "demo",
				displayNameKey: "demo_plugin:timer_name",
				descriptionKey: "demo_plugin:timer_desc",
			},
		]);
	});

	it("fetches a timer config UIFormSchema with encoded uid", async () => {
		const wire = create(UIFormSchemaSchema, {
			fields: [
				create(UIFormFieldSchema, {
					name: "port",
					field: create(UIValueFieldSchema, {
						elementId: 0,
						visible: true,
						fieldType: FieldType.TEXT,
						label: { value: { case: "literal", value: "Port" } },
						value: {
							case: "text",
							value: create(TextFieldDataSchema, { value: "/dev/ttyUSB0" }),
						},
					}),
				}),
			],
		});
		const fetchMock = vi
			.fn<typeof fetch>()
			.mockResolvedValueOnce(
				protobufResponse(toBinary(UIFormSchemaSchema, wire)),
			);
		vi.stubGlobal("fetch", fetchMock);

		const schema = await getTimerConfigForm("serial/usb");
		expect(fetchMock).toHaveBeenCalledWith(
			"/api/timers/registered/serial%2Fusb/config-form",
			{ signal: undefined },
		);
		expect(schema.fields[0]?.name).toBe("port");
	});

	it("fetches active timers", async () => {
		const wire = create(ActiveTimersSchema, {
			timers: [
				create(ActiveTimerSchema, {
					id: "abc-123",
					uid: "demo",
					displayNameKey: "demo_plugin:timer_name",
					index: 0,
					connectionStatus: "CONNECTED",
					nodeCount: 4,
				}),
			],
		});
		const fetchMock = vi
			.fn<typeof fetch>()
			.mockResolvedValueOnce(
				protobufResponse(toBinary(ActiveTimersSchema, wire)),
			);
		vi.stubGlobal("fetch", fetchMock);

		const active = await getActiveTimers();
		expect(active).toStrictEqual([
			{
				id: "abc-123",
				uid: "demo",
				displayNameKey: "demo_plugin:timer_name",
				index: 0,
				connectionStatus: "CONNECTED",
				nodeCount: 4,
			},
		]);
	});

	it("encodes CreateTimerRequest and decodes CreateTimerResponse", async () => {
		const fetchMock = vi
			.fn<typeof fetch>()
			.mockResolvedValueOnce(
				protobufResponse(
					toBinary(
						CreateTimerResponseSchema,
						create(CreateTimerResponseSchema, { id: "new-uuid" }),
					),
					201,
				),
			);
		vi.stubGlobal("fetch", fetchMock);

		const submission = create(UIFormSubmissionSchema, {
			entries: [
				create(UIFormEntrySchema, {
					name: "port",
					value: create(UIFormValueSchema, {
						value: { case: "text", value: "/dev/ttyUSB0" },
					}),
				}),
			],
		});

		const id = await createTimer("demo", submission);
		expect(id).toBe("new-uuid");

		const [url, init] = fetchMock.mock.calls[0] ?? [];
		expect(url).toBe("/api/timers");
		expect(init?.method).toBe("POST");
		const decoded = fromBinary(
			CreateTimerRequestSchema,
			init?.body as Uint8Array,
		);
		expect(decoded.uid).toBe("demo");
		expect(decoded.config?.entries[0]?.name).toBe("port");
	});

	it("sends DELETE for removeTimer and PUT for reorderTimers", async () => {
		const fetchMock = vi
			.fn<typeof fetch>()
			.mockResolvedValueOnce(new Response(null, { status: 204 }))
			.mockResolvedValueOnce(new Response(null, { status: 204 }));
		vi.stubGlobal("fetch", fetchMock);

		await removeTimer("id-1");
		expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/timers/id-1");
		expect(fetchMock.mock.calls[0]?.[1]?.method).toBe("DELETE");

		await reorderTimers(["id-2", "id-1"]);
		const [url, init] = fetchMock.mock.calls[1] ?? [];
		expect(url).toBe("/api/timers/order");
		expect(init?.method).toBe("PUT");
		const decoded = fromBinary(
			ReorderTimersRequestSchema,
			init?.body as Uint8Array,
		);
		expect(decoded.timerIds).toStrictEqual(["id-2", "id-1"]);
	});
});
