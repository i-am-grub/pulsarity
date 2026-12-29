/**
 * Optional settings for HTTP API requests.
 */
export interface HttpRequestOptions {
	readonly signal?: AbortSignal;
}

/**
 * Machine-readable error codes thrown by HTTP API helpers.
 */
export const HttpErrorCode = {
	INVALID_CREDENTIALS: "invalid_credentials",
	PASSWORD_UNCHANGED: "password_unchanged",
	INVALID_OLD_PASSWORD: "invalid_old_password",
	HTTP_ERROR: "http_error",
} as const;

export type HttpErrorCode = (typeof HttpErrorCode)[keyof typeof HttpErrorCode];

/**
 * Error thrown when an HTTP API request fails or returns a non-OK status.
 */
export class HttpApiError extends Error {
	readonly code: HttpErrorCode;
	readonly status: number;

	constructor(code: HttpErrorCode, status: number, message: string) {
		super(message);
		this.name = "HttpApiError";
		this.code = code;
		this.status = status;
	}
}

export interface StatusErrorEntry {
	readonly code: HttpErrorCode;
	readonly message: string;
}

async function throwIfNotOk(
	response: Response,
	statusErrors?: Readonly<Record<number, StatusErrorEntry>>,
): Promise<void> {
	const mapped = statusErrors?.[response.status];
	if (mapped) {
		throw new HttpApiError(mapped.code, response.status, mapped.message);
	}

	if (!response.ok) {
		throw new HttpApiError(
			HttpErrorCode.HTTP_ERROR,
			response.status,
			await response.text(),
		);
	}
}

export async function fetchVoid(
	url: string,
	options?: HttpRequestOptions,
): Promise<void> {
	const response = await fetch(url, { signal: options?.signal });
	await throwIfNotOk(response);
}

export async function fetchProtobuf<T>(
	url: string,
	decode: (bytes: Uint8Array) => T,
	options?: HttpRequestOptions,
): Promise<T> {
	const response = await fetch(url, { signal: options?.signal });
	await throwIfNotOk(response);

	const buffer = await response.arrayBuffer();
	return decode(new Uint8Array(buffer));
}

export async function fetchOptionalProtobuf<T>(
	url: string,
	decode: (bytes: Uint8Array) => T,
	options?: HttpRequestOptions,
): Promise<T | null> {
	const response = await fetch(url, { signal: options?.signal });
	await throwIfNotOk(response);

	if (response.status === 204) {
		return null;
	}

	const buffer = await response.arrayBuffer();
	return decode(new Uint8Array(buffer));
}

export async function postVoid(
	url: string,
	statusErrors?: Readonly<Record<number, StatusErrorEntry>>,
	options?: HttpRequestOptions,
): Promise<void> {
	const response = await fetch(url, {
		method: "POST",
		signal: options?.signal,
	});
	await throwIfNotOk(response, statusErrors);
}

export async function postProtobuf(
	url: string,
	bodyBytes: Uint8Array,
	statusErrors?: Readonly<Record<number, StatusErrorEntry>>,
	options?: HttpRequestOptions,
): Promise<Response> {
	const response = await fetch(url, {
		method: "POST",
		headers: { "Content-Type": "application/x-protobuf" },
		body: new Uint8Array(bodyBytes),
		signal: options?.signal,
	});
	await throwIfNotOk(response, statusErrors);
	return response;
}

export async function putProtobuf(
	url: string,
	bodyBytes: Uint8Array,
	statusErrors?: Readonly<Record<number, StatusErrorEntry>>,
	options?: HttpRequestOptions,
): Promise<Response> {
	const response = await fetch(url, {
		method: "PUT",
		headers: { "Content-Type": "application/x-protobuf" },
		body: new Uint8Array(bodyBytes),
		signal: options?.signal,
	});
	await throwIfNotOk(response, statusErrors);
	return response;
}

export async function deleteVoid(
	url: string,
	statusErrors?: Readonly<Record<number, StatusErrorEntry>>,
	options?: HttpRequestOptions,
): Promise<void> {
	const response = await fetch(url, {
		method: "DELETE",
		signal: options?.signal,
	});
	await throwIfNotOk(response, statusErrors);
}

export function buildCursorUrl(
	basePath: string,
	idCursor: number,
	limit: number,
): string {
	const params = new URLSearchParams({
		cursor: String(idCursor),
		limit: String(limit),
	});
	return `${basePath}?${params.toString()}`;
}
