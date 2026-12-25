import js from "@eslint/js";
import skipFormatting from "@vue/eslint-config-prettier/skip-formatting";
import { vueTsConfigs, withVueTs } from "@vue/eslint-config-typescript";
import pluginVue from "eslint-plugin-vue";

export default withVueTs(
	{
		name: "app/files-to-ignore",
		ignores: [
			"backend/**",
			"dist/**",
			"docs/**",
			"eslint.config.mjs",
			"frontend/src/protobuf/pulsarity_pb.*",
			"node_modules/**",
			"vite.config.ts",
			"vitest.config.ts",
			".venv/**",
		],
	},
	{
		name: "app/files-to-lint",
		files: ["frontend/**/*.{ts,mts,tsx,vue}"],
	},
	js.configs.recommended,
	...pluginVue.configs["flat/recommended-error"],
	vueTsConfigs.strictTypeChecked,
	vueTsConfigs.stylisticTypeChecked,
	{
		name: "app/strict-rules",
		rules: {
			"no-console": ["error", { allow: ["warn", "error"] }],
			"no-debugger": "error",
			eqeqeq: ["error", "always"],
			curly: ["error", "all"],
			"vue/block-lang": [
				"error",
				{
					script: {
						lang: "ts",
					},
				},
			],
			"vue/component-api-style": ["error", ["script-setup"]],
			"vue/define-emits-declaration": ["error", "type-based"],
			"vue/define-props-declaration": ["error", "type-based"],
			"vue/no-unused-refs": "error",
			"vue/no-useless-v-bind": "error",
			"vue/prefer-true-attribute-shorthand": "error",
			"@typescript-eslint/consistent-type-imports": [
				"error",
				{
					prefer: "type-imports",
					fixStyle: "inline-type-imports",
				},
			],
		},
	},
	skipFormatting,
);
