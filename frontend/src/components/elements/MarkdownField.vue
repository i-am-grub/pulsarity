<!-- Presentational sanitized Markdown field -->

<script setup lang="ts">
	import { VueMarkdown } from "@crazydos/vue-markdown";
	import type { pulsarity } from "@/protobuf/pulsarity_pb";

	const { field } = defineProps<{
		field: pulsarity.ui.UIMarkdownField;
	}>();
</script>

<template>
	<div class="markdown-field">
		<VueMarkdown :markdown="field.text" sanitize />
	</div>
</template>
