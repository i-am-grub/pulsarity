# UI Elements & Schema Projection

`backend/pulsarity/_core/user_interface/` is the layout, projection, and
bidirectional synchronization boundary between domain subsystems (such as
`TimerInterfaceManager` and `RaceRuleset`) and the Vue frontend. Domain
subsystems own, persist, and apply their `@field_schema` settings, while
`user_interface/` projects those `FieldSpec` definitions into wire-serializable
`UIElement` structures backed by the single validation rulebook in `fields/`.

```mermaid
flowchart LR
    Domain["Domain Subsystems (TimerInterface, RaceRuleset)"]
    Fields["Typed Field Schemas (fields/: @field_schema & Validation)"]

    subgraph UI["UI Elements & Projection (user_interface/)"]
        Live["LiveSchemaBinding (Registered Live Controls)"]
        Form["SchemaFormProjection (Transient Unregistered Forms)"]
        Elems["UIElements & UIPage (elements.py, value_field.py, pages.py)"]
        Reg["UIRegistry (ctx.ui_registry)"]
    end

    Proto["Protobuf Wire Contract (protobuf/ui.proto)"]
    Vue["Vue Components (ElementTree, ValueField, ButtonField)"]

    Domain <-->|"declares @field_schema & receives validated values"| Fields
    Fields <-->|"FieldSpec projection, validation & writeback"| Live
    Fields <-->|"FieldSpec projection & atomic validation"| Form
    Live <-->|"registers UIElementTree & syncs UIValueField"| Elems
    Elems <-->|"UIDs, stores, mappings & lifecycle"| Reg
    Reg -->|"UIData, UIPages & UIElementUpdate"| Proto
    Form <-->|"UIFormSchema & UIFormSubmission (unregistered, no UIRegistry)"| Proto
    Proto <-->|"HTTP & WebSocket"| Vue
```

## Module Layout & Class Hierarchy

| Module | Primary Types | Responsibility |
| :--- | :--- | :--- |
| `user_interface/registry.py` | `UIRegistry` (`ctx.ui_registry`) | Slotted `@final` coordinator owning element/page UID allocation, registered stores, page-to-tree mappings, recursive teardown, permission-filtered protobuf snapshots, and update publishing |
| `user_interface/pages.py` | `UIPage` | Route/page registration (`admin` hierarchy) and URL-safe naming delegating store state to `ctx.ui_registry` |
| `user_interface/elements.py` | `UIElement`, `UIElementTree`, `UIMarkdownField`, `UIButtonField` | Mutable (`@dataclass(eq=False, slots=True)`), identity-hashable structural UI primitives and container child management delegating registration/mappings to `ctx.ui_registry` |
| `user_interface/_codec.py` | `SelectOption`, `encode_value_field`, `decode_protobuf_value`, `spec_to_field_type` | Stateless `FieldSpec` <-> protobuf wire encoding and decoding shared by `UIValueField` and `SchemaFormProjection` |
| `user_interface/value_field.py` | `UIValueField`, `UIBoolField`, `UINumberField`, `UITextField`, `UITemporalField`, `UISelectField` | Abstract `UIValueField` base + five wire-aligned subclasses matching `ui.proto`'s `oneof value` payloads, delegating validation to `fields/` and wire serialization to `_codec.py` |
| `user_interface/projection.py` | `ActionDescriptor`, `BoundAction`, `UIProjectionOptions`, `FormFieldState`, `LiveSchemaBinding`, `SchemaFormProjection`, `project_field_spec`, `project_action` | Internal projection boundary turning `@field_schema` specs and actions into live controls or transient forms |
| `user_interface/public.py` | `AdminPage`, `Page`, `Section`, `Group`, `Markdown`, `Button`, `ValueField`, `BoolField`..`ChoiceField`, `SettingsBinding`, `SchemaBinding` | Public `pulsarity.api.ui` facade enforcing `MAX_TREE_DEPTH = 1`, automatic mount/unmount lifecycle, startup hydration, and bidirectional `SystemSettingsStore` sync |

## Single Validation Rulebook & Bidirectional Hooks

