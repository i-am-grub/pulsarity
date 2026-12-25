import { effectScope, type EffectScope } from "vue";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { HttpApiError, HttpErrorCode } from "@/api/http";
import {
	isAbortError,
	toAsyncActionError,
	useAsyncAction,
} from "./useAsyncAction";

function makeNamedError(name: string, message: string): Error {
	const error = new Error(message);
	error.name = name;
	return error;
}

describe("toAsyncActionError", () => {
	it.each([
		{
			label: "HttpApiError (INVALID_CREDENTIALS) preserves code and message",
			input: new HttpApiError(
				HttpErrorCode.INVALID_CREDENTIALS,
				401,
				"Invalid Credentials",
			),
			expected: {
				code: HttpErrorCode.INVALID_CREDENTIALS,
				message: "Invalid Credentials",
			},
		},
		{
			label: "HttpApiError (PASSWORD_UNCHANGED) preserves empty message",
			input: new HttpApiError(HttpErrorCode.PASSWORD_UNCHANGED, 400, ""),
			expected: {
				code: HttpErrorCode.PASSWORD_UNCHANGED,
				message: "",
			},
		},
		{
			label: "generic Error maps to HTTP_ERROR",
			input: new Error("network down"),
			expected: {
				code: HttpErrorCode.HTTP_ERROR,
				message: "network down",
			},
		},
		{
			label: "Error with empty message maps to HTTP_ERROR with empty message",
			input: new Error(""),
			expected: {
				code: HttpErrorCode.HTTP_ERROR,
				message: "",
			},
		},
		{
			label: "non-Error string maps to HTTP_ERROR",
			input: "plain failure",
			expected: {
				code: HttpErrorCode.HTTP_ERROR,
				message: "plain failure",
			},
		},
		{
			label: "empty string maps to HTTP_ERROR with empty message",
			input: "",
			expected: {
				code: HttpErrorCode.HTTP_ERROR,
				message: "",
			},
		},
		{
			label: "null stringifies to HTTP_ERROR",
			input: null,
			expected: {
				code: HttpErrorCode.HTTP_ERROR,
				message: "null",
			},
		},
		{
			label: "undefined stringifies to HTTP_ERROR",
			input: undefined,
			expected: {
				code: HttpErrorCode.HTTP_ERROR,
				message: "undefined",
			},
		},
		{
			label: "numeric 0 stringifies to HTTP_ERROR",
			input: 0,
			expected: {
				code: HttpErrorCode.HTTP_ERROR,
				message: "0",
			},
		},
		{
			label: "boolean false stringifies to HTTP_ERROR",
			input: false,
			expected: {
				code: HttpErrorCode.HTTP_ERROR,
				message: "false",
			},
		},
		{
			label: "plain object stringifies to HTTP_ERROR",
			input: { detail: "boom" },
			expected: {
				code: HttpErrorCode.HTTP_ERROR,
				message: "[object Object]",
			},
		},
	])("$label", ({ input, expected }) => {
		expect(toAsyncActionError(input)).toStrictEqual(expected);
	});
});

describe("isAbortError", () => {
	it.each([
		{
			label: "DOMException with name AbortError",
			input: new DOMException("Aborted", "AbortError"),
			expected: true,
		},
		{
			label: "DOMException with empty message and name AbortError",
			input: new DOMException("", "AbortError"),
			expected: true,
		},
		{
			label: "DOMException with different name",
			input: new DOMException("Other", "NotAllowedError"),
			expected: false,
		},
		{ label: "plain Error", input: new Error("AbortError"), expected: false },
		{
			label: "Error whose name is AbortError (not DOMException)",
			input: makeNamedError("AbortError", "Aborted"),
			expected: false,
		},
		{
			label: "duck-typed object with name AbortError",
			input: { name: "AbortError" },
			expected: false,
		},
		{ label: "string", input: "AbortError", expected: false },
		{ label: "null", input: null, expected: false },
		{ label: "undefined", input: undefined, expected: false },
	])("returns $expected for $label", ({ input, expected }) => {
		expect(isAbortError(input)).toBe(expected);
	});
});

describe("useAsyncAction", () => {
	let scope: EffectScope;

	beforeEach(() => {
		scope = effectScope();
	});

	afterEach(() => {
		scope.stop();
	});

	function createInScope<Args extends readonly unknown[]>(
		action: (...args: Args) => Promise<void>,
	) {
		const result = scope.run(() => useAsyncAction(action));
		if (!result) {
			throw new Error("Expected effectScope to return composable instance");
		}
		return result;
	}

	it("tracks loading state, forwards arguments, and returns true on success", async () => {
		let receivedArg = "";
		let resolveAction: (() => void) | undefined;
		const { isLoading, error, errorMessage, run } = createInScope(
			(value: string) =>
				new Promise<void>((resolve) => {
					receivedArg = value;
					resolveAction = resolve;
				}),
		);

		expect(isLoading.value).toBe(false);
		expect(error.value).toBeNull();
		expect(errorMessage.value).toBe("");

		const pending = run("hello");
		expect(isLoading.value).toBe(true);
		expect(receivedArg).toBe("hello");

		resolveAction?.();
		await expect(pending).resolves.toBe(true);
		expect(isLoading.value).toBe(false);
		expect(error.value).toBeNull();
	});

	it("records normalized errors on failure and clears them via clearError() or retry", async () => {
		let shouldFail = true;
		const { isLoading, error, errorMessage, run, clearError } = createInScope(
			() =>
				shouldFail
					? Promise.reject(
							new HttpApiError(HttpErrorCode.PASSWORD_UNCHANGED, 400, "Same"),
						)
					: Promise.resolve(),
		);

		await expect(run()).resolves.toBe(false);
		expect(isLoading.value).toBe(false);
		expect(error.value).toStrictEqual({
			code: HttpErrorCode.PASSWORD_UNCHANGED,
			message: "Same",
		});
		expect(errorMessage.value).toBe("Same");

		clearError();
		expect(error.value).toBeNull();
		expect(errorMessage.value).toBe("");

		// Retrying after a failure clears the prior error
		await run();
		expect(error.value).not.toBeNull();
		shouldFail = false;
		await expect(run()).resolves.toBe(true);
		expect(error.value).toBeNull();
	});

	it("returns false without setting error state on AbortError", async () => {
		const { isLoading, error, run } = createInScope(() =>
			Promise.reject(new DOMException("Aborted", "AbortError")),
		);

		await expect(run()).resolves.toBe(false);
		expect(isLoading.value).toBe(false);
		expect(error.value).toBeNull();
	});
});
