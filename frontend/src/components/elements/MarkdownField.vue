<!-- Presentational sanitized Markdown field -->

<script setup lang="ts">
	import { VueMarkdown } from "@crazydos/vue-markdown";
	import { computed } from "vue";
	import { resolveLocalizedText } from "@/i18n";
	import type { UIMarkdownField } from "@/protobuf/ui_pb";

	const { field } = defineProps<{
		field: UIMarkdownField;
	}>();

	const markdownText = computed(() => resolveLocalizedText(field.text));
</script>

<template>
	<div class="markdown-field">
		<VueMarkdown :markdown="markdownText" sanitize />
	</div>
</template>
