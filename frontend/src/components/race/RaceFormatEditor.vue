<!-- Create and edit RaceFormat records with ruleset-specific SchemaForm fields -->

<script setup lang="ts">
	import { create } from "@bufbuild/protobuf";
	import {
		computed,
		onMounted,
		onUnmounted,
		reactive,
		ref,
		shallowRef,
		useId,
	} from "vue";
	import {
		createRaceFormat,
		getRaceFormatForm,
		getRaceFormats,
		getRegisteredRulesets,
		getRulesetForm,
		HttpApiError,
		updateRaceFormat,
		type RaceFormat,
		type RegisteredRuleset,
	} from "@/api/http";
	import SchemaForm from "@/components/elements/SchemaForm.vue";
	import { isAbortError, useAsyncAction } from "@/composables/useAsyncAction";
	import { useLocalizedMessage } from "@/i18n";
	import {
		type UIFormSchema,
		UIFormSchemaSchema,
		type UIFormSubmission,
	} from "@/protobuf/ui_pb";

	const { translateMessage } = useLocalizedMessage();

	const nameInputId = useId();
	const rulesetInputId = useId();
	const rulesetDescriptionId = useId();
	const stageTimeInputId = useId();
	const randomDelayInputId = useId();
	const unlimitedTimeInputId = useId();
	const raceTimeInputId = useId();
	const overtimeInputId = useId();

	const formats = shallowRef<readonly RaceFormat[]>([]);
	const rulesets = shallowRef<readonly RegisteredRuleset[]>([]);
	const editingId = ref<number | null>(null);
	const formSchema = shallowRef<UIFormSchema>(create(UIFormSchemaSchema));

	const isLoadingInitial = ref(false);
	const isLoadingSchema = ref(false);
	const loadError = ref("");

	const coreForm = reactive({
		name: "",
		rulesetId: "",
		stageTimeSec: 3,
		randomStageDelay: 2,
		unlimitedTime: false,
		raceTimeSec: 60,
		overtimeSec: 0,
	});

	const rulesetsByUid = computed(
		() => new Map(rulesets.value.map((ruleset) => [ruleset.uid, ruleset])),
	);

	const selectedRulesetMeta = computed(() =>
		rulesetsByUid.value.get(coreForm.rulesetId),
	);

	const selectedRulesetDescription = computed(() =>
		translateMessage(selectedRulesetMeta.value?.descriptionKey),
	);

	const submitLabel = computed(() =>
		editingId.value === null ? "Create Race Format" : "Save Race Format",
	);

	function rulesetDisplayName(uid: string): string {
		const meta = rulesetsByUid.value.get(uid);
		if (!meta) {
			return uid;
		}
		return translateMessage(meta.displayNameKey, meta.uid);
	}

	const {
		isLoading: isSaving,
		errorMessage: saveError,
		run: runSave,
		clearError: clearSaveError,
	} = useAsyncAction(async (customFields: UIFormSubmission) => {
		const payload = {
			name: coreForm.name,
			stageTimeSec: coreForm.stageTimeSec,
			randomStageDelay: coreForm.randomStageDelay,
			unlimitedTime: coreForm.unlimitedTime,
			raceTimeSec: coreForm.raceTimeSec,
			overtimeSec: coreForm.overtimeSec,
			rulesetId: coreForm.rulesetId,
			customFields,
		};
		const saved =
			editingId.value === null
				? await createRaceFormat(payload)
				: await updateRaceFormat(editingId.value, payload);
		editingId.value = saved.id;
		formats.value = await getRaceFormats();
	});

	let initialController: AbortController | null = null;
	let schemaController: AbortController | null = null;

	async function loadRulesetSchema(uid: string): Promise<void> {
		schemaController?.abort();
		clearSaveError();
		if (!uid) {
			formSchema.value = create(UIFormSchemaSchema);
			return;
		}
		const controller = new AbortController();
		schemaController = controller;
		isLoadingSchema.value = true;
		try {
			formSchema.value = await getRulesetForm(uid, {
				signal: controller.signal,
			});
		} catch (error) {
			if (!isAbortError(error)) {
				loadError.value =
					error instanceof HttpApiError && error.message
						? error.message
						: "Failed to load ruleset fields";
			}
		} finally {
			if (schemaController === controller) {
				isLoadingSchema.value = false;
			}
		}
	}

	async function loadExistingFormatSchema(id: number): Promise<void> {
		schemaController?.abort();
		clearSaveError();
		const controller = new AbortController();
		schemaController = controller;
		isLoadingSchema.value = true;
		try {
			formSchema.value = await getRaceFormatForm(id, {
				signal: controller.signal,
			});
		} catch (error) {
			if (!isAbortError(error)) {
				loadError.value =
					error instanceof HttpApiError && error.message
						? error.message
						: "Failed to load race format fields";
			}
		} finally {
			if (schemaController === controller) {
				isLoadingSchema.value = false;
			}
		}
	}

	function startCreate(): void {
		editingId.value = null;
		loadError.value = "";
		clearSaveError();
		coreForm.name = "";
		coreForm.stageTimeSec = 3;
		coreForm.randomStageDelay = 2;
		coreForm.unlimitedTime = false;
		coreForm.raceTimeSec = 60;
		coreForm.overtimeSec = 0;
		const defaultRuleset = rulesets.value[0]?.uid ?? "";
		coreForm.rulesetId = defaultRuleset;
		void loadRulesetSchema(defaultRuleset);
	}

	function startEdit(format: RaceFormat): void {
		editingId.value = format.id;
		loadError.value = "";
		clearSaveError();
		coreForm.name = format.name;
		coreForm.stageTimeSec = format.stageTimeSec;
		coreForm.randomStageDelay = format.randomStageDelay;
		coreForm.unlimitedTime = format.unlimitedTime;
		coreForm.raceTimeSec = format.raceTimeSec;
		coreForm.overtimeSec = format.overtimeSec;
		coreForm.rulesetId = format.rulesetId;
		void loadExistingFormatSchema(format.id);
	}

	function onRulesetChange(event: Event): void {
		const uid = (event.target as HTMLSelectElement).value;
		coreForm.rulesetId = uid;
		void loadRulesetSchema(uid);
	}

	async function handleSubmit(customFields: UIFormSubmission): Promise<void> {
		await runSave(customFields);
	}

	onMounted(async () => {
		const controller = new AbortController();
		initialController = controller;
		isLoadingInitial.value = true;
		loadError.value = "";
		try {
			const [loadedFormats, loadedRulesets] = await Promise.all([
				getRaceFormats({ signal: controller.signal }),
				getRegisteredRulesets({ signal: controller.signal }),
			]);
			formats.value = loadedFormats;
			rulesets.value = loadedRulesets;
			const firstRuleset = loadedRulesets[0];
			if (firstRuleset) {
				coreForm.rulesetId = firstRuleset.uid;
				await loadRulesetSchema(firstRuleset.uid);
			}
		} catch (error) {
			if (!isAbortError(error)) {
				loadError.value =
					error instanceof HttpApiError && error.message
						? error.message
						: "Failed to load race formats";
			}
		} finally {
			if (initialController === controller) {
				isLoadingInitial.value = false;
			}
		}
	});

	onUnmounted(() => {
		initialController?.abort();
		initialController = null;
		schemaController?.abort();
		schemaController = null;
	});
