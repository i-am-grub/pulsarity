<script setup lang="ts">
	import { type ComputedRef } from "vue";
	import { useUIElementStore } from "@/stores/ui_elements";
	import { computed } from "vue";
	import type { pulsarity } from "@/protobuf/pulsarity_pb";

	const uiStore = useUIElementStore();

	const props = defineProps<{
		id: number;
	}>();

	const date_id = "date_" + props.id.toString();

	const fieldData: ComputedRef<pulsarity.ui.UIValueField | undefined> =
		computed(() => uiStore.valueFields.get(props.id));

	const date: ComputedRef<string> = computed(() => {
		return new Date(
			((fieldData.value?.datetime?.seconds as number) || 0) * 1000,
		).toLocaleDateString("sv-SE");
	});
</script>

<template>
	<label :for="date_id">{{ fieldData?.description || "" }}</label>
	<input :id="date_id" type="date" :value="date" />
</template>
