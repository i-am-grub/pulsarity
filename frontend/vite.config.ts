import vue from "@vitejs/plugin-vue";
import { Features } from "lightningcss";
import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vitest/config";

// https://vite.dev/config/
export default defineConfig({
	root: fileURLToPath(new URL(".", import.meta.url)),
	plugins: [vue()],
	build: {
		outDir: fileURLToPath(
			new URL("../backend/pulsarity/frontend", import.meta.url),
		),
		emptyOutDir: true,
	},
	css: {
		transformer: "lightningcss",
		lightningcss: {
			exclude: Features.LightDark,
		},
	},
	server: {
		host: "localhost", // Changes the host URL from localhost
		port: 3000, // Changes the port number
		strictPort: true, // Avoids trying next available port if 3000 is taken
		proxy: {
			"/api": {
				target: "http://localhost:5000", // Backend URL
				changeOrigin: true,
				secure: false,
				ws: true,
			},
			"/docs": {
				target: "http://localhost:5000", // Backend URL
				changeOrigin: true,
				secure: false,
			},
		},
	},
	resolve: {
		alias: {
			"@": fileURLToPath(new URL("./src", import.meta.url)),
		},
	},
	test: {
		environment: "happy-dom",
		include: ["src/**/*.test.ts"],
		restoreMocks: true,
		clearMocks: true,
		unstubGlobals: true,
	},
});
