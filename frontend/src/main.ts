import { createApp } from "vue";
import "./style.css";
import App from "./App.vue";
import { createPinia } from "pinia";
import {
	SCROLL_RESTORATION_CAPTURE_DEFAULT,
	SCROLL_RESTORATION_RESTORE_DEFAULT,
	ScrollRestoration,
} from "vue-router/experimental";
import { initWebsocketRouter } from "@/api/ws/router";
import { router, setupRouter } from "@/router";
import { i18n } from "@/i18n";

const pinia = createPinia();
const app = createApp(App);
app.use(pinia);
initWebsocketRouter();
setupRouter();
app.use(ScrollRestoration, {
	router,
	capture: SCROLL_RESTORATION_CAPTURE_DEFAULT,
	restore: SCROLL_RESTORATION_RESTORE_DEFAULT,
});
app.use(router);
app.use(i18n);
app.mount("#app");
