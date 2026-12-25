<script setup lang="ts">
	import { type ComputedRef } from "vue";
	import { useUIElementStore } from "@/stores/ui_elements";
	import { computed } from "vue";
	import type { pulsarity } from "@/protobuf/pulsarity_pb";

	const uiStore = useUIElementStore();

	const props = defineProps<{
		id: number;
	}>();

	const ckbx_id = "ckbx_" + props.id.toString();

	const fieldData: ComputedRef<pulsarity.ui.UIValueField | undefined> =
		computed(() => uiStore.valueFields.get(props.id));
</script>

<template>
	<label :for="ckbx_id">{{ fieldData?.description || "" }}</label>
	<input
		:id="ckbx_id"
		type="checkbox"
		:value="fieldData?.boolean?.valueOf() || false"
		:checked="fieldData?.boolean?.valueOf() || false"
	/>
</template>