</script>

<template>
	<section class="race-format-editor" aria-label="Race Formats">
		<header class="race-format-editor__header">
			<h2>Race Formats</h2>
			<button type="button" @click="startCreate">New Race Format</button>
		</header>

		<p v-if="isLoadingInitial" role="status">Loading race formats…</p>
		<p v-else-if="loadError" role="alert">{{ loadError }}</p>

		<ul v-if="formats.length > 0" class="race-format-editor__list">
			<li
				v-for="format in formats"
				:key="format.id"
				class="race-format-editor__item"
			>
				<span
					>{{ format.name }} ({{ rulesetDisplayName(format.rulesetId) }})</span
				>
				<button type="button" @click="startEdit(format)">Edit</button>
			</li>
		</ul>

		<p v-if="isLoadingSchema" role="status">Loading ruleset fields…</p>
		<SchemaForm
			v-else
			:schema="formSchema"
			:disabled="isSaving"
			:form-error="saveError ?? ''"
			:submit-label="submitLabel"
			@submit="handleSubmit"
		>
			<template #header>
				<fieldset class="race-format-editor__core">
					<legend>
						{{ editingId === null ? "New Race Format" : "Edit Race Format" }}
					</legend>

					<div class="value-field">
						<label :for="nameInputId">Name</label>
						<input
							:id="nameInputId"
							v-model="coreForm.name"
							type="text"
							maxlength="80"
							required
							:disabled="isSaving"
						/>
					</div>

					<div class="value-field">
						<label :for="rulesetInputId">Ruleset</label>
						<select
							:id="rulesetInputId"
							:value="coreForm.rulesetId"
							:aria-describedby="
								selectedRulesetDescription ? rulesetDescriptionId : undefined
							"
							required
							:disabled="isSaving"
							@change="onRulesetChange"
						>
							<option
								v-for="ruleset in rulesets"
								:key="ruleset.uid"
								:value="ruleset.uid"
							>
								{{ translateMessage(ruleset.displayNameKey, ruleset.uid) }}
							</option>
						</select>
						<p
							v-if="selectedRulesetDescription"
							:id="rulesetDescriptionId"
							class="race-format-editor__ruleset-description"
						>
							{{ selectedRulesetDescription }}
						</p>
					</div>

					<div class="value-field">
						<label :for="stageTimeInputId">Stage Time (sec)</label>
						<input
							:id="stageTimeInputId"
							v-model.number="coreForm.stageTimeSec"
							type="number"
							inputmode="numeric"
							min="0"
							step="1"
							:disabled="isSaving"
						/>
					</div>

					<div class="value-field">
						<label :for="randomDelayInputId">Random Stage Delay (ms)</label>
						<input
							:id="randomDelayInputId"
							v-model.number="coreForm.randomStageDelay"
							type="number"
							inputmode="numeric"
							min="0"
							step="1"
							:disabled="isSaving"
						/>
					</div>

					<div class="value-field">
						<label :for="unlimitedTimeInputId">Unlimited Time</label>
						<input
							:id="unlimitedTimeInputId"
							v-model="coreForm.unlimitedTime"
							type="checkbox"
							:disabled="isSaving"
						/>
					</div>

					<div class="value-field">
						<label :for="raceTimeInputId">Race Time (sec)</label>
						<input
							:id="raceTimeInputId"
							v-model.number="coreForm.raceTimeSec"
							type="number"
							inputmode="numeric"
							min="0"
							step="1"
							:disabled="isSaving || coreForm.unlimitedTime"
						/>
					</div>

					<div class="value-field">
						<label :for="overtimeInputId">Overtime (sec)</label>
						<input
							:id="overtimeInputId"
							v-model.number="coreForm.overtimeSec"
							type="number"
							inputmode="numeric"
							min="-1"
							step="1"
							:disabled="isSaving || coreForm.unlimitedTime"
						/>
					</div>
				</fieldset>
			</template>
		</SchemaForm>
	</section>
</template>

<style scoped>
	.race-format-editor {
		display: flex;
		flex-direction: column;
		gap: 1rem;
	}

	.race-format-editor__header {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem;
	}

	.race-format-editor__list {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
	}

	.race-format-editor__item {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem;
		padding: 0.5rem 0.75rem;
		border: 1px solid
			light-dark(
				hsl(var(--hue_0), var(--sat_0), var(--lum_0_high)),
				hsl(var(--hue_0), var(--sat_0), var(--lum_0_low))
			);
	}

	.race-format-editor__core {
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
	}

	.race-format-editor__ruleset-description {
		margin: 0;
		font-size: 0.875rem;
	}
</style>
