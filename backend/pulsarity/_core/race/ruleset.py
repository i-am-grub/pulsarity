"""Race ruleset protocol, format schemas, and registration."""

import inspect
import logging
from dataclasses import dataclass
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    NamedTuple,
    Protocol,
    Self,
    final,
    override,
)

from pulsarity._core import ctx
from pulsarity._core.fields import (
    FieldSchema,
    build_schema_instance,
    deserialize_schema_values,
    field_schema,
    is_field_schema,
)
from pulsarity._core.localization import LocalizationKey

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from pulsarity._core.database.event.raceformat import RaceFormat
    from pulsarity._core.timing_interface.timer_interface import FullLapData


logger = logging.getLogger(__name__)

_REQUIRED_METHODS = (
    "add_lap_record",
    "remove_lap_record",
    "is_slot_done",
    "all_slots_finished",
    "get_race_results",
    "get_slot_result",
    "get_laps_iterable",
)


@dataclass(frozen=True, slots=True)
class SlotResult[T]:
    """Basic class for representing race data.

    Supported types for generic include dataclasses (preferred)
    and dicts
    """

    position: int
    """result position"""
    slots: Sequence[int]
    """contributing slots"""
    data: T | None = None
    """additional data"""

    @override
    def __eq__(self, other: object):
        if isinstance(other, SlotResult):
            return self.position == other.position
        return NotImplemented

    @override
    def __ne__(self, other: object):
        if isinstance(other, SlotResult):
            return self.position != other.position
        return NotImplemented

    def __lt__(self, other: Self) -> bool:
        return self.position < other.position

    def __le__(self, other: Self) -> bool:
        return self.position <= other.position

    def __gt__(self, other: Self) -> bool:
        return self.position > other.position

    def __ge__(self, other: Self) -> bool:
        return self.position >= other.position

    @override
    def __hash__(self):
        return object.__hash__(self)


@field_schema
class RulesetCustomFields(FieldSchema):
    """Base class for race format custom fields."""


