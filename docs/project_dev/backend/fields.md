# Typed Field Schemas

`backend/pulsarity/_core/fields/` provides the single, standard-library
typed dataclass schema and validation layer shared across timing interfaces,
race rulesets, UI transport (`UIValueField`), and other configurable backend
subsystems. Domain subsystems declare and validate settings through this layer
before projecting values into the `user_interface/` transport boundary, and
external plugins import the public schema declaration primitives from
`pulsarity.api.fields`.

```mermaid
flowchart LR
    Plugins["Plugins & Built-ins (pulsarity.api.fields)"]
    Domain["Domain Subsystems (timing_interface/, race/ruleset.py)"]

    subgraph Fields["Typed Field Schemas (fields/)"]
        Schema["Declaration & Binding (specifiers.py, schema.py)"]
        Rulebook["Specs & Validation Rulebook (specs.py, validators.py)"]
        Choices["Async Choice Resolution (runtime.py: resolve_*_choices)"]
        Runtime["Sync Validation & Updates (runtime.py: validate/build/apply)"]
        Codec["Persistence Codecs (runtime.py: serialize/deserialize)"]
    end

    UI["UI Projection & Controls (user_interface/)"]
    DB["Database & REST Routes (raceformat.py, database/)"]

    Plugins -->|"imports @field_schema & *_field()"| Schema
    Domain -->|"declares @field_schema classes"| Schema
    Schema -->|"binds FieldSpec & checks defaults"| Rulebook
    Rulebook -->|"ChoiceFieldSpec providers"| Choices
    Choices -->|"pre-resolved FieldChoice tuples"| Runtime
    Rulebook -->|"validate_field_value()"| Runtime
    Rulebook -->|"FieldSpec coercion & validation"| Codec
    Runtime -->|"frozen validated instances & diffs"| Domain
    Rulebook <-->|"FieldSpec metadata & single validation rulebook"| UI
    Choices -->|"resolved dynamic options"| UI
    Runtime <-->|"atomic form validation & frozen instances"| UI
    Codec <-->|"primitive storage values & typed fields"| DB
```

## Overview

`@field_schema` uses PEP 681 `@dataclass_transform(frozen_default=True,
kw_only_default=True, field_specifiers=(...))` so static type checkers (`ty`)
enforce required metadata, valid constraint arguments, default types, and
required vs. defaulted `__init__` parameters at type-check time, while
`@field_schema` validates annotations and defaults immediately at
class-definition time.

Every `@field_schema` class becomes a frozen, slotted, keyword-only dataclass
(`@dataclass(frozen=True, slots=True, kw_only=True)`), supporting subclass
inheritance and immutable updates via `dataclasses.replace()`.

## Module Layout

| Module | Primary Types & Functions | Responsibility |
| :--- | :--- | :--- |
| `fields/validators.py` | `validate_*_value`, `validate_*_constraints` | Primitive type and bound/step/length constraint validation helpers |
| `fields/specs.py` | `TextFormat`, `FieldChoice`, `*FieldSpec`, `FieldSpec`, `validate_field_value` | Immutable field metadata specs, choice types, and single-value dispatch |
| `fields/specifiers.py` | `bool_field`, `int_field`, `float_field`, `str_field`, `date_field`, `time_field`, `datetime_field`, `enum_field`, `choice_field` | Typed `@overload` dataclass field specifiers |
| `fields/schema.py` | `FieldSchema`, `@field_schema`, `is_field_schema`, `get_field_specs` | PEP 681 `@dataclass_transform` schema decorator and spec binding |
| `fields/runtime.py` | `has_dynamic_choices`, `resolve_field_choices`, `resolve_schema_choices`, `validate_schema_values`, `build_schema_instance`, `apply_schema_updates`, `serialize_field_value`, `serialize_schema_values`, `deserialize_field_value`, `deserialize_schema_values` | Async choice resolution at boundaries, synchronous multi-field validation, instantiation, atomic updates, and persistence codecs |

## Field Specifiers & Metadata Specs

| Specifier | Spec Dataclass | Value Type | Supported Constraints & UI Hints |
| :--- | :--- | :--- | :--- |
| `bool_field(...)` | `BoolFieldSpec` | `bool` | `display_name`, `description` |
| `int_field(...)` | `IntFieldSpec` | `int` | `min`, `max`, `step`, `use_slider` (requires `min` & `max`; rejects `bool`) |
| `float_field(...)` | `FloatFieldSpec` | `float` | `min`, `max`, `step`, `use_slider` (finite only; requires `min` & `max`; rejects `bool`) |
| `str_field(...)` | `StrFieldSpec` | `str` | `max_length` (`>= 0`), `text_format` (`TextFormat`: `PLAIN`, `PASSWORD`, `EMAIL`, `URL`, `TEL`) |
| `date_field(...)` | `DateFieldSpec` | `datetime.date` | Rejects `datetime.datetime` |
| `time_field(...)` | `TimeFieldSpec` | `datetime.time` | Exact `datetime.time` validation |
| `datetime_field(...)` | `DatetimeFieldSpec` | `datetime.datetime` | Exact `datetime.datetime` validation |
| `enum_field(...)` | `EnumFieldSpec` | `Enum` subclass | Exact `Enum` subclass bound from annotation |
| `choice_field(...)` | `ChoiceFieldSpec[T]` | `str \| int \| float` | Static `Sequence[FieldChoice[T]]` or sync/async `ChoiceProvider[T]`, `allow_custom` |

