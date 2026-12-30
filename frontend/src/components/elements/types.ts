import type { Timestamp } from "@bufbuild/protobuf/wkt";

/** Supported HTML `<input type>` variants rendered by `TextInputField`. */
export type TextInputType = "text" | "email" | "password" | "tel" | "url";

/** Discriminated update payload emitted by presentational `ValueField` controls. */
export type UIValueUpdate =
	| { readonly kind: "text"; readonly value: string }
	| { readonly kind: "boolean"; readonly value: boolean }
	| { readonly kind: "number"; readonly value: number }
	| { readonly kind: "datetime"; readonly value: Timestamp }
	| { readonly kind: "optionId"; readonly value: number }
	| { readonly kind: "customValue"; readonly value: string }
	| { readonly kind: "clear" };
