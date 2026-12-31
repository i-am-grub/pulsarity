<script setup lang="ts">
	import {
		computed,
		onMounted,
		onUnmounted,
		ref,
		shallowRef,
		useId,
		useTemplateRef,
		watch,
	} from "vue";
	import {
		createTimer,
		getActiveTimers,
		getRegisteredTimers,
		getTimerConfigForm,
		HttpApiError,
		removeTimer,
		reorderTimers,
		type ActiveTimer,
		type RegisteredTimer,
	} from "@/api/http";
	import ElementTreeContainer from "@/components/elements/ElementTreeContainer.vue";
	import SchemaForm from "@/components/elements/SchemaForm.vue";
	import { isAbortError, useAsyncAction } from "@/composables/useAsyncAction";
	import { useLocalizedMessage } from "@/i18n";
	import type { UIFormSchema, UIFormSubmission } from "@/protobuf/ui_pb";
	import { useUIElementStore } from "@/stores/ui_elements";

	const { translateMessage } = useLocalizedMessage();

	const headingId = useId();
	const dialogHeadingId = useId();
	const timerTypeSelectId = useId();

	const uiStore = useUIElementStore();
	const addTimerDialog = useTemplateRef<HTMLDialogElement>("addTimerDialog");

	const { isLoading, errorMessage, run } = useAsyncAction(
		(signal: AbortSignal) => uiStore.loadElementsFromServer({ signal }),
	);

	const activeTimers = shallowRef<readonly ActiveTimer[]>([]);
	const actionError = ref("");
	const isMutatingTimer = ref(false);

	const isDialogOpen = ref(false);
	const registeredTimers = shallowRef<readonly RegisteredTimer[]>([]);
	const selectedUid = ref("");
	const configSchema = shallowRef<UIFormSchema | null>(null);
	const isLoadingRegistered = ref(false);
	const isLoadingForm = ref(false);
	const dialogLoadError = ref("");

	const {
		isLoading: isCreating,
		errorMessage: createError,
		run: runCreateTimer,
		clearError: clearCreateError,
	} = useAsyncAction(async (uid: string, submission: UIFormSubmission) => {
		await createTimer(uid, submission);
	});

	const selectedTimerMeta = computed(() =>
		registeredTimers.value.find((timer) => timer.uid === selectedUid.value),
	);

	const selectedTimerDescription = computed(() =>
		translateMessage(selectedTimerMeta.value?.descriptionKey),
	);

	let loadController: AbortController | null = null;
	let activeTimersController: AbortController | null = null;
	let registeredController: AbortController | null = null;
	let formController: AbortController | null = null;

	async function refreshActiveTimers(): Promise<void> {
		activeTimersController?.abort();
		const controller = new AbortController();
		activeTimersController = controller;
		try {
			activeTimers.value = await getActiveTimers({ signal: controller.signal });
		} catch (error) {
			if (!isAbortError(error)) {
				actionError.value =
					error instanceof HttpApiError && error.message
						? error.message
						: "Failed to load active timers";
			}
		}
	}

	async function loadConfigForm(uid: string): Promise<void> {
		formController?.abort();
		configSchema.value = null;
		dialogLoadError.value = "";
		clearCreateError();

		if (!uid) {
			return;
		}

		const controller = new AbortController();
		formController = controller;
		isLoadingForm.value = true;
		try {
			configSchema.value = await getTimerConfigForm(uid, {
				signal: controller.signal,
			});
		} catch (error) {
			if (!isAbortError(error)) {
				dialogLoadError.value =
					error instanceof HttpApiError && error.message
						? error.message
						: "Failed to load timer configuration form";
			}
		} finally {
			if (formController === controller) {
				isLoadingForm.value = false;
			}
		}
	}

	async function openAddTimerDialog(): Promise<void> {
		isDialogOpen.value = true;
		dialogLoadError.value = "";
		clearCreateError();
		configSchema.value = null;
		selectedUid.value = "";

		const dialog = addTimerDialog.value;
		if (dialog) {
			if (typeof dialog.showModal === "function") {
				dialog.showModal();
			} else {
				dialog.setAttribute("open", "");
			}
		}

		registeredController?.abort();
		const controller = new AbortController();
		registeredController = controller;
		isLoadingRegistered.value = true;
		try {
			const timers = await getRegisteredTimers({ signal: controller.signal });
			registeredTimers.value = timers;
			const first = timers[0];
			if (first) {
				selectedUid.value = first.uid;
				await loadConfigForm(first.uid);
			}
		} catch (error) {
			if (!isAbortError(error)) {
				dialogLoadError.value =
					error instanceof HttpApiError && error.message
						? error.message
						: "Failed to load registered timers";
			}
		} finally {
			if (registeredController === controller) {
				isLoadingRegistered.value = false;
			}
		}
	}

	function closeAddTimerDialog(): void {
		registeredController?.abort();
		formController?.abort();
		isDialogOpen.value = false;
		const dialog = addTimerDialog.value;
		if (dialog) {
			if (typeof dialog.close === "function") {
				dialog.close();
			} else {
				dialog.removeAttribute("open");
			}
		}
	}

	function onTimerTypeChange(event: Event): void {
		const uid = (event.target as HTMLSelectElement).value;
		selectedUid.value = uid;
		void loadConfigForm(uid);
	}

	async function handleCreateTimer(
		submission: UIFormSubmission,
	): Promise<void> {
		if (!selectedUid.value) {
			return;
		}
		const ok = await runCreateTimer(selectedUid.value, submission);
		if (ok) {
			closeAddTimerDialog();
			actionError.value = "";
			await refreshActiveTimers();
		}
	}

	async function handleRemoveTimer(id: string): Promise<void> {
		if (isMutatingTimer.value) {
			return;
		}
		isMutatingTimer.value = true;
		actionError.value = "";
		try {
			await removeTimer(id);
			await refreshActiveTimers();
		} catch (error) {
			if (!isAbortError(error)) {
				actionError.value =
					error instanceof HttpApiError && error.message
						? error.message
						: "Failed to remove timer";
			}
		} finally {
			isMutatingTimer.value = false;
		}
	}

	async function handleMoveTimer(
		index: number,
		direction: -1 | 1,
	): Promise<void> {
		const targetIndex = index + direction;
		if (
			isMutatingTimer.value ||
			targetIndex < 0 ||
			targetIndex >= activeTimers.value.length
		) {
			return;
		}

		const ids = activeTimers.value.map((timer) => timer.id);
		const currentId = ids[index];
		const targetId = ids[targetIndex];
		if (currentId === undefined || targetId === undefined) {
			return;
		}

		ids[index] = targetId;
		ids[targetIndex] = currentId;

		isMutatingTimer.value = true;
		actionError.value = "";
		try {
			await reorderTimers(ids);
			await refreshActiveTimers();
		} catch (error) {
			if (!isAbortError(error)) {
				actionError.value =
					error instanceof HttpApiError && error.message
						? error.message
						: "Failed to reorder timers";
			}
		} finally {
			isMutatingTimer.value = false;
		}
	}

	watch(
		() => uiStore.elementTreeMapping.get("timers"),
		() => {
			if (uiStore.isLoaded) {
				void refreshActiveTimers();
			}
		},
	);

	onMounted(() => {
		if (!uiStore.isLoaded) {
			loadController = new AbortController();
			void run(loadController.signal);
		}
		void refreshActiveTimers();
	});

	onUnmounted(() => {
		loadController?.abort();
		loadController = null;
		activeTimersController?.abort();
		activeTimersController = null;
		registeredController?.abort();
		registeredController = null;
		formController?.abort();
		formController = null;
	});
