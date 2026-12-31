# Dynamic UI Elements

The dynamic UI elements system under `frontend/src/components/elements/` renders
server-projected element trees attached to application routes as well as
standalone presentational value fields (such as fields serialized in a transient
`UIFormSchema`). It separates store-connected tree resolution from pure
presentational field components so updates stay fast, predictable, and
accessible.

```mermaid
flowchart LR
    Store["useUIElementStore"] -->|"route key"| Container["ElementTreeContainer.vue"]
    Container -->|"visible root IDs (depth 0)"| Tree["ElementTree.vue"]
    Store -->|"O(1) map lookups"| Tree
    Tree -->|"depth 1 child tree"| Tree
    Tree -->|"UIButtonField prop"| Btn["ButtonField.vue"]
    Tree -->|"UIMarkdownField prop"| Md["MarkdownField.vue"]
    Tree -->|"UIValueField prop"| Val["ValueField.vue"]
    Form["Transient Form (UIFormSchema)"] -->|"UIValueField prop"| Val
    Val -->|"field + inputType"| Fields["value_fields/*.vue"]
    Fields --> Wrapper["FieldWrapper.vue"]
```

## Store and immutability contract

`useUIElementStore` (`frontend/src/stores/ui_elements.ts`) stores decoded
`pulsarity.ui.*` Protocol Buffer messages across five `shallowReactive` maps
exposed as `ReadonlyMap`:

-   `elementTreeMapping`: Route name (`string`) to ordered root element tree IDs
    (`readonly number[]`).
-   `elementTreeValues`: Element tree ID (`number`) to full
    `pulsarity.ui.UIElementTree` message (preserving `visible`, optional
    `label`, and `elements`).
-   `markdownFields`: Element ID to `pulsarity.ui.UIMarkdownField`.
-   `buttonFields`: Element ID to `pulsarity.ui.UIButtonField` (including
    optional `description` and server-controlled `disabled`).
-   `valueFields`: Element ID to `pulsarity.ui.UIValueField` (including
    `label`, optional `description`, `disabled`, and typed constraint payloads).

Because the maps use `shallowReactive`, store mutations must always **replace**
entries via `map.set(elementId, decodedMessage)` rather than mutating fields on
an existing message object. Individual element updates are O(1), and Vue tracks
`map.get(id)` dependencies per key so an update only re-evaluates the
`ElementTree` referencing that ID.

## Store-connected boundary

Only two components read from `useUIElementStore`:

1.  **`ElementTreeContainer.vue`:** Accepts `elementKey?: string` (for example,
    the current route name), looks up mapped root tree IDs, filters to trees
    where `visible === true`, and renders each root `<ElementTree :depth="0" />`
    inside a `.element-tree-container` wrapper.
2.  **`ElementTree.vue`:** Accepts `id: number`, optional `depth?: number`
    (default `0`), and optional `ancestors?: ReadonlySet<number>`. It resolves
    the tree's child entries into a typed discriminated union
    (`ResolvedElementEntry`) and passes decoded protobuf objects down as props.

### Depth semantics and rendering guards

-   **Two-level structural hierarchy (`MAX_TREE_DEPTH = 1`):**
    -   `depth 0` renders a `<section class="element-tree element-tree--section"
        data-depth="0">` representing a top-level panel or page section. When
        `tree.label` is set, it renders `<h2 class="element-tree__heading">`
        linked via `aria-labelledby`.
    -   `depth 1` renders a `<fieldset class="element-tree element-tree--group"
        data-depth="1">` representing a logical group of related controls, with
        an optional `<legend class="element-tree__legend">` when `tree.label` is
        set.
    -   Nested `ELEMENT_TYPE_ETREE` entries beyond `MAX_TREE_DEPTH` are ignored.
-   **Uniform visibility enforcement:** `ElementTree` checks `visible === true`
    on the current tree and on every child (`UIElementTree`, `UIMarkdownField`,
    `UIButtonField`, `UIValueField`). `ValueField` also re-checks
    `field.visible` as defense in depth when mounted standalone.
-   **Cycle protection:** Each tree passes an updated `ancestors` set containing
    its own `id` to child trees, preventing infinite recursion if cyclic
    references are ever sent.
-   **Stable `v-for` keys:** Resolved children are keyed by
    `${kind}-${elementId}` (appending an occurrence suffix only when the same
    `(kind, elementId)` appears multiple times in one tree). Avoiding array
    indices preserves DOM focus and component instances when live updates
    insert, remove, or reorder entries.

## Presentational components

All leaf components under `frontend/src/components/elements/` and
`value_fields/` are decoupled from Pinia and accept typed props (allowing reuse
for both live `useUIElementStore` trees and standalone `UIFormSchema` forms):

-   **Per-locale `LocalizedText` resolution:** Element labels, descriptions,
    button text, markdown text, select option labels, and `UIPage.title` are
    transported as `pulsarity.ui.LocalizedText` (`literal` or `key`) and
    resolved reactively in the active browser locale via `resolveLocalizedText()`
    in `frontend/src/i18n/index.ts`.
-   **`ButtonField.vue`:** Renders a `.button-field` wrapper containing
    `<button type="button" class="button-field__control">` from a
    `UIButtonField` prop, honoring both the component `disabled` prop and
    server-provided `field.disabled`, and associating optional
    `field.description` help text via `aria-describedby`.