Every `UIValueField` subclass wraps a bound `FieldSpec` directly (one subclass
per `ui.proto` `oneof value` payload: `UIBoolField`, `UINumberField`,
`UITextField`, `UITemporalField`, and `UISelectField`) without duplicating
constraints or validation rules:

-   **Derived metadata & wire type:** `label`, `description`, `field_type`,
    bounds (`min`, `max`, `step`, `integer_only`, `use_slider`), `max_length`,
    `text_format`, temporal types (`date`, `time`, `datetime`), and
    `allow_custom` are all derived directly from `UIValueField.spec`.
-   **One validation rulebook:** `UIValueField` delegates all value validation
    directly to `validate_field_value(self.spec, value)` in
    [Typed Field Schemas](fields.md) (plus checking resolved dynamic choice
    membership when `ChoiceFieldSpec.allow_custom=False`).
-   **Automatic server-to-client updates:** Mutating `.value`, `.visible`,
    `set_visible()`, `set_invisible()`, `set_disabled()`, `set_text()`,
    `register()`, `unregister()`, `UIElementTree.add_element()` /
    `remove_element()`, `map_to_page()` / `unmap_from_page()`, or
    `set_choices()` / `refresh_choices()` automatically publishes a
    `UIElementUpdate` (or `UIETreeMappingUpdate`) event when the element is
    registered. Pass `publish=False` during initialization or echo-loop
    avoidance. Unregistered elements never publish broker events.
-   **Per-subscriber RBAC on WebSocket broadcasts:** `UIElementUpdate` checks
    `ui_element.permission` via `is_authorized()`, `UIElementTree` updates
    serialize child entries per subscriber without cross-subscriber caching, and
    `UIETreeMappingUpdate` filters root tree IDs per subscriber.
-   **Validated async writeback:**
    -   HTTP endpoints `POST /api/value-fields/{id:int}` and
        `POST /api/button-fields/{id:int}/trigger` look up registered elements
        (supporting 0-indexed `uid`s), enforce `element.permission` (`403`),
        decode `UIValueUpdateRequest`, and return `204` on success or `422`
        on validation/disabled errors.
    -   `UIValueField.apply_update(value)` rejects edits when `disabled=True`,
        validates against `spec`, short-circuits if unchanged, awaits sync or
        `async` `on_change(validated)`, and commits + publishes **only** if
        `on_change` neither raised nor explicitly wrote a value back via
        `set_value()` / `set_choices()` (preserving clamping or rejection back
        to the prior value).
    -   `UISelectField.apply_option_id(option_id)` resolves a wire option ID for
        `EnumFieldSpec` / `ChoiceFieldSpec` fields to its domain value and
        delegates to `apply_update(...)`.
    -   `UIButtonField.trigger()` rejects clicks when `disabled=True` and
        awaits its sync or `async` `callback`.

### Callback Execution Model (Sync vs. Async)

Unlike `EventBroker` (which requires `async def` callbacks and executes them on
the event loop), `_invoke_callback()` in `elements.py` accepts both fast
synchronous and `async def` `on_change` / button `callback` callables **directly
on the `asyncio` event loop thread** and awaits the return value when
`inspect.isawaitable(result)` is `True`.

This is intentional for two reasons:

1.  **Event-loop thread safety (`3.14t`/`3.15t`):** UI callbacks frequently
    mutate loop-owned state—such as clamping `field.set_value(...)`, publishing
    through `ctx.event_broker`, or calling `TimerInterfaceManager` (which
    enforces event-loop thread affinity). Offloading sync callbacks to a worker
    thread would race under free-threaded Python and trip thread guards.
2.  **Wrappers returning awaitables:** Checking `inspect.isawaitable(result)`
    supports `async def` functions, `functools.partial` around `async def`
    methods (used by `LiveSchemaBinding` and `BoundAction`), and sync wrappers
    that return a coroutine or `Future`.

> [!IMPORTANT]
> Synchronous `on_change` and button `callback` callables **must be fast and
> non-blocking** so they do not stall the event loop (e.g., quick in-memory
> updates or clamping). Any blocking I/O or CPU-heavy work must use an `async
> def` callback and offload blocking operations explicitly via
> `ctx.evt_loop.run_in_executor(...)` or async drivers.