</script>

<template>
	<section class="timer-settings" :aria-labelledby="headingId">
		<header class="timer-settings__header">
			<h1 :id="headingId">Timer Settings</h1>
			<button type="button" @click="openAddTimerDialog">Add Timer</button>
		</header>

		<p v-if="actionError" role="alert">{{ actionError }}</p>

		<section
			v-if="activeTimers.length > 0"
			class="timer-settings__active"
			aria-label="Active Timers"
		>
			<ol class="timer-settings__list">
				<li
					v-for="(timer, index) in activeTimers"
					:key="timer.id"
					class="timer-settings__item"
				>
					<span class="timer-settings__item-title">
						{{ translateMessage(timer.displayNameKey, timer.uid) }} #{{
							timer.index + 1
						}}
					</span>
					<span class="timer-settings__item-status">
						{{ timer.connectionStatus }}
					</span>
					<div class="timer-settings__item-actions">
						<button
							type="button"
							:disabled="isMutatingTimer || index === 0"
							@click="handleMoveTimer(index, -1)"
						>
							Move Up
						</button>
						<button
							type="button"
							:disabled="isMutatingTimer || index === activeTimers.length - 1"
							@click="handleMoveTimer(index, 1)"
						>
							Move Down
						</button>
						<button
							type="button"
							:disabled="isMutatingTimer"
							@click="handleRemoveTimer(timer.id)"
						>
							Remove
						</button>
					</div>
				</li>
			</ol>
		</section>

		<p v-if="isLoading" role="status">Loading timer settings…</p>
		<p v-else-if="errorMessage" role="alert">{{ errorMessage }}</p>
		<ElementTreeContainer v-else element-key="timers" />

		<dialog
			ref="addTimerDialog"
			class="timer-dialog"
			:aria-labelledby="dialogHeadingId"
			@cancel.prevent="closeAddTimerDialog"
		>
			<div v-if="isDialogOpen" class="timer-dialog__body">
				<header class="timer-dialog__header">
					<h2 :id="dialogHeadingId">Add Timer</h2>
					<button type="button" aria-label="Close" @click="closeAddTimerDialog">
						Close
					</button>
				</header>

				<p v-if="isLoadingRegistered" role="status">
					Loading available timers…
				</p>
				<p v-else-if="dialogLoadError" role="alert">{{ dialogLoadError }}</p>
				<p v-else-if="registeredTimers.length === 0">
					No timer interfaces are registered on this server.
				</p>
				<template v-else>
					<div class="timer-dialog__picker">
						<label :for="timerTypeSelectId">Timer Type</label>
						<select
							:id="timerTypeSelectId"
							:value="selectedUid"
							:disabled="isCreating"
							@change="onTimerTypeChange"
						>
							<option
								v-for="timer in registeredTimers"
								:key="timer.uid"
								:value="timer.uid"
							>
								{{ translateMessage(timer.displayNameKey, timer.uid) }}
							</option>
						</select>
						<p v-if="selectedTimerDescription">
							{{ selectedTimerDescription }}
						</p>
					</div>

					<p v-if="isLoadingForm" role="status">Loading configuration…</p>
					<SchemaForm
						v-else-if="configSchema"
						:schema="configSchema"
						:disabled="isCreating"
						:form-error="createError ?? ''"
						submit-label="Add Timer"
						@submit="handleCreateTimer"
					>
						<template #actions>
							<button
								type="button"
								:disabled="isCreating"
								@click="closeAddTimerDialog"
							>
								Cancel
							</button>
						</template>
					</SchemaForm>
				</template>
			</div>
		</dialog>
	</section>
</template>

<style scoped>
	.timer-settings {
		display: flex;
		flex-direction: column;
		gap: 1rem;
	}

	.timer-settings__header {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem;
	}

	.timer-settings__list {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
	}

	.timer-settings__item {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.75rem;
		padding: 0.5rem 0.75rem;
		border: 1px solid
			light-dark(
				hsl(var(--hue_0), var(--sat_0), var(--lum_0_high)),
				hsl(var(--hue_0), var(--sat_0), var(--lum_0_low))
			);
	}

	.timer-settings__item-title {
		font-weight: 600;
	}

	.timer-settings__item-actions {
		margin-inline-start: auto;
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
	}

	.timer-dialog {
		inline-size: min(32rem, calc(100vw - 2rem));
		padding: 1.25rem;
	}

	.timer-dialog__body {
		display: flex;
		flex-direction: column;
		gap: 1rem;
	}

	.timer-dialog__header {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem;
	}

	.timer-dialog__picker {
		display: flex;
		flex-direction: column;
		gap: 0.35rem;
	}
</style>
