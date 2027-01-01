"""Pure NodeSettings overlay resolution and event-DB override persistence."""

from __future__ import annotations

from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from tortoise.transactions import in_transaction

from pulsarity._core import ctx
from pulsarity._core.database.event.heat import Heat
from pulsarity._core.database.event.pilot import Pilot
from pulsarity._core.database.event.slot import Slot
from pulsarity._core.database.event.timer_overlay import (
    ANY_NODE_INDEX,
    ANY_TIMER_UUID,
    PilotTimerOverride,
    SlotTimerOverride,
)
from pulsarity._core.fields import (
    apply_schema_updates,
    deserialize_schema_values,
    get_field_specs,
    has_dynamic_choices,
    resolve_schema_choices,
    serialize_field_value,
    validate_schema_values,
)
from pulsarity._core.timing_interface._persistence import filter_valid_choices
from pulsarity._core.timing_interface.timer_interface import OverlayScope

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterable, Mapping, Sequence

    from pulsarity._core.fields import FieldChoice
    from pulsarity._core.timing_interface.registry import RegisteredTimerSpec
    from pulsarity._core.timing_interface.timer_interface import NodeSettings


@dataclass(frozen=True, slots=True, kw_only=True)
class PilotOverrideRow:
    """In-memory snapshot of a `PilotTimerOverride` row."""

    pilot_id: int
    """Owning `Pilot` primary key."""
    timer_uid: str
    """Registered `TimerMeta.uid`."""
    timer_uuid: str
    """32-char lowercase hex `TimerInstance.uuid`, or `""` for any instance."""
    node_index: int
    """Zero-based node index, or `-1` for any node."""
    name: str
    """Target `NodeSettings` field name."""
    value: object
    """Decoded stored value."""


@dataclass(frozen=True, slots=True, kw_only=True)
class SlotOverrideRow:
    """In-memory snapshot of a `SlotTimerOverride` row."""

    slot_id: int
    """Owning `Slot` primary key."""
    timer_uid: str
    """Registered `TimerMeta.uid`."""
    timer_uuid: str
    """32-char lowercase hex `TimerInstance.uuid`, or `""` for any instance."""
    name: str
    """Target `NodeSettings` field name."""
    value: object
    """Decoded stored value."""


