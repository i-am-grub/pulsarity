<!-- Store-connected container for rendering visible element trees attached to a route -->

<script setup lang="ts">
	import { computed } from "vue";
	import ElementTree from "@/components/elements/ElementTree.vue";
	import { useUIElementStore } from "@/stores/ui_elements";

	const { elementKey = "" } = defineProps<{
		/** Route name or mapping key used to look up root element trees. */
		elementKey?: string;
	}>();

	const uiStore = useUIElementStore();

	const etreeIds = computed<readonly number[]>(() => {
		if (!elementKey) {
			return [];
		}
		const ids = uiStore.elementTreeMapping.get(elementKey) ?? [];
		return ids.filter((id) => uiStore.elementTreeValues.get(id)?.visible);
	});
</script>

<template>
	<div v-if="etreeIds.length > 0" class="element-tree-container">
		<ElementTree
			v-for="etreeId in etreeIds"
			:id="etreeId"
			:key="etreeId"
			:depth="0"
		/>
	</div>
</template>