class SafeRaceFormat[T: RulesetCustomFields = RulesetCustomFields](NamedTuple):
    """Immutable for holding race format data."""

    stage_time_sec: int
    random_stage_delay: int
    unlimited_time: bool
    race_time_sec: int
    overtime_sec: int
    fields: T

    @property
    def overtime_enabled(self) -> bool:
        """Overtime is enabled in format."""
        return not self.unlimited_time and self.overtime_sec != 0

    @classmethod
    def from_format(cls, format_: RaceFormat) -> SafeRaceFormat[RulesetCustomFields]:
        """Build an immutable format from a database record and ruleset defaults.

        Validates stored database values against the ruleset's `@field_schema`
        custom fields definition, silently ignoring stale or invalid entries so
        schema defaults apply.

        Args:
            format_: Prefetched database `RaceFormat` instance.

        Returns:
            An immutable `SafeRaceFormat` carrying validated custom fields.

        Raises:
            KeyError: If `format_.ruleset_id` is not registered.
        """
        ruleset = ctx.ruleset_registry.get(format_.ruleset_id)
        raw_fields = {field.name: field.get_value() for field in format_.ruleset_fields}

        deserialized = deserialize_schema_values(
            ruleset.__meta__.fields,
            raw_fields,
            ignore_invalid=True,
        )

        fields_ = build_schema_instance(
            ruleset.__meta__.fields,
            deserialized,
            ignore_invalid=True,
        )

        return SafeRaceFormat(
            format_.stage_time_sec,
            format_.random_stage_delay,
            format_.unlimited_time,
            format_.race_time_sec,
            format_.overtime_sec,
            fields_,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class RulesetMeta:
    """Static metadata describing a registered `RaceRuleset` class."""

    uid: str
    """Ruleset unique identifier"""
    display_name_key: LocalizationKey
    """Localization key for the ruleset display name shown in the frontend"""
    description_key: LocalizationKey | None = None
    """Optional localization key for the ruleset description shown in the frontend"""
    fields: type[RulesetCustomFields] = RulesetCustomFields
    """Custom `@field_schema` subclass of `RulesetCustomFields` for the ruleset"""


class RaceRuleset[
    T: RulesetCustomFields = RulesetCustomFields,
    U: Any = Any,
](Protocol):
    """Structural protocol for processing race lap data and scoring results."""

    __meta__: ClassVar[RulesetMeta]
    """Static class metadata for this ruleset."""

    def __init__(self, race_format: SafeRaceFormat[T]) -> None:
        """Class initializer.

        Args:
            race_format: The active race format
        """
        ...

    def add_lap_record(self, slot: int, record: FullLapData) -> int | None:
        """Add lap record to the ruleset instance.

        Args:
            slot: The slot to assign the lap record
            record: The lap record to add

        Returns:
            The key for the slot record or None if the record was not added
        """
        ...

    def remove_lap_record(self, slot: int, key: int) -> None:
        """Remove lap record from the ruleset instance.

        Args:
            slot: Slot where the lap record is stored
            key: The key of the slot lap record

        Raises:
            KeyError: key not found
        """
        ...

    def is_slot_done(self, slot_num: int) -> bool:
        """Check if the slot has finished.

        Args:
            slot_num: Slot number

        Returns:
            Done status
        """
        ...

    def all_slots_finished(self) -> bool:
        """Check if all the slots have finished.

        Returns:
            Finished status
        """
        ...

    def get_race_results(self) -> Sequence[SlotResult[U]]:
        """Get the results of the race.

        Returns:
            A sequence of the results for all the slots
        """
        ...

    def get_slot_result(self, slot_num: int) -> SlotResult[U] | None:
        """Get the race results for a slot.

        Args:
            slot_num: The slot number

        Returns:
            The results for the slot
        """
        ...

    def get_laps_iterable(self) -> Iterable[FullLapData]:
        """Gets all of the laps stored by the race ruleset.

        Returns:
            An iterable of the lap data
        """
        ...


def _validate_ruleset_meta(meta: object) -> RulesetMeta:
    """Validate `RulesetMeta` attributes and field schema class."""
    if not isinstance(meta, RulesetMeta):
        msg = "Race ruleset must define a RulesetMeta '__meta__' attribute"
        raise TypeError(msg)

    if not isinstance(meta.uid, str) or not meta.uid.strip():
        msg = "RulesetMeta.uid must be a non-empty string"
        raise ValueError(msg)

    if not isinstance(meta.display_name_key, LocalizationKey):
        msg = "RulesetMeta.display_name_key must be a LocalizationKey instance"
        raise TypeError(msg)

    if meta.description_key is not None and not isinstance(
        meta.description_key, LocalizationKey
    ):
        msg = "RulesetMeta.description_key must be a LocalizationKey instance"
        raise TypeError(msg)

    if (
        not isinstance(meta.fields, type)
        or not issubclass(meta.fields, RulesetCustomFields)
        or not is_field_schema(meta.fields)
    ):
        msg = (
            "RulesetMeta.fields must be a @field_schema subclass of RulesetCustomFields"
        )
        raise TypeError(msg)

    return meta


@final
class RulesetRegistry:
    """Registry for concrete `RaceRuleset`-conforming classes."""

    __slots__ = ("_registered",)

    def __init__(self) -> None:
        """Initialize an empty race ruleset registry."""
        self._registered: dict[str, type[RaceRuleset[Any, Any]]] = {}

    def register[T: RaceRuleset[Any, Any]](self, ruleset_class: type[T]) -> type[T]:
        """Register a `RaceRuleset`-conforming class. Can be used as a decorator.

        Args:
            ruleset_class: Concrete race ruleset class to register.

        Raises:
            TypeError: If `ruleset_class` is not a concrete class with valid
                `RulesetMeta`, `LocalizationKey`s, `@field_schema` fields type,
                and required methods.
            ValueError: If `RulesetMeta.uid` is empty or whitespace-only.
            RuntimeError: If a ruleset with the same `uid` is already registered.

        Returns:
            The registered `ruleset_class`.
        """
        if not isinstance(ruleset_class, type):
            msg = "Attempted to register a non-class race ruleset"
            raise TypeError(msg)

        if inspect.isabstract(ruleset_class) or getattr(
            ruleset_class, "_is_protocol", False
        ):
            msg = "Attempted to register an abstract race ruleset"
            raise TypeError(msg)

        meta = _validate_ruleset_meta(getattr(ruleset_class, "__meta__", None))

        if meta.uid in self._registered:
            msg = "Interface type with matching identifier already registered"
            raise RuntimeError(msg)

        for method_name in _REQUIRED_METHODS:
            member = getattr(ruleset_class, method_name, None)
            protocol_member = getattr(RaceRuleset, method_name, None)
            if not callable(member) or member is protocol_member:
                msg = f"Race ruleset must implement callable method '{method_name}'"
                raise TypeError(msg)

        self._registered[meta.uid] = ruleset_class
        return ruleset_class

    def list_registered(self) -> tuple[type[RaceRuleset[Any, Any]], ...]:
        """Return all registered race ruleset classes."""
        return tuple(self._registered.values())

    def get(self, ruleset_uid: str) -> type[RaceRuleset[Any, Any]]:
        """Get the ruleset class for the provided uid.

        Args:
            ruleset_uid: The uid of the ruleset.

        Returns:
            The ruleset type for the provided uid.

        Raises:
            KeyError: If `ruleset_uid` is not registered.
        """
        try:
            return self._registered[ruleset_uid]
        except KeyError:
            logger.exception(
                "ruleset for format is not registered in the system. Key id: %s",
                ruleset_uid,
            )
            raise

    def clear(self) -> None:
        """Clear all registered race rulesets."""
        self._registered.clear()


def register_ruleset[T: RaceRuleset[Any, Any]](
    interface_class: type[T],
) -> type[T]:
    """Decorator registering :py:class:`~pulsarity.api.ruleset.RaceRuleset` classes.

    Args:
        interface_class: The race ruleset class to register.

    Returns:
        The registered race ruleset class.
    """
    return ctx.ruleset_registry.register(interface_class)