@dataclass(frozen=True, slots=True, kw_only=True)
class HeatSlotBinding:
    """Immutable mapping from a heat's lane `node_index` to its `Slot` and `Pilot`."""

    slot_id: int
    """`Slot` primary key."""
    pilot_id: int
    """Assigned `Pilot` primary key."""
    node_index: int
    """Zero-based lane/node index (`Slot.index`)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class HeatOverlaySnapshot:
    """Immutable snapshot of a heat's slots and relevant pilot/slot overrides."""

    heat_id: int
    """Loaded `Heat` primary key."""
    slots_by_node: Mapping[int, HeatSlotBinding]
    """`HeatSlotBinding` records keyed by `node_index`."""
    pilot_overrides: tuple[PilotOverrideRow, ...]
    """All `PilotTimerOverride` rows for pilots in this heat."""
    slot_overrides: tuple[SlotOverrideRow, ...]
    """All `SlotTimerOverride` rows for slots in this heat."""

    def slot_id_by_node(self) -> Mapping[int, int]:
        """Return an immutable `node_index -> slot_id` mapping for this heat."""
        return MappingProxyType(
            {
                node_index: binding.slot_id
                for node_index, binding in self.slots_by_node.items()
            }
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedNodeOverlay:
    """Resolved overlay field values and field names for one active timer node."""

    values: Mapping[str, object]
    """Validated domain values keyed by `NodeSettings` field name."""
    overlaid_fields: frozenset[str]
    """Field names actively overridden by this overlay."""


def normalize_timer_uuid(timer_uuid: uuid.UUID | None) -> str:
    """Convert an optional `UUID` into the 32-char hex DB key or `""` sentinel."""
    if timer_uuid is None:
        return ANY_TIMER_UUID

    return timer_uuid.hex


def validate_overlay_fields(
    spec: RegisteredTimerSpec,
    field_names: Iterable[str],
    *,
    node_index: int | None,
    is_slot: bool,
) -> None:
    """Validate that `field_names` are eligible for the requested overlay scope.

    Args:
        spec: Registered timer specification for the target `timer_uid`.
        field_names: Candidate `NodeSettings` field names to override.
        node_index: Optional node index (`None` for any node) when `is_slot=False`.
        is_slot: `True` for `SlotTimerOverride`, `False` for `PilotTimerOverride`.

    Raises:
        ValueError: If `node_index` is negative, a field is unknown, a field has
            `OverlayScope.NONE`, or a `PILOT`-scoped field targets a specific
            `node_index`.
    """
    if not is_slot and node_index is not None and node_index < 0:
        msg = f"node_index must be >= 0 or None, got {node_index}"
        raise ValueError(msg)

    for name in field_names:
        options = spec.node_field_options.get(name)

        if options is None:
            msg = f"Unknown NodeSettings field '{name}' for timer '{spec.meta.uid}'"
            raise ValueError(msg)

        if options.overlay is OverlayScope.NONE:
            msg = f"Field '{name}' on timer '{spec.meta.uid}' is not overlayable"
            raise ValueError(msg)

        if (
            not is_slot
            and node_index is not None
            and options.overlay is OverlayScope.PILOT
        ):
            msg = (
                f"Field '{name}' on timer '{spec.meta.uid}' has OverlayScope.PILOT "
                "and cannot target a specific node_index"
            )
            raise ValueError(msg)


def _merge_tier_values(
    spec: RegisteredTimerSpec,
    tier_raw: dict[str, object],
    resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None,
    target: dict[str, object],
) -> None:
    """Deserialize and choice-filter a single tier before merging into `target`."""
    if not tier_raw:
        return

    deserialized = deserialize_schema_values(
        spec.meta.node_settings,
        tier_raw,
        ignore_invalid=True,
    )
    filtered = filter_valid_choices(
        spec.meta.node_settings,
        deserialized,
        resolved_choices,
    )
    target.update(filtered)


def resolve_node_overlay(
    *,
    spec: RegisteredTimerSpec,
    timer_uuid: uuid.UUID,
    binding: HeatSlotBinding,
    snapshot: HeatOverlaySnapshot,
    resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
) -> ResolvedNodeOverlay:
    """Resolve effective overlay values across all 6 precedence tiers.

    Precedence (lowest to highest):
        1. `PilotTimerOverride(timer_uid, "", -1)`
        2. `PilotTimerOverride(timer_uid, "", node_index)` (`PILOT_NODE` only)
        3. `PilotTimerOverride(timer_uid, timer_uuid, -1)`
        4. `PilotTimerOverride(timer_uid, timer_uuid, node_index)` (`PILOT_NODE` only)
        5. `SlotTimerOverride(timer_uid, "")`
        6. `SlotTimerOverride(timer_uid, timer_uuid)`
    """
    timer_uid = spec.meta.uid
    timer_hex = timer_uuid.hex
    node_index = binding.node_index
    pilot_id = binding.pilot_id
    slot_id = binding.slot_id
    node_field_options = spec.node_field_options
    resolved: dict[str, object] = {}

    pilot_tiers: tuple[tuple[str, int, bool], ...] = (
        (ANY_TIMER_UUID, ANY_NODE_INDEX, False),
        (ANY_TIMER_UUID, node_index, True),
        (timer_hex, ANY_NODE_INDEX, False),
        (timer_hex, node_index, True),
    )

    for target_uuid, target_node, require_node_scope in pilot_tiers:
        tier_raw: dict[str, object] = {}

        for row in snapshot.pilot_overrides:
            if (
                row.pilot_id != pilot_id
                or row.timer_uid != timer_uid
                or row.timer_uuid != target_uuid
                or row.node_index != target_node
            ):
                continue

            opt = node_field_options.get(row.name)

            if opt is None or opt.overlay is OverlayScope.NONE:
                continue

            if require_node_scope and opt.overlay is not OverlayScope.PILOT_NODE:
                continue

            tier_raw[row.name] = row.value

        _merge_tier_values(spec, tier_raw, resolved_choices, resolved)

    slot_tiers: tuple[str, ...] = (ANY_TIMER_UUID, timer_hex)

    for target_uuid in slot_tiers:
        tier_raw = {}

        for row in snapshot.slot_overrides:
            if (
                row.slot_id != slot_id
                or row.timer_uid != timer_uid
                or row.timer_uuid != target_uuid
            ):
                continue

            opt = node_field_options.get(row.name)

            if opt is None or opt.overlay is OverlayScope.NONE:
                continue

            tier_raw[row.name] = row.value

        _merge_tier_values(spec, tier_raw, resolved_choices, resolved)

    return ResolvedNodeOverlay(
        values=MappingProxyType(resolved),
        overlaid_fields=frozenset(resolved),
    )


def resolve_effective_node_settings[T: NodeSettings](
    baseline: T,
    overlay: ResolvedNodeOverlay | None,
) -> tuple[T, frozenset[str]]:
    """Layer `overlay` on top of `baseline` and return `(effective, changed)`."""
    if overlay is None or not overlay.values:
        return baseline, frozenset()

    return apply_schema_updates(baseline, overlay.values)


def merge_hardware_baseline[T: NodeSettings](
    baseline: T,
    hardware_node: T,
    overlaid_fields: frozenset[str],
) -> T:
    """Merge non-overlaid `hardware_node` fields into `baseline`.

    Preserves `baseline` values for every field in `overlaid_fields` so active
    overlays pushed to hardware never overwrite `system.db` baselines.
    """
    updates: dict[str, Any] = {}

    for name in get_field_specs(baseline):
        if name in overlaid_fields:
            continue

        hw_val = getattr(hardware_node, name)

        if getattr(baseline, name) != hw_val:
            updates[name] = hw_val

    if not updates:
        return baseline

    return replace(baseline, **updates)


async def load_heat_overlay_snapshot(heat_id: int) -> HeatOverlaySnapshot:
    """Load all slots and relevant pilot/slot overrides for `heat_id`.

    Raises:
        LookupError: If no `Heat` exists with `heat_id`.
    """
    if not await Heat.filter(id=heat_id).exists():
        msg = f"Heat with id={heat_id} does not exist"
        raise LookupError(msg)

    slots = (
        await Slot.filter(heat_id=heat_id)
        .order_by("index")
        .values_list("id", "pilot_id", "index")
    )
    slots_by_node: dict[int, HeatSlotBinding] = {}
    pilot_ids: set[int] = set()
    slot_ids: list[int] = []

    for raw_slot_id, raw_pilot_id, raw_index in slots:
        slot_id = int(raw_slot_id)
        pilot_id = int(raw_pilot_id)
        node_index = int(raw_index)
        slots_by_node[node_index] = HeatSlotBinding(
            slot_id=slot_id,
            pilot_id=pilot_id,
            node_index=node_index,
        )
        pilot_ids.add(pilot_id)
        slot_ids.append(slot_id)

    pilot_rows: tuple[PilotOverrideRow, ...] = ()

    if pilot_ids:
        db_pilot_rows = await PilotTimerOverride.filter(pilot_id__in=tuple(pilot_ids))
        pilot_rows = tuple(
            PilotOverrideRow(
                pilot_id=int(row.pilot_id),
                timer_uid=row.timer_uid,
                timer_uuid=row.timer_uuid,
                node_index=row.node_index,
                name=row.name,
                value=row.get_value(),
            )
            for row in db_pilot_rows
        )

    slot_rows: tuple[SlotOverrideRow, ...] = ()

    if slot_ids:
        db_slot_rows = await SlotTimerOverride.filter(slot_id__in=tuple(slot_ids))
        slot_rows = tuple(
            SlotOverrideRow(
                slot_id=int(row.slot_id),
                timer_uid=row.timer_uid,
                timer_uuid=row.timer_uuid,
                name=row.name,
                value=row.get_value(),
            )
            for row in db_slot_rows
        )

    return HeatOverlaySnapshot(
        heat_id=heat_id,
        slots_by_node=MappingProxyType(slots_by_node),
        pilot_overrides=pilot_rows,
        slot_overrides=slot_rows,
    )


async def _ensure_pilot_exists(pilot_id: int) -> None:
    """Verify that `Pilot(id=pilot_id)` exists in `event.db`."""
    if not await Pilot.filter(id=pilot_id).exists():
        msg = f"Pilot with id={pilot_id} does not exist"
        raise LookupError(msg)


async def _ensure_slot_exists(slot_id: int) -> None:
    """Verify that `Slot(id=slot_id)` exists in `event.db`."""
    if not await Slot.filter(id=slot_id).exists():
        msg = f"Slot with id={slot_id} does not exist"
        raise LookupError(msg)


async def _validate_and_encode_updates(
    timer_uid: str,
    updates: Mapping[str, object],
    *,
    node_index: int | None,
    is_slot: bool,
) -> dict[str, dict[str, Any]]:
    """Validate overlay updates against `TimerRegistry` and encode DB columns."""
    spec = ctx.timer_registry.get(timer_uid)
    validate_overlay_fields(
        spec,
        updates,
        node_index=node_index,
        is_slot=is_slot,
    )
    resolved_choices = (
        await resolve_schema_choices(spec.meta.node_settings)
        if has_dynamic_choices(spec.meta.node_settings)
        else None
    )
    validated = validate_schema_values(
        spec.meta.node_settings,
        updates,
        resolved_choices=resolved_choices,
    )
    return {
        name: PilotTimerOverride.encode_value_columns(serialize_field_value(val))
        for name, val in validated.items()
    }


async def _upsert_override_rows(
    model_cls: type[PilotTimerOverride] | type[SlotTimerOverride],
    key_kwargs: Mapping[str, object],
    encoded: Mapping[str, dict[str, Any]],
) -> None:
    """Upsert typed override rows for `key_kwargs` in a single transaction."""
    conn_name = model_cls._meta.default_connection

    async with in_transaction(conn_name):
        existing = await model_cls.filter(
            **key_kwargs,
            name__in=tuple(encoded),
        )
        existing_by_name = {row.name: row for row in existing}
        to_create: list[PilotTimerOverride | SlotTimerOverride] = []

        for name, columns in encoded.items():
            row = existing_by_name.get(name)

            if row is not None:
                for col, col_val in columns.items():
                    setattr(row, col, col_val)

                await row.save()
            else:
                to_create.append(
                    model_cls(
                        **key_kwargs,
                        name=name,
                        **columns,
                    )
                )

        if to_create:
            await model_cls.bulk_create(to_create)


async def _delete_override_rows(
    model_cls: type[PilotTimerOverride] | type[SlotTimerOverride],
    key_kwargs: Mapping[str, object],
    field_names: Iterable[str] | None,
) -> int:
    """Delete matching override rows for `key_kwargs` in a single transaction."""
    conn_name = model_cls._meta.default_connection

    async with in_transaction(conn_name):
        query = model_cls.filter(**key_kwargs)

        if field_names is not None:
            names = tuple(field_names)

            if not names:
                return 0

            query = query.filter(name__in=names)

        return await query.delete()


async def get_pilot_overrides(
    pilot_id: int,
    timer_uid: str,
    *,
    timer_uuid: uuid.UUID | None = None,
    node_index: int | None = None,
) -> dict[str, object]:
    """Return stored `PilotTimerOverride` values for the exact target key."""
    await _ensure_pilot_exists(pilot_id)

    if node_index is not None and node_index < 0:
        msg = f"node_index must be >= 0 or None, got {node_index}"
        raise ValueError(msg)

    target_uuid = normalize_timer_uuid(timer_uuid)
    target_node = ANY_NODE_INDEX if node_index is None else node_index
    rows = await PilotTimerOverride.filter(
        pilot_id=pilot_id,
        timer_uid=timer_uid,
        timer_uuid=target_uuid,
        node_index=target_node,
    )
    return {row.name: row.get_value() for row in rows}


async def set_pilot_overrides(
    pilot_id: int,
    timer_uid: str,
    updates: Mapping[str, object],
    *,
    timer_uuid: uuid.UUID | None = None,
    node_index: int | None = None,
) -> None:
    """Validate and upsert `PilotTimerOverride` rows in `event.db`."""
    await _ensure_pilot_exists(pilot_id)

    if not updates:
        if node_index is not None and node_index < 0:
            msg = f"node_index must be >= 0 or None, got {node_index}"
            raise ValueError(msg)

        ctx.timer_registry.get(timer_uid)
        return

    encoded = await _validate_and_encode_updates(
        timer_uid,
        updates,
        node_index=node_index,
        is_slot=False,
    )
    target_uuid = normalize_timer_uuid(timer_uuid)
    target_node = ANY_NODE_INDEX if node_index is None else node_index
    await _upsert_override_rows(
        PilotTimerOverride,
        {
            "pilot_id": pilot_id,
            "timer_uid": timer_uid,
            "timer_uuid": target_uuid,
            "node_index": target_node,
        },
        encoded,
    )


async def delete_pilot_overrides(
    pilot_id: int,
    timer_uid: str,
    field_names: Iterable[str] | None = None,
    *,
    timer_uuid: uuid.UUID | None = None,
    node_index: int | None = None,
) -> int:
    """Delete matching `PilotTimerOverride` rows and return deleted count."""
    await _ensure_pilot_exists(pilot_id)

    if node_index is not None and node_index < 0:
        msg = f"node_index must be >= 0 or None, got {node_index}"
        raise ValueError(msg)

    target_uuid = normalize_timer_uuid(timer_uuid)
    target_node = ANY_NODE_INDEX if node_index is None else node_index
    return await _delete_override_rows(
        PilotTimerOverride,
        {
            "pilot_id": pilot_id,
            "timer_uid": timer_uid,
            "timer_uuid": target_uuid,
            "node_index": target_node,
        },
        field_names,
    )


async def get_slot_overrides(
    slot_id: int,
    timer_uid: str,
    *,
    timer_uuid: uuid.UUID | None = None,
) -> dict[str, object]:
    """Return stored `SlotTimerOverride` values for the exact target key."""
    await _ensure_slot_exists(slot_id)
    target_uuid = normalize_timer_uuid(timer_uuid)
    rows = await SlotTimerOverride.filter(
        slot_id=slot_id,
        timer_uid=timer_uid,
        timer_uuid=target_uuid,
    )
    return {row.name: row.get_value() for row in rows}


async def set_slot_overrides(
    slot_id: int,
    timer_uid: str,
    updates: Mapping[str, object],
    *,
    timer_uuid: uuid.UUID | None = None,
) -> None:
    """Validate and upsert `SlotTimerOverride` rows in `event.db`."""
    await _ensure_slot_exists(slot_id)

    if not updates:
        ctx.timer_registry.get(timer_uid)
        return

    encoded = await _validate_and_encode_updates(
        timer_uid,
        updates,
        node_index=None,
        is_slot=True,
    )
    target_uuid = normalize_timer_uuid(timer_uuid)
    await _upsert_override_rows(
        SlotTimerOverride,
        {
            "slot_id": slot_id,
            "timer_uid": timer_uid,
            "timer_uuid": target_uuid,
        },
        encoded,
    )


async def delete_slot_overrides(
    slot_id: int,
    timer_uid: str,
    field_names: Iterable[str] | None = None,
    *,
    timer_uuid: uuid.UUID | None = None,
) -> int:
    """Delete matching `SlotTimerOverride` rows and return deleted count."""
    await _ensure_slot_exists(slot_id)
    target_uuid = normalize_timer_uuid(timer_uuid)
    return await _delete_override_rows(
        SlotTimerOverride,
        {
            "slot_id": slot_id,
            "timer_uid": timer_uid,
            "timer_uuid": target_uuid,
        },
        field_names,
    )
