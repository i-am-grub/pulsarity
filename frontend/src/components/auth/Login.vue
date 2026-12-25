<script setup lang="ts">
	import { ref } from "vue";
	import { useAuthenticationStore } from "@/stores/auth";
	import { useAsyncAction } from "@/composables/useAsyncAction";

	defineOptions({ name: "LoginForm" });

	const authStore = useAuthenticationStore();

	const username = ref("");
	const password = ref("");

	const emit = defineEmits<{
		success: [password: string];
	}>();

	const {
		isLoading,
		errorMessage,
		run: submitLogin,
	} = useAsyncAction(() =>
		authStore.runLoginUser(username.value, password.value),
	);

	const handleSubmit = async () => {
		const succeeded = await submitLogin();
		if (succeeded) {
			emit("success", password.value);
		}
	};
</script>

<template>
	<form id="login" @submit.prevent="handleSubmit">
		<label for="username">Username:</label>
		<input
			id="username"
			v-model="username"
			type="username"
			name="username"
			autocomplete="username"
			required
			:disabled="isLoading"
		/>

		<label for="password">Password:</label>
		<input
			id="password"
			v-model="password"
			type="password"
			name="password"
			autocomplete="current-password"
			required
			:disabled="isLoading"
		/>

		<p class="error" role="alert" aria-atomic="true">
			{{ errorMessage }}
		</p>

		<button type="submit" :disabled="isLoading">
			{{ isLoading ? "Logging in..." : "Log in" }}
		</button>
	</form>
</template>
