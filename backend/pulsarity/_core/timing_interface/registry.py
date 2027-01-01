"""Central registry and decorator for `TimerInterface` plugin classes."""

import inspect
from dataclasses import dataclass, replace
from dataclasses import fields as dc_fields
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    final,
    get_args,
    get_origin,
    get_type_hints,
)

from pulsarity._core import ctx
from pulsarity._core.fields import FieldSchema, is_field_schema
from pulsarity._core.localization import LocalizationKey
from pulsarity._core.timing_interface.timer_interface import (
    _NODE_ACTION_ATTR,
    _TIMER_ACTION_ATTR,
    ActionSpec,
    NodeFieldOptions,
    NodeSettings,
    TimerConfig,
    TimerInterface,
    TimerMeta,
    TimerSettings,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

_REQUIRED_ASYNC_METHODS = (
    "start",
    "shutdown",
    "apply_timer_settings",
    "apply_node_settings",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RegisteredTimerSpec:
    """Registered timer interface class along with its static metadata and actions."""

    cls: type[TimerInterface[Any, Any, Any]]
    """Concrete `TimerInterface` subclass registered for instantiation."""

    meta: TimerMeta
    """Static `TimerMeta` declared on `cls`."""

    timer_actions: Mapping[str, ActionSpec]
    """Read-only mapping of timer-level `@timer_action` specs keyed by UID."""

    node_actions: Mapping[str, ActionSpec]
    """Read-only mapping of per-node `@node_action` specs keyed by UID."""

    node_field_options: Mapping[str, NodeFieldOptions]
    """Read-only mapping of `NodeSettings` field names to `NodeFieldOptions`."""


def _extract_field_node_options(field_name: str, ann: Any) -> NodeFieldOptions:
    """Extract at most one `NodeFieldOptions` instance from `Annotated[...]`."""
    found: list[NodeFieldOptions] = []
    current = ann

    while get_origin(current) is Annotated:
        args = get_args(current)
        current = args[0]
        found.extend(meta for meta in args[1:] if isinstance(meta, NodeFieldOptions))

    if len(found) > 1:
        msg = f"Field '{field_name}' may define at most one NodeFieldOptions"
        raise TypeError(msg)

    return found[0] if found else NodeFieldOptions()


def _extract_node_field_options(
    schema: type[NodeSettings],
) -> Mapping[str, NodeFieldOptions]:
    """Extract `NodeFieldOptions` metadata for every field on `schema`."""
    annotations = get_type_hints(schema, include_extras=True)
    options = {
        dc_field.name: _extract_field_node_options(
            dc_field.name,
            annotations.get(dc_field.name),
        )
        for dc_field in dc_fields(schema)
    }
    return MappingProxyType(options)


def _validate_schema_type(
    schema: object, expected_base: type[FieldSchema], label: str
) -> None:
    """Ensure `schema` is a `@field_schema` subclass of `expected_base`.

    Args:
        schema: Candidate schema class from `TimerMeta`.
        expected_base: Required base marker (`TimerConfig`, `TimerSettings`, or
            `NodeSettings`).
        label: Attribute name used in error messages.

    Raises:
        TypeError: If `schema` is not a `@field_schema` subclass of
            `expected_base`.
    """
    if (
        not isinstance(schema, type)
        or not issubclass(schema, expected_base)
        or not is_field_schema(schema)
    ):
        msg = f"{label} must be a @field_schema subclass of {expected_base.__name__}"
        raise TypeError(msg)


def _collect_actions(
    interface: type[Any],
) -> tuple[Mapping[str, ActionSpec], Mapping[str, ActionSpec]]:
    """Discover and validate `@timer_action` and `@node_action` methods on `interface`.

    Args:
        interface: Concrete `TimerInterface` class being registered.

    Returns:
        Tuple of `(timer_actions, node_actions)` immutable mappings keyed by UID.

    Raises:
        TypeError: If any decorated action is not an `async def` coroutine.
        ValueError: If duplicate action UIDs exist within timer or node scope.
    """
    timer_actions: dict[str, ActionSpec] = {}
    node_actions: dict[str, ActionSpec] = {}

    for attr_name, member in inspect.getmembers_static(interface):
        t_spec = getattr(member, _TIMER_ACTION_ATTR, None)

        if isinstance(t_spec, ActionSpec):
            if not inspect.iscoroutinefunction(member):
                msg = f"Timer action '{attr_name}' must be an async method"
                raise TypeError(msg)

            if t_spec.uid in timer_actions:
                msg = f"Duplicate timer action uid '{t_spec.uid}'"
                raise ValueError(msg)

            timer_actions[t_spec.uid] = replace(t_spec, attr_name=attr_name)

        n_spec = getattr(member, _NODE_ACTION_ATTR, None)

        if isinstance(n_spec, ActionSpec):
            if not inspect.iscoroutinefunction(member):
                msg = f"Node action '{attr_name}' must be an async method"
                raise TypeError(msg)

            if n_spec.uid in node_actions:
                msg = f"Duplicate node action uid '{n_spec.uid}'"
                raise ValueError(msg)

            node_actions[n_spec.uid] = replace(n_spec, attr_name=attr_name)

    return MappingProxyType(timer_actions), MappingProxyType(node_actions)


@final
class TimerRegistry:
    """Registry for concrete `TimerInterface`-conforming classes."""

    __slots__ = ("_registered",)

    def __init__(self) -> None:
        """Initialize an empty timer interface registry."""
        self._registered: dict[str, RegisteredTimerSpec] = {}

    def register[T: TimerInterface[Any, Any, Any]](self, interface: type[T]) -> type[T]:
        """Register a `TimerInterface`-conforming class for instantiation.

        Can be used directly or via `@register_timer`.

        Args:
            interface: Concrete asyncio timer interface class to register.

        Returns:
            The registered `interface` class.

        Raises:
            TypeError: If `interface` is not a concrete class with valid
                `TimerMeta`, `@field_schema` types, and async methods.
            ValueError: If metadata identifiers or action UIDs are invalid.
            RuntimeError: If an interface with the same `uid` is already registered.
        """
        if not isinstance(interface, type):
            msg = "Attempted to register a non-class timer interface"
            raise TypeError(msg)

        if inspect.isabstract(interface):
            msg = "Attempted to register an abstract timing interface type"
            raise TypeError(msg)

        meta = getattr(interface, "__meta__", None)
        if not isinstance(meta, TimerMeta):
            msg = "Timer interface must define a TimerMeta '__meta__' attribute"
            raise TypeError(msg)

        if not isinstance(meta.uid, str) or not meta.uid.strip():
            msg = "TimerMeta.uid must be a non-empty string"
            raise ValueError(msg)

        if not isinstance(meta.display_name_key, LocalizationKey):
            msg = "TimerMeta.display_name_key must be a LocalizationKey instance"
            raise TypeError(msg)

        if meta.description_key is not None and not isinstance(
            meta.description_key, LocalizationKey
        ):
            msg = "TimerMeta.description_key must be a LocalizationKey instance"
            raise TypeError(msg)

        if meta.uid in self._registered:
            msg = "Interface type with matching identifier already registered"
            raise RuntimeError(msg)

        _validate_schema_type(meta.config_fields, TimerConfig, "config_fields")
        _validate_schema_type(meta.timer_settings, TimerSettings, "timer_settings")
        _validate_schema_type(meta.node_settings, NodeSettings, "node_settings")

        for method_name in _REQUIRED_ASYNC_METHODS:
            member = getattr(interface, method_name, None)

            if not inspect.iscoroutinefunction(member):
                msg = f"Timer interface method '{method_name}' must be async"
                raise TypeError(msg)

        timer_actions, node_actions = _collect_actions(interface)
        node_field_options = _extract_node_field_options(meta.node_settings)
        self._registered[meta.uid] = RegisteredTimerSpec(
            cls=interface,
            meta=meta,
            timer_actions=timer_actions,
            node_actions=node_actions,
            node_field_options=node_field_options,
        )

        return interface

    def list_registered(self) -> tuple[RegisteredTimerSpec, ...]:
        """Return all registered timer interface specifications."""
        return tuple(self._registered.values())

    def get(self, uid: str) -> RegisteredTimerSpec:
        """Return the registered specification for `uid`.

        Args:
            uid: Registered timer interface identifier.

        Returns:
            The matching `RegisteredTimerSpec`.

        Raises:
            KeyError: If no interface is registered under `uid`.
        """
        return self._registered[uid]

    def clear(self) -> None:
        """Clear all registered timer interfaces."""
        self._registered.clear()


def register_timer[T: TimerInterface[Any, Any, Any]](
    interface_class: type[T],
) -> type[T]:
    """Decorator used for registering `TimerInterface`-conforming classes.

    Args:
        interface_class: The timer interface class to register.

    Returns:
        The registered timer interface class.
    """
    return ctx.timer_registry.register(interface_class)
