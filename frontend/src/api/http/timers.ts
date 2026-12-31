import { create, fromBinary, toBinary } from "@bufbuild/protobuf";
import {
	ActiveTimersSchema,
	CreateTimerRequestSchema,
	CreateTimerResponseSchema,
	RegisteredTimersSchema,
	ReorderTimersRequestSchema,
} from "@/protobuf/http_pb";
import {
	type UIFormSchema,
	UIFormSchemaSchema,
	type UIFormSubmission,
} from "@/protobuf/ui_pb";
import {
	deleteVoid,
	fetchProtobuf,
	postProtobuf,
	putProtobuf,
	type HttpRequestOptions,
} from "./client";

/** Metadata describing a registered timer interface type. */
export interface RegisteredTimer {
	readonly uid: string;
	readonly displayNameKey: string;
	readonly descriptionKey: string | undefined;
}

/** Snapshot of an active timer instance managed by the server. */
export interface ActiveTimer {
	readonly id: string;
	readonly uid: string;
	readonly displayNameKey: string;
	readonly index: number;
	readonly connectionStatus: string;
	readonly nodeCount: number;
}

/**
 * Fetches all registered timer interface types.
 *
 * @throws {HttpApiError} When the request fails or the user lacks `READ_TIMERS`.
 */
export async function getRegisteredTimers(
	options?: HttpRequestOptions,
): Promise<readonly RegisteredTimer[]> {
	const wire = await fetchProtobuf(
		"/api/timers/registered",
		(bytes) => fromBinary(RegisteredTimersSchema, bytes),
		options,
	);
	return wire.timers.map((timer) => ({
		uid: timer.uid,
		displayNameKey: timer.displayNameKey,
		descriptionKey: timer.descriptionKey,
	}));
}

/**
 * Fetches the transient `UIFormSchema` for creating a timer of type `uid`.
 *
 * @throws {HttpApiError} When the request fails or `uid` is not registered (404).
 */
export async function getTimerConfigForm(
	uid: string,
	options?: HttpRequestOptions,
): Promise<UIFormSchema> {
	return fetchProtobuf(
		`/api/timers/registered/${encodeURIComponent(uid)}/config-form`,
		(bytes) => fromBinary(UIFormSchemaSchema, bytes),
		options,
	);
}

/**
 * Fetches ordered snapshots of all active timer instances.
 *
 * @throws {HttpApiError} When the request fails or the user lacks `READ_TIMERS`.
 */
export async function getActiveTimers(
	options?: HttpRequestOptions,
): Promise<readonly ActiveTimer[]> {
	const wire = await fetchProtobuf(
		"/api/timers",
		(bytes) => fromBinary(ActiveTimersSchema, bytes),
		options,
	);
	return wire.timers.map((timer) => ({
		id: timer.id,
		uid: timer.uid,
		displayNameKey: timer.displayNameKey,
		index: timer.index,
		connectionStatus: timer.connectionStatus,
		nodeCount: timer.nodeCount,
	}));
}

/**
 * Creates and starts a new timer instance with validated `config` values.
 *
 * @returns The assigned timer instance UUID string.
 * @throws {HttpApiError} When validation fails (422) or `uid` is unknown (404).
 */
export async function createTimer(
	uid: string,
	config: UIFormSubmission,
	options?: HttpRequestOptions,
): Promise<string> {
	const payload = create(CreateTimerRequestSchema, { uid, config });
	const response = await postProtobuf(
		"/api/timers",
		toBinary(CreateTimerRequestSchema, payload),
		undefined,
		options,
	);
	const buffer = await response.arrayBuffer();
	return fromBinary(CreateTimerResponseSchema, new Uint8Array(buffer)).id;
}

/**
 * Removes and shuts down an active timer instance.
 *
 * @throws {HttpApiError} When the timer is not found (404) or unauthorized (403).
 */
export async function removeTimer(
	id: string,
	options?: HttpRequestOptions,
): Promise<void> {
	await deleteVoid(`/api/timers/${encodeURIComponent(id)}`, undefined, options);
}

/**
 * Reorders active timer instances to match `timerIds`.
 *
 * @throws {HttpApiError} When the permutation is invalid (422) or unauthorized (403).
 */
export async function reorderTimers(
	timerIds: readonly string[],
	options?: HttpRequestOptions,
): Promise<void> {
	const payload = create(ReorderTimersRequestSchema, {
		timerIds: [...timerIds],
	});
	await putProtobuf(
		"/api/timers/order",
		toBinary(ReorderTimersRequestSchema, payload),
		undefined,
		options,
	);
}