## Dynamic Lifecycle & Teardown

-   `UIElement.unregister()` (delegating to `ctx.ui_registry.unregister_element()`)
    removes the element from its store in `UIRegistry` and detaches all
    references to it from every registered `UIElementTree`, publishing parent
    tree updates automatically.
-   `UIElementTree.unregister(*, recursive=False, force=False)` removes the tree
    from `UIRegistry`, prunes it from page mappings (deleting empty page
    entries), and detaches it from any parent tree:
    -   `recursive=False` (default): unregisters only the tree itself, leaving
        all children registered.
    -   `recursive=True, force=False`: orphan-aware recursive teardown that
        unregisters descendants only when no other registered `UIElementTree`
        references them and (for child trees) they are not mapped to any page.
        Handles multi-parent sharing and diamond DAGs safely.
    -   `recursive=True, force=True`: unconditionally unregisters every
        descendant and detaches it from any remaining parent trees and page
        mappings.
-   `UIElementTree.unmap_from_page(page)` removes a route mapping without
    unregistering the tree.
-   `ctx.ui_registry.set_page_mapping_order(page, ordered_trees)` reorders root
    trees mapped to `page` (preserving any additional mapped trees after
    `ordered_trees`) and publishes a single `UIETreeMappingUpdate` when the
    order changes. Built-in static page keys (`"admin"`, `"timers"`) are
    pre-registered in `UIRegistry` (`_DEFAULT_PAGE_NAMES`) so root trees can map
    to them without emitting duplicate dynamic routes from `GET /api/ui-pages`.

## Schema Projection Modes (`projection.py`)

The projection layer separates two distinct UI lifecycles so transient forms
never leak into `ctx.ui_registry`:

| Aspect | `LiveSchemaBinding[T]` (Live Controls) | `SchemaFormProjection[T]` (Atomic Forms) |
| :--- | :--- | :--- |
| Use cases | Active timer/node settings, live subsystem panels | "Add Timer" (`TimerConfig`), `RaceFormat` (`RulesetCustomFields`) |
| `UIRegistry` | Registers `UIElementTree`, `UIValueField`s, and `UIButtonField`s | **Never registers** into `ctx.ui_registry` |
| Wire contract | `UIData` snapshots + `UIElementUpdate` pushes | `UIFormSchema` (ordered `(name, UIValueField)` entries) |
| Hierarchy fit | Owns a `UIElementTree` usable at depth `0` (`<section>`) or nested at depth `1` (`<fieldset>`) matching `MAX_TREE_DEPTH = 1` | Standalone list of `UIValueField` controls rendered directly |
| Writeback | Per-field `apply_update()` → `on_field_change(name, value)` | Atomic synchronous `validate_submission(values) -> T` |
| Dynamic choices | `await refresh_choices(...)` updates options and publishes updates | `await refresh_choices(...)` updates options silently (`publish=False`) |
| Teardown | `unregister()` detaches tree & unregisters all owned children | Garbage-collected with zero global cleanup required |

`ActionDescriptor` is a narrow structural `Protocol` (`uid`, `display_name`,
`description`), so `timing_interface.ActionSpec` plugs into `BoundAction` and
`project_action()` without coupling `user_interface/` to `timing_interface/`.

### Wiring `LiveSchemaBinding` (Live Controls & Nested Nodes)

Use `LiveSchemaBinding` for active subsystem panels that stay registered across
requests and sync in both directions (for example, an active `TimerInterface`
mounted as a depth-0 `<section>` with per-node child bindings nested at depth 1
as `<fieldset>` groups):

