"""Runtime choice resolution, schema validation, and instance update helpers."""

from collections.abc import Awaitable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from pulsarity._core.fields.schema import FieldSchema, get_field_specs
from pulsarity._core.fields.specs import (
    ChoiceFieldSpec,
    ChoiceValue,
    FieldChoice,
    FieldValue,
    is_choice_provider,
    validate_field_value,
    validate_static_choices,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


def has_dynamic_choices(schema: type[FieldSchema] | FieldSchema) -> bool:
    """Return whether `schema` declares any dynamic `ChoiceProvider` fields.

    Args:
        schema: The `@field_schema` class or instance.

    Returns:
        `True` if at least one `ChoiceFieldSpec` uses a callable provider.
    """
    return any(
        isinstance(spec, ChoiceFieldSpec) and is_choice_provider(spec.choices)
        for spec in get_field_specs(schema).values()
    )


async def resolve_field_choices[T: ChoiceValue](
    spec: ChoiceFieldSpec[T],
) -> tuple[FieldChoice[T], ...]:
    """Resolve static or dynamic (sync/async) choices for a `ChoiceFieldSpec`.

    Args:
        spec: The choice field specification.

    Returns:
        A tuple of `FieldChoice` entries.

    Raises:
        TypeError: If a provider returns invalid choice objects or value types.
        ValueError: If a provider returns duplicate choice values.
    """
    choices = spec.choices

    if not is_choice_provider(choices):
        return tuple(choices)

    provided = choices()

    if isinstance(provided, Awaitable):
        raw_choices = await provided
        return validate_static_choices(raw_choices, spec.value_type)

    return validate_static_choices(provided, spec.value_type)


async def resolve_schema_choices(
    schema: type[FieldSchema] | FieldSchema,
) -> dict[str, tuple[FieldChoice[Any], ...]]:
    """Resolve all dynamic `ChoiceProvider` fields on `schema` once.

    Args:
        schema: The `@field_schema` class or instance.

    Returns:
        Mapping from dynamic choice field names to validated `FieldChoice`
        tuples. Static choice fields are omitted because their choices are
        already materialized on the spec.

    Raises:
        TypeError: If a provider returns invalid choice objects or value types.
        ValueError: If a provider returns duplicate choice values.
    """
    resolved: dict[str, tuple[FieldChoice[Any], ...]] = {}

    for field_name, spec in get_field_specs(schema).items():
        if isinstance(spec, ChoiceFieldSpec) and is_choice_provider(spec.choices):
            resolved[field_name] = await resolve_field_choices(spec)

    return resolved


def validate_schema_values(
    schema: type[FieldSchema] | FieldSchema,
    values: Mapping[str, object],
    *,
    resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
) -> dict[str, FieldValue]:
    """Validate a mapping of field values synchronously.

    Args:
        schema: The `@field_schema` class or instance.
        values: Mapping of field names to candidate values.
        resolved_choices: Optional pre-resolved choices for dynamic
            `ChoiceProvider` fields (from `resolve_schema_choices()`).

    Returns:
        A new dictionary of validated field values.

    Raises:
        ValueError: If an unknown field name or invalid value is provided.
        TypeError: If a value has an incompatible type.
        RuntimeError: If a dynamic `ChoiceProvider` field with
            `allow_custom=False` was not pre-resolved in `resolved_choices`.
    """
    specs = get_field_specs(schema)
    validated: dict[str, FieldValue] = {}

    for key, raw_val in values.items():
        if key not in specs:
            msg = f"Unknown field '{key}'"
            raise ValueError(msg)

        spec = specs[key]
        val = validate_field_value(spec, raw_val)

        if (
            isinstance(spec, ChoiceFieldSpec)
            and is_choice_provider(spec.choices)
            and not spec.allow_custom
        ):
            choices = (
                resolved_choices.get(key) if resolved_choices is not None else None
            )

            if choices is None:
                msg = (
                    f"Dynamic choices for field '{key}' ({spec.display_name}) "
                    "must be pre-resolved before synchronous validation"
                )
                raise RuntimeError(msg)

            if val not in {c.value for c in choices}:
                msg = f"{val!r} is not a valid choice for {spec.display_name}"
                raise ValueError(msg)

        validated[key] = val

    return validated


def build_schema_instance[T: FieldSchema](
    schema: type[T],
    values: Mapping[str, object],
    *,
    ignore_invalid: bool = False,
) -> T:
    """Build a `@field_schema` instance from a mapping of field values.

    Args:
        schema: The `@field_schema` class to instantiate.
        values: Mapping of field names to candidate values.
        ignore_invalid: When `True`, silently skip unknown keys and invalid
            values so field defaults apply. When `False`, raise on errors.

    Returns:
        An instance of `schema`.

    Raises:
        ValueError: If an unknown field or constraint violation occurs in strict mode.
        TypeError: If a value has the wrong type or a required field is missing.
    """
    specs = get_field_specs(schema)
    validated: dict[str, FieldValue] = {}

    for key, raw_val in values.items():
        spec = specs.get(key)

        if spec is None:
            if ignore_invalid:
                continue
            msg = f"Unknown field '{key}'"
            raise ValueError(msg)

        try:
            validated[key] = validate_field_value(spec, raw_val)
        except TypeError, ValueError:
            if ignore_invalid:
                continue
            raise

    return schema(**validated)


def apply_schema_updates[T: FieldSchema](
    current: T,
    updates: Mapping[str, object],
) -> tuple[T, frozenset[str]]:
    """Validate and apply updates to an existing `@field_schema` instance.

    Args:
        current: The current schema instance.
        updates: Mapping of field names to new candidate values.

    Returns:
        A tuple of `(updated_instance, changed_field_names)`. If no field
        values actually changed, returns `(current, frozenset())`.

    Raises:
        ValueError: If an unknown field name or constraint violation is provided.
        TypeError: If a value has an incompatible type.
    """
    specs = get_field_specs(current)
    validated: dict[str, FieldValue] = {}

    for key, raw_val in updates.items():
        spec = specs.get(key)

        if spec is None:
            msg = f"Unknown field '{key}'"
            raise ValueError(msg)

        validated[key] = validate_field_value(spec, raw_val)

    changed = frozenset(
        key for key, val in validated.items() if getattr(current, key) != val
    )
    if not changed:
        return current, frozenset()

    return replace(current, **validated), changed
