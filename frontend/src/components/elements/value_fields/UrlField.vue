<script setup lang="ts">
	import { type ComputedRef } from "vue";
	import { useUIElementStore } from "@/stores/ui_elements";
	import { computed } from "vue";
	import type { pulsarity } from "@/protobuf/pulsarity_pb";

	const uiStore = useUIElementStore();

	const props = defineProps<{
		id: number;
	}>();

	const url_id = "url_" + props.id.toString();

	const fieldData: ComputedRef<pulsarity.ui.UIValueField | undefined> =
		computed(() => uiStore.valueFields.get(props.id));
</script>

<template>
	<label :for="url_id">{{ fieldData?.description || "" }}</label>
	<input :id="url_id" type="url" :value="fieldData?.text || ''" />
</template>