```python
from functools import partial

from pulsarity._core.database.permission import SystemPerms
from pulsarity._core.fields import has_dynamic_choices, resolve_schema_choices
from pulsarity._core.user_interface.projection import (
    BoundAction,
    LiveSchemaBinding,
    UIProjectionOptions,
)


async def attach_timer_panel(manager, timer_id, page_name: str = "timers"):
    entry = manager._get_active(timer_id)
    iface = entry.interface

    timer_actions = [
        BoundAction(
            spec=action_spec,
            callback=partial(manager.run_timer_action, timer_id, action_spec.uid),
        )
        for action_spec in entry.spec.timer_actions.values()
    ]

    async def on_timer_field_change(field_name: str, value: object) -> None:
        await manager.update_timer_settings(timer_id, {field_name: value})

    # Resolve dynamic ChoiceProviders once at the outer async boundary.
    timer_choices = (
        await resolve_schema_choices(iface.timer_settings)
        if has_dynamic_choices(iface.timer_settings)
        else None
    )
    node_choices = (
        await resolve_schema_choices(entry.spec.meta.node_settings)
        if iface.nodes and has_dynamic_choices(entry.spec.meta.node_settings)
        else None
    )

    # Depth 0 (<section>): constructs all controls unregistered first so any
    # validation failure leaves global stores untouched.
    timer_binding = LiveSchemaBinding.create(
        iface.timer_settings,
        on_field_change=on_timer_field_change,
        actions=timer_actions,
        resolved_choices=timer_choices,
        options=UIProjectionOptions(
            label=f"{resolved_display_name} #{entry.index + 1}",
            permission=SystemPerms.TIMERS_WRITE,
            auto_register=True,
        ),
    )

    # Depth 1 (<fieldset>): nest one child binding per firmware node
    node_bindings = []
    for node_idx, node_settings in enumerate(iface.nodes):
        node_binding = LiveSchemaBinding.create(
            node_settings,
            on_field_change=partial(
                lambda idx, name, val: manager.update_node_settings(
                    timer_id, idx, {name: val}
                ),
                node_idx,
            ),
            resolved_choices=node_choices,
            options=UIProjectionOptions(
                label=f"Node {node_idx + 1}",
                permission=SystemPerms.TIMERS_WRITE,
                auto_register=True,
            ),
        )
        timer_binding.tree.add_element(node_binding.tree, publish=False)
        node_bindings.append(node_binding)

    timer_binding.tree.map_to_page(page_name)
    return timer_binding, node_bindings
```

Key lifecycle operations once bound:

1.  **Client → Backend writeback:** Transport handlers look up the target
    `UIValueField` / `UIButtonField` by `element_id` and call:
    -   `await field.apply_update(value)` for scalar values (validates via
        `fields/`, awaits `on_field_change`, and commits + publishes
        only on success).
    -   `await select_field.apply_option_id(option_id)` for `UISelectField`
        selections.
    -   `await button.trigger()` for bound actions.
2.  **Backend → Client push sync:** When the owning subsystem updates state
    externally (e.g. hardware settings change, disconnect, or device list
    change):
    -   `binding.sync_from_schema(updated_instance)` diffs every field and
        publishes `UIElementUpdate` only for fields that changed.
    -   `binding.set_disabled(is_offline)` disables/re-enables all fields and
        action buttons together.
    -   `await binding.refresh_choices("port")` (or `refresh_choices()` for all
        dynamic choice providers) updates selectable options and publishes if
        they changed.
3.  **Replacing dynamic child groups (e.g. node count change):** Remove old
    child trees with `publish=False`, call `old_node_binding.unregister()`, add
    the rebuilt child trees with `publish=False`, and call
    `timer_binding.tree.publish_update_event()` once.
4.  **Teardown:** Call `timer_binding.unregister()` when the owning subsystem
    instance is removed. This runs `tree.unregister(recursive=True, force=True)`
    to unmap the tree and cleanly unregister all owned fields, buttons, and
    child trees.

### Wiring `SchemaFormProjection` (Transient Modal & Creation Forms)

Use `SchemaFormProjection` for request/response creation or editing forms (such
as **"Add Timer"** with `TimerConfig`, or **"Create / Edit Race Format"** with
`RulesetCustomFields`) where controls must never enter `ctx.ui_registry` or emit
WebSocket updates:

