import { createApp } from "vue";
import "./style.css";
import App from "./App.vue";
import { createPinia } from "pinia";
import { initWebsocketRouter } from "@/api/ws/router";
import { router, setupRouter } from "@/router";
import { i18n } from "@/i18n";

const pinia = createPinia();
const app = createApp(App);
app.use(pinia);
initWebsocketRouter();
setupRouter();
app.use(router);
app.use(i18n);
app.mount("#app");