-   **`MarkdownField.vue`:** Renders sanitized Markdown using
    `<VueMarkdown :markdown="field.text" sanitize />` inside `.markdown-field`.
-   **`ValueField.vue`:** Dispatches a visible `UIValueField` by `fieldType` to
    the matching control in `value_fields/` and renders nothing for
    `FIELD_TYPE_UNKNOWN`.
-   **`SchemaForm.vue`:** Reusable presentational form for transient
    `pulsarity.ui.UIFormSchema` payloads (such as the "Add Timer" dialog in
    `AdminTimerSettingsView.vue` and ruleset custom fields in
    `RaceFormatEditor.vue`). Keeps draft values in component-local state keyed
    by `entry.name`, never reads or mutates `useUIElementStore`, renders each
    visible `UIFormField` with `<ValueField>`, displays per-field and
    form-level errors with `role="alert"`, and emits a typed
    `pulsarity.ui.UIFormSubmission` on submit.
-   **`value_fields/FieldWrapper.vue`:** Provides a single-root `.value-field`
    wrapper with `<label :for="inputId">`, a scoped default slot exposing
    `describedBy`, an optional `#suffix` slot (used by `RangeField` for
    `<output>`), and an optional `<p class="value-field__description">` linked
    via `aria-describedby` when `field.description` is non-empty.

Every leaf value control generates its DOM IDs with Vue 3.5's `useId()`, keeping
`<label for>` and `aria-describedby` associations unique even when the same
field renders more than once, and disables the underlying control whenever
either the local `disabled` prop or `field.disabled` is `true`.

### Value field mapping and constraint bindings

| Protobuf `FieldType` | Component | Wire Payload & Native HTML Attributes |
| :--- | :--- | :--- |
| `TEXT`, `EMAIL`, `PASSWORD`, `TEL`, `URL` | `TextInputField.vue` | `TextFieldData`: optional `value` (`""` when unset), optional `maxlength` |
| `NUMBER` | `NumberField.vue` | `NumberFieldData` (`double`): optional `value`, `min`, `max`, `step` (defaults to `1` with `inputmode="numeric"` when `integerOnly`, or `"any"` with `inputmode="decimal"` for floats) |
| `RANGE` | `RangeField.vue` | `NumberFieldData` (`double`): `min`, `max`, `step` (defaults to `1` when `integerOnly` or `"any"` for floats), plus `<output :for>` readout |
| `CHECKBOX` | `CheckboxField.vue` | `boolean`: binds `:checked` |
| `SELECT` | `SelectField.vue` | `SelectFieldData`: optional `selected` (hidden disabled placeholder keeps `<select>` empty when unset); when `allowCustom` is `true`, renders `<input type="text" :list>` + `<datalist>` using `optionValues` and `customValue` |
| `DATE` | `DateField.vue` | `Timestamp`: UTC `YYYY-MM-DD` via `formatUtcDate` |
| `TIME` | `TimeField.vue` | `Timestamp`: UTC `HH:MM:SS` with `step="1"` via `formatUtcTime` |
| `DATETIME` | `DatetimeField.vue` | `Timestamp`: local `YYYY-MM-DDTHH:MM` via `formatLocalDatetime` |

Timestamp conversion lives in `frontend/src/components/elements/formatting.ts`:

-   `formatUtcDate` and `formatUtcTime` format in UTC to match the backend's
    UTC-midnight (`DateFieldSpec`) and seconds-since-midnight (`TimeFieldSpec`)
    encodings without local timezone shifts.
-   `formatLocalDatetime` formats in the browser's local timezone for
    `<input type="datetime-local">`.
-   All formatters convert protobuf `Timestamp.seconds` safely via `Number(...)`
    and return `""` when `datetime` is unset (`null` or `undefined`).

## Live updates and writeback

-   **Live server updates (`EVENT_UI_ELEMENT_UPDATE` & `EVENT_UI_MAPPING_UPDATE`):**
    `frontend/src/api/ws/router.ts` routes `EVENT_UI_ELEMENT_UPDATE` to
    `useUIElementStore().applyElementUpdate()` (upserting `UIElementTree`,
    `UIMarkdownField`, `UIButtonField`, and `UIValueField` entries in O(1), or
    deleting on `removed: true`) and routes `EVENT_UI_MAPPING_UPDATE` to
    `applyMappingUpdate()`.
-   **Client interaction and writeback:** Leaf controls under `value_fields/`
    emit typed `UIValueUpdate` payloads on `change` (`RangeField` previews live
    on `input` and commits on `change`) through `ValueField.vue`, and
    `ButtonField.vue` emits `trigger` on click. `ElementTree.vue` sends
    `updateUIValueField()` / `triggerUIButtonField()` HTTP requests with
    per-element pending (`disabled`) state and displays inline server
    validation errors (`role="alert"`) via `FieldWrapper` and `ButtonField`.

## See also

-   [UI Elements & Schema Projection](../backend/ui_elements.md) for the backend
    registries, validation contract, and live vs. form projection modes.
-   [Data Flow and Stores](data_flow.md) for the HTTP/WebSocket transport layer
    and Pinia store conventions.
-   [Dynamic Routing](routing.md) for how server-registered pages map route
    names to `ElementTreeContainer`.
