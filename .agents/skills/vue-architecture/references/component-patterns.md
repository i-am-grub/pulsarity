# Component Patterns (Vue 3.5+)

Modern Single-File Component (SFC) patterns emphasizing readability, type
safety, and accessibility.

## 1. Typed Props, Reactive Destructuring, `defineModel`, and `useId`

Vue 3.5+ supports reactive props destructuring with native JavaScript default
values, eliminating `withDefaults()`. Pair `defineModel()` with `useId()` for
clean, accessible form controls:

```vue
<script setup lang="ts">
import { useId } from "vue";

interface Props {
	label: string;
	hint?: string;
	required?: boolean;
}

const { label, hint = "", required = false } = defineProps<Props>();

const model = defineModel<string>({ required: true });

const inputId = useId();
const hintId = useId();
</script>

<template>
	<div class="field">
		<label :for="inputId">{{ label }}</label>
		<input
			:id="inputId"
			v-model="model"
			:required="required"
			:aria-describedby="hint ? hintId : undefined"
		/>
		<p v-if="hint" :id="hintId" class="field__hint">{{ hint }}</p>
	</div>
</template>
```

## 2. Typed Emits, Slots, and `useTemplateRef`

Use `useTemplateRef()` to bind DOM elements with explicit types and
`defineSlots()` to type scoped slot payloads:

```vue
<script setup lang="ts" generic="T extends { readonly id: string }">
import { useTemplateRef } from "vue";

interface Props {
	items: readonly T[];
}

const { items } = defineProps<Props>();

const emit = defineEmits<{
	select: [item: T];
}>();

defineSlots<{
	item(props: { item: T }): unknown;
	empty(): unknown;
}>();

const listEl = useTemplateRef<HTMLUListElement>("list");

defineExpose({
	focusList: () => listEl.value?.focus(),
});
</script>

<template>
	<ul v-if="items.length > 0" ref="list" tabindex="-1">
		<li v-for="item in items" :key="item.id">
			<button type="button" @click="emit('select', item)">
				<slot name="item" :item="item" />
			</button>
		</li>
	</ul>
	<slot v-else name="empty" />
</template>
```

## 3. Typed `provide` / `inject` Over Prop Drilling

When passing shared context through multiple component layers (for example, a
tabs container or form group), declare a typed `InjectionKey` in a shared
module and provide a `readonly` view:

```ts
import type { InjectionKey, Ref } from "vue";

export interface TabsContext {
	readonly activeId: Readonly<Ref<string>>;
	readonly select: (id: string) => void;
}

export const TABS_KEY: InjectionKey<TabsContext> = Symbol("tabs");
```

## 4. Safe Markdown Rendering

Avoid `v-html` for external, user-authored, or CMS content. Render Markdown
with a dedicated component (such as `@crazydos/vue-markdown`) so content is
parsed into VNodes rather than injected as raw HTML:

```vue
<script setup lang="ts">
import { VueMarkdown } from "@crazydos/vue-markdown";

const { source } = defineProps<{
	source: string;
}>();
</script>

<template>
	<div class="prose">
		<VueMarkdown :markdown="source" />
	</div>
</template>
```

Ensure raw HTML passthrough remains disabled unless explicitly sanitized, and
style rendered headings and links to preserve contrast and focus indicators.
