# Typed Field Schemas

`backend/pulsarity/_core/utils/fields.py` provides a reusable, standard-library
typed dataclass schema and validation layer shared by timing interfaces and
other configurable backend subsystems.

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

## Field Specifiers & Metadata Specs

| Specifier | Spec Dataclass | Value Type | Supported Constraints |
| :--- | :--- | :--- | :--- |
| `bool_field(...)` | `BoolFieldSpec` | `bool` | `display_name`, `description` |
| `int_field(...)` | `IntFieldSpec` | `int` | `min`, `max`, `step` (rejects `bool`) |
| `float_field(...)` | `FloatFieldSpec` | `float` | `min`, `max`, `step` (finite only; rejects `bool`) |
| `str_field(...)` | `StrFieldSpec` | `str` | `max_length` (`>= 0`) |
| `enum_field(...)` | `EnumFieldSpec` | `Enum` subclass | Exact `Enum` subclass bound from annotation |
| `choice_field(...)` | `ChoiceFieldSpec[T]` | `str \| int \| float` | Static `Sequence[FieldChoice[T]]` or sync/async `ChoiceProvider[T]`, `allow_custom` |

-   **Eager definition-time validation:** Constructors reject blank
    `display_name` values, `min > max`, `step <= 0`, negative `max_length`,
    non-finite floats (`NaN`, `±inf`), duplicate static choice values, and
    defaults that violate their own constraints.
-   **Annotation enforcement:** `@field_schema` inspects every dataclass field
    at class-definition time, rejecting plain fields without a `*_field()`
    specifier or mismatched type annotations, and binds `EnumFieldSpec.enum_type`
    and `ChoiceFieldSpec.value_type` onto the stored specs.

## Validation, Choice Resolution, & Update Helpers

| Helper | Purpose |
| :--- | :--- |
| `is_field_schema(cls)` | Returns `True` if `cls` is a `@field_schema`-decorated dataclass |
| `get_field_specs(schema)` | Returns an immutable `Mapping[str, FieldSpec]` for a schema class or instance |
| `validate_field_value(spec, value)` | Synchronously validates and normalizes a single value (distinguishes `bool` from `int`/`float`) |
| `resolve_field_choices(spec)` | `async` helper resolving static sequences or sync/async `ChoiceProvider`s to `tuple[FieldChoice[T], ...]` |
| `validate_schema_values(schema, values)` | `async` helper validating all keys/values, including resolving dynamic `ChoiceProvider`s when `allow_custom=False` |
| `build_schema_instance(schema, values, *, ignore_invalid=False)` | Builds a validated schema instance (with `ignore_invalid=True` skipping stale/invalid keys so defaults apply) |
| `apply_schema_updates(current, updates)` | Atomically validates updates and returns `(updated_instance, changed_fields)` without mutating `current` |

## Usage Example

```python
from pulsarity._core.utils.fields import (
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
        display_name="Serial Port",
        choices=list_ports,
        allow_custom=True,
    )
    baud_rate: int = int_field(default=115200, display_name="Baud Rate", min=9600)
    enabled: bool = bool_field(default=True, display_name="Enabled")
```
