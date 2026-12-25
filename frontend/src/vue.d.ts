declare module "*.vue" {
	import type { DefineComponent } from "vue";

	// eslint-disable-next-line @typescript-eslint/no-empty-object-type, @typescript-eslint/no-explicit-any -- standard Vue SFC module declaration
	const component: DefineComponent<{}, {}, any>;
	export default component;
}