-   **Nullable fields (`nullable=True`):** All nine `*_field()` specifiers
    accept `nullable: bool = False`. When `nullable=True`, the field must be
    annotated as `T | None` (optionally wrapped in `typing.Annotated[...]`),
    `validate_field_value()` accepts `None`, and UI/form projections encode and
    decode `clear=True` updates cleanly.
-   **Eager definition-time validation:** Constructors reject blank
    `display_name` values, `min > max`, `step <= 0`, `use_slider=True` without
    both `min` and `max`, negative `max_length`, invalid `text_format`,
    non-finite floats (`NaN`, `±inf`), duplicate static choice values, and
    defaults that violate their own constraints.
-   **Annotation enforcement:** `@field_schema` inspects every dataclass field
    at class-definition time, rejecting plain fields without a `*_field()`
    specifier or mismatched type annotations, and binds
    `EnumFieldSpec.enum_type` and `ChoiceFieldSpec.value_type` onto the stored
    specs.

## Validation, Choice Resolution, & Update Helpers

| Helper | Purpose |
| :--- | :--- |
| `is_field_schema(cls)` | Returns `True` if `cls` is a `@field_schema`-decorated dataclass |
| `get_field_specs(schema)` | Returns an immutable `Mapping[str, FieldSpec]` for a schema class or instance |
| `validate_field_value(spec, value)` | Synchronously validates and normalizes a single value (single validation rulebook shared with [UI Elements](ui_elements.md)) |
| `has_dynamic_choices(schema)` | Returns `True` if `schema` declares any dynamic `ChoiceProvider` field |
| `resolve_field_choices(spec)` | `async` helper resolving static sequences or sync/async `ChoiceProvider`s to `tuple[FieldChoice[T], ...]` |
| `resolve_schema_choices(schema)` | `async` boundary helper resolving all dynamic `ChoiceProvider` fields on `schema` once into a `dict[str, tuple[FieldChoice[Any], ...]]` |
| `validate_schema_values(schema, values, *, resolved_choices=None)` | Synchronously validates all keys/values, checking pre-resolved `resolved_choices` for dynamic `ChoiceProvider`s when `allow_custom=False` |
| `build_schema_instance(schema, values, *, ignore_invalid=False)` | Builds a validated schema instance (with `ignore_invalid=True` skipping stale/invalid keys so defaults apply) |
| `apply_schema_updates(current, updates)` | Atomically validates updates and returns `(updated_instance, changed_fields)` without mutating `current` |
| `serialize_field_value(value)` | Unwraps `Enum` members and validates a primitive value for database storage |
| `serialize_schema_values(schema)` | Serializes all fields of a `@field_schema` instance into primitive storage values |
| `deserialize_field_value(spec, raw)` | Coerces stored primitives (including `EnumFieldSpec` members) and validates against `spec` |
| `deserialize_schema_values(schema, values, *, ignore_invalid=False)` | Coerces and validates persisted mappings for a schema (skipping invalid/stale entries when `ignore_invalid=True`) |

> [!NOTE]
> `resolve_field_choices()` invokes synchronous `ChoiceProvider` callables
> directly on the `asyncio` event loop thread (and awaits returned `Awaitable`s
> when async). Synchronous providers must be fast and non-blocking; use an
> `async def` provider (or offload via `run_in_executor()`) for I/O such as
> hardware or serial port discovery.

## Usage Example

```python
from pulsarity._core.fields import (
    FieldChoice,
    FieldSchema,
    bool_field,
    choice_field,
    field_schema,
    int_field,
)


async def list_ports() -> tuple[FieldChoice[str], ...]:
    return (FieldChoice("USB 0", "/dev/ttyUSB0"),)


@field_schema
class SerialConfig(FieldSchema):
    port: str = choice_field(
        display_name_key=LocalizationKey("serial_port"),
        choices=list_ports,
        allow_custom=True,
    )
    baud_rate: int = int_field(
        default=115200, display_name_key=LocalizationKey("baud_rate"), min=9600
    )
    enabled: bool = bool_field(
        default=True, display_name_key=LocalizationKey("enabled")
    )
```
