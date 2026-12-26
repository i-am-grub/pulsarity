<!-- Presentational sanitized Markdown field -->

<script setup lang="ts">
	import { VueMarkdown } from "@crazydos/vue-markdown";
	import type { UIMarkdownField } from "@/protobuf/ui_pb";

	const { field } = defineProps<{
		field: UIMarkdownField;
	}>();
</script>

<template>
	<div class="markdown-field">
		<VueMarkdown :markdown="field.text" sanitize />
	</div>
</template>
