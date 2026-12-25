<script setup lang="ts">
	import { type ComputedRef } from "vue";
	import { useUIElementStore } from "@/stores/ui_elements";
	import { computed } from "vue";
	import type { pulsarity } from "@/protobuf/pulsarity_pb";

	const uiStore = useUIElementStore();

	const props = defineProps<{
		id: number;
	}>();

	const txt_id = "txt_" + props.id.toString();

	const fieldData: ComputedRef<pulsarity.ui.UIValueField | undefined> =
		computed(() => uiStore.valueFields.get(props.id));
</script>

<template>
	<label :for="txt_id">{{ fieldData?.description || "" }}</label>
	<input :id="txt_id" type="text" :value="fieldData?.text || ''" />
</template>