```python
from pulsarity._core.fields import has_dynamic_choices, resolve_schema_choices
from pulsarity._core.user_interface.projection import SchemaFormProjection
from pulsarity._core.webserver.routes._wrapper import ProtobufResponse


# 1. GET handler: resolve dynamic ChoiceProviders once, then project synchronously
async def get_timer_config_form(timer_uid: str) -> ProtobufResponse:
    registered = ctx.timer_registry.get(timer_uid)
    schema = registered.meta.config_fields
    resolved = (
        await resolve_schema_choices(schema) if has_dynamic_choices(schema) else None
    )
    form = SchemaFormProjection.create(schema, resolved_choices=resolved)
    return ProtobufResponse(form.to_message())  # pulsarity.ui.UIFormSchema


# 2. Editing an existing record: pass an existing instance or initial_values
async def get_race_format_form(ruleset_cls, existing_values: dict[str, object]):
    schema = ruleset_cls.__meta__.fields
    resolved = (
        await resolve_schema_choices(schema) if has_dynamic_choices(schema) else None
    )
    form = SchemaFormProjection.create(
        schema,
        initial_values=existing_values,
        resolved_choices=resolved,
    )
    return ProtobufResponse(form.to_message())


# 3. POST handler: resolve once and validate synchronously into a frozen instance
async def submit_form(schema_cls, submitted_values: dict[str, object]):
    resolved = (
        await resolve_schema_choices(schema_cls)
        if has_dynamic_choices(schema_cls)
        else None
    )
    form = SchemaFormProjection.create(schema_cls, resolved_choices=resolved)
    validated_instance = form.validate_submission(submitted_values)
    return validated_instance
```

Key behaviors to rely on when wiring forms:

-   **Zero global side effects:** `SchemaFormProjection.create(...)` builds
    lightweight, immutable `FormFieldState` records directly without
    instantiating `UIElement` / `UIValueField` objects, allocating `UIRegistry`
    UIDs, or touching `ctx.ui_registry` or `EventBroker`. No teardown call is
    needed when the request finishes.
-   **Silent choice refresh:** Calling `await form.refresh_choices("port")`
    re-runs dynamic `ChoiceProvider`s silently before re-serializing
    `form.to_message()`.
-   **Atomic protobuf decoding & validation:**
    `form.decode_submission(ui_pb2.UIFormSubmission)` decodes wire
    `UIFormEntry` / `UIFormValue` payloads via `user_interface/_codec.py`
    (sharing the exact same `decode_protobuf_value` codec as `UIValueField`
    live updates) while rejecting duplicate, unknown, or empty entries.
    `form.validate_protobuf_submission(submission)` (or
    `form.validate_submission(values)`) synchronously validates all keys, types,
    constraints, and pre-resolved `ChoiceProvider` membership atomically before
    constructing and returning the frozen `@field_schema` instance (or raising
    `TypeError` / `ValueError`, which REST handlers surface as `422` via
    `UserValidationError` without partial mutations).
-   **Wired REST endpoints:**
    -   **Add Timer (`TimerConfig`):** `GET /api/timers/registered`,
        `GET /api/timers/registered/{uid}/config-form`, `GET /api/timers`,
        `POST /api/timers`, `DELETE /api/timers/{id}`, and
        `PUT /api/timers/order`.
    -   **Race Formats (`RulesetCustomFields`):** `GET /api/rulesets`,
        `GET /api/rulesets/{uid}/form`, `GET /api/raceformats`,
        `GET /api/raceformats/{id}/form`, `POST /api/raceformats`, and
        `PUT /api/raceformats/{id}`.
-   **Frontend rendering:** Fetch `UIFormSchema` into component-local state and
    render it with `<SchemaForm :schema="formSchema" @submit="..." />` (which
    renders each `UIFormField` via `<ValueField>` keyed by `entry.name` without
    touching `useUIElementStore`). See
    [Dynamic UI Elements](../frontend/ui_elements.md).

## See also

-   [Typed Field Schemas](fields.md) for `@field_schema` declarations and
    shared validation helpers.
-   [Dynamic UI Elements](../frontend/ui_elements.md) for frontend rendering,
    `MAX_TREE_DEPTH = 1` layout rules, and native HTML constraint bindings.
