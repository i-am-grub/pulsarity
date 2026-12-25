import { computed, shallowRef } from "vue";
import { HttpApiError, HttpErrorCode } from "@/api/http";

/**
 * Normalized error returned by `useAsyncAction`.
 */
export interface AsyncActionError {
	readonly code: HttpErrorCode;
	readonly message: string;
}

/**
 * Convert an unknown thrown value into a normalized `AsyncActionError`.
 */
export function toAsyncActionError(error: unknown): AsyncActionError {
	if (error instanceof HttpApiError) {
		return { code: error.code, message: error.message };
	}
	return {
		code: HttpErrorCode.HTTP_ERROR,
		message: error instanceof Error ? error.message : String(error),
	};
}

/**
 * Return `true` when an error was caused by an aborted `AbortSignal`.
 */
export function isAbortError(error: unknown): boolean {
	return error instanceof DOMException && error.name === "AbortError";
}

/**
 * Manage component-local loading and error state for an async action.
 *
 * @param action - Async callback to execute when `run()` is called.
 * @returns Reactive `isLoading`, `error`, and `errorMessage` state with `run`
 *     (returns `true` on success, `false` on failure) and `clearError`.
 */
export function useAsyncAction<Args extends readonly unknown[]>(
	action: (...args: Args) => Promise<void>,
) {
	const isLoadingState = shallowRef(false);
	const errorState = shallowRef<AsyncActionError | null>(null);

	const isLoading = computed(() => isLoadingState.value);
	const error = computed(() => errorState.value);
	const errorMessage = computed(() => errorState.value?.message ?? "");

	async function run(...args: Args): Promise<boolean> {
		isLoadingState.value = true;
		errorState.value = null;
		try {
			await action(...args);
			return true;
		} catch (err) {
			if (isAbortError(err)) {
				return false;
			}
			errorState.value = toAsyncActionError(err);
			return false;
		} finally {
			isLoadingState.value = false;
		}
	}

	function clearError(): void {
		errorState.value = null;
	}

	return {
		isLoading,
		error,
		errorMessage,
		run,
		clearError,
	};
}
