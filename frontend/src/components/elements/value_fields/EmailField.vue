<script setup lang="ts">
	import { type ComputedRef } from "vue";
	import { useUIElementStore } from "@/stores/ui_elements";
	import { computed } from "vue";
	import type { pulsarity } from "@/protobuf/pulsarity_pb";

	const uiStore = useUIElementStore();

	const props = defineProps<{
		id: number;
	}>();

	const email_id = "email_" + props.id.toString();

	const fieldData: ComputedRef<pulsarity.ui.UIValueField | undefined> =
		computed(() => uiStore.valueFields.get(props.id));
</script>

<template>
	<label :for="email_id">{{ fieldData?.description || "" }}</label>
	<input :id="email_id" type="email" :value="fieldData?.text || ''" />
</template>
