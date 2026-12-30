"""Tests for plugin-extensible database attributes, registry, and sync/async stores."""

import asyncio
import datetime as dt
from enum import Enum
from typing import Annotated

import pytest
from pulsarity._core import ctx
from pulsarity._core.database import (
    Pilot,
    PilotAttribute,
    RaceEvent,
    SystemAttribute,
    SystemDefaultPerms,
)
from pulsarity._core.fields import (
    FieldChoice,
    bool_field,
    choice_field,
    date_field,
    datetime_field,
    enum_field,
    field_schema,
    float_field,
    int_field,
    str_field,
    time_field,
)
from pulsarity.api.database import (
    AttributeOptions,
    EntityFieldSchema,
    EntityTarget,
    FieldVisibility,
    SystemFieldSchema,
    get_entity_store,
    get_system_store,
    register_entity_fields,
    register_system_fields,
)


class _Tier(Enum):
    PRO = "pro"
    OPEN = "open"


@field_schema
class _PilotPluginFields(EntityFieldSchema):
    mgp_id: Annotated[
        int | None,
        AttributeOptions(
            visibility=FieldVisibility.READ_ONLY,
            indexed=True,
            unique=True,
        ),
    ] = int_field(default=None, display_name="MultiGP ID", min=1, nullable=True)
    nickname: str | None = str_field(
        default=None, display_name="Nickname", max_length=20, nullable=True
    )
    active: bool = bool_field(default=True, display_name="Active")
    rating: float = float_field(default=1.0, display_name="Rating", min=0.0)
    joined: dt.date | None = date_field(
        default=None, display_name="Joined", nullable=True
    )
    checkin: dt.time | None = time_field(
        default=None, display_name="Check-in", nullable=True
    )
    synced_at: dt.datetime | None = datetime_field(
        default=None, display_name="Synced At", nullable=True
    )
    tier: _Tier = enum_field(default=_Tier.OPEN, display_name="Tier")
    region: str = choice_field(
        default="us",
        display_name="Region",
        choices=(FieldChoice("US", "us"), FieldChoice("EU", "eu")),
    )


@field_schema
class _SystemPluginFields(SystemFieldSchema):
    api_key: Annotated[
        str | None,
        AttributeOptions(
            visibility=FieldVisibility.EDITABLE,
            read_permission="custom.read",
            write_permission="custom.write",
        ),
    ] = str_field(default=None, display_name="API Key", nullable=True)
    enabled: bool = bool_field(default=False, display_name="Enabled")


def test_registration_validation_and_metadata() -> None:
    """AttributeRegistry validates namespaces, base classes, defaults, and options."""
    registered_pilot = register_entity_fields(
        EntityTarget.PILOT, namespace="multigp.sync", schema=_PilotPluginFields
    )
    assert registered_pilot is _PilotPluginFields
    store = get_entity_store(
        EntityTarget.PILOT, namespace="multigp.sync", schema=_PilotPluginFields
    )
    assert store.aio is not None

    info = ctx.attribute_registry.get_entity_schema(EntityTarget.PILOT, "multigp.sync")
    assert info.fields["mgp_id"].options.unique is True
    assert info.fields["mgp_id"].options.visibility is FieldVisibility.READ_ONLY
    assert info.fields["mgp_id"].read_permission == SystemDefaultPerms.READ_PILOTS
    assert info.fields["mgp_id"].write_permission == SystemDefaultPerms.WRITE_PILOTS
    assert info.fields["active"].options.visibility is FieldVisibility.EDITABLE

    registered_sys = register_system_fields(
        namespace="multigp.sync", schema=_SystemPluginFields
    )
    assert registered_sys is _SystemPluginFields
    sys_store = get_system_store(namespace="multigp.sync", schema=_SystemPluginFields)
    assert sys_store.aio is not None
    sys_info = ctx.attribute_registry.get_system_schema("multigp.sync")
    assert sys_info.fields["api_key"].read_permission == "custom.read"
    assert sys_info.fields["api_key"].write_permission == "custom.write"
    assert (
        sys_info.fields["enabled"].read_permission == SystemDefaultPerms.SYSTEM_CONTROL
    )

    # Duplicate registrations fail
    with pytest.raises(RuntimeError, match="already registered"):
        register_entity_fields(
            EntityTarget.PILOT, namespace="multigp.sync", schema=_PilotPluginFields
        )

    with pytest.raises(RuntimeError, match="already registered"):
        register_system_fields(namespace="multigp.sync", schema=_SystemPluginFields)

    # Invalid namespaces fail
    for bad_ns in ("", "has space", "has:colon", "x" * 65):
        with pytest.raises(ValueError, match="namespace"):
            register_entity_fields(
                EntityTarget.HEAT, namespace=bad_ns, schema=_PilotPluginFields
            )

    # Wrong base classes fail
    with pytest.raises(TypeError, match="EntityFieldSchema"):
        register_entity_fields(  # ty: ignore[no-matching-overload]
            EntityTarget.PILOT,
            namespace="bad_base",
            schema=_SystemPluginFields,
        )

    with pytest.raises(TypeError, match="SystemFieldSchema"):
        register_system_fields(  # ty: ignore[no-matching-overload]
            namespace="bad_base",
            schema=_PilotPluginFields,
        )

    # Missing default fails
    @field_schema
    class _MissingDefault(EntityFieldSchema):
        req: int = int_field(display_name="Required")

    with pytest.raises(ValueError, match="must define a default"):
        register_entity_fields(
            EntityTarget.PILOT, namespace="no_def", schema=_MissingDefault
        )

    # Unique on non-nullable or non-None default fails
    @field_schema
    class _BadUnique(EntityFieldSchema):
        ext_id: Annotated[int | None, AttributeOptions(unique=True)] = int_field(
            default=1, display_name="Ext ID", nullable=True
        )

    with pytest.raises(ValueError, match="nullable=True and default=None"):
        register_entity_fields(
            EntityTarget.PILOT, namespace="bad_uniq", schema=_BadUnique
        )

    # Unique on system schema fails
    @field_schema
    class _SysUnique(SystemFieldSchema):
        ext_id: Annotated[int | None, AttributeOptions(unique=True)] = int_field(
            default=None, display_name="Ext ID", nullable=True
        )

    with pytest.raises(ValueError, match="System attribute"):
        register_system_fields(namespace="sys_uniq", schema=_SysUnique)

    # Multiple AttributeOptions fail
    @field_schema
    class _DoubleOpts(EntityFieldSchema):
        val: Annotated[
            int, AttributeOptions(indexed=True), AttributeOptions(indexed=False)
        ] = int_field(default=0, display_name="Val")

    with pytest.raises(TypeError, match="at most one AttributeOptions"):
        register_entity_fields(
            EntityTarget.PILOT, namespace="dbl_opts", schema=_DoubleOpts
        )


@pytest.mark.usefixtures("database_init")
async def test_entity_store_crud_uniqueness_and_find_ids() -> None:
    """AsyncEntityAttributeStore supports CRUD, validation, uniqueness, and queries."""
    register_entity_fields(
        EntityTarget.PILOT, namespace="multigp", schema=_PilotPluginFields
    )
    store = get_entity_store(
        EntityTarget.PILOT, namespace="multigp", schema=_PilotPluginFields
    )
    p1 = await Pilot.create(callsign="Alpha")
    p2 = await Pilot.create(callsign="Bravo")
    p3 = await Pilot.create(callsign="Charlie")

    # Pre-existing pilot with no rows resolves to defaults
    assert await store.aio.get(p1.id) == _PilotPluginFields()

    # Missing entity raises LookupError
    with pytest.raises(LookupError, match="does not exist"):
        await store.aio.get(99999)

    with pytest.raises(LookupError, match="does not exist"):
        await store.aio.set(99999, _PilotPluginFields())

    # set() persists explicit rows for every field including defaults and None
    await store.aio.set(
        p1.id,
        _PilotPluginFields(
            mgp_id=101,
            nickname="Ace",
            active=False,
            rating=4.5,
            joined=dt.date(2026, 12, 30),
            checkin=dt.time(8, 30),
            synced_at=dt.datetime(2026, 12, 30, 8, 30, tzinfo=dt.UTC),
            tier=_Tier.PRO,
            region="eu",
        ),
    )
    p1_rows = await PilotAttribute.filter(pilot=p1, namespace="multigp")
    assert len(p1_rows) == 9

    loaded_p1 = await store.aio.get(p1.id)
    assert loaded_p1.mgp_id == 101
    assert loaded_p1.tier is _Tier.PRO

    # Multiple pilots may have mgp_id=None even with unique=True
    await store.aio.set(p2.id, _PilotPluginFields(mgp_id=None, tier=_Tier.PRO))
    assert (await store.aio.get(p2.id)).mgp_id is None

    # Duplicate non-None unique value raises ValueError
    with pytest.raises(ValueError, match="Unique constraint violated"):
        await store.aio.update(p2.id, mgp_id=101)

    # update() validates constraints and persists partial changes
    with pytest.raises(ValueError, match="must be >= 1"):
        await store.aio.update(p2.id, mgp_id=0)

    updated_p2 = await store.aio.update(p2.id, mgp_id=202, nickname="Brav")
    assert updated_p2.mgp_id == 202
    assert updated_p2.nickname == "Brav"
    assert await store.aio.update(p2.id) == updated_p2

    # find_ids() supports exact matches, multi-field intersection, and None
    assert await store.aio.find_ids() == (p1.id, p2.id, p3.id)
    assert await store.aio.find_ids(mgp_id=101) == (p1.id,)
    assert await store.aio.find_ids(tier=_Tier.PRO) == (p1.id, p2.id)
    assert await store.aio.find_ids(tier=_Tier.PRO, active=True) == (p2.id,)
    assert await store.aio.find_ids(mgp_id=None) == (p3.id,)
    assert await store.aio.find_ids(mgp_id=9999) == ()

    # Clear mgp_id back to None and verify find_ids(mgp_id=None) finds both p2 and p3
    await store.aio.update(p2.id, mgp_id=None)
    assert await store.aio.find_ids(mgp_id=None) == (p2.id, p3.id)

    # Rows from another/uninstalled plugin remain untouched
    await PilotAttribute.create(
        pilot=p1,
        namespace="other_plugin",
        name="legacy",
        **PilotAttribute.encode_value_columns("keep-me"),
    )
    await store.aio.set(p1.id, _PilotPluginFields())
    assert (
        await PilotAttribute.get(pilot=p1, namespace="other_plugin", name="legacy")
    ).get_value() == "keep-me"

    # Strict get() raises if a stored row violates updated constraints
    bad_row = await PilotAttribute.get(pilot=p1, namespace="multigp", name="mgp_id")
    bad_row.set_value(-5)
    await bad_row.save()

    with pytest.raises(ValueError, match="must be >= 1"):
        await store.aio.get(p1.id)


@pytest.mark.usefixtures("database_init")
async def test_system_store_and_sync_worker_bridge() -> None:
    """SystemAttributeStore and EntityAttributeStore work via sync threads and .aio."""
    event = await RaceEvent.create(name_="Finals")

    @field_schema
    class _EventFields(EntityFieldSchema):
        external_slug: str | None = str_field(
            default=None, display_name="Slug", nullable=True
        )

    register_entity_fields(
        EntityTarget.RACE_EVENT, namespace="sync_test", schema=_EventFields
    )
    evt_store = get_entity_store(
        EntityTarget.RACE_EVENT, namespace="sync_test", schema=_EventFields
    )
    register_system_fields(namespace="sync_test", schema=_SystemPluginFields)
    sys_store = get_system_store(namespace="sync_test", schema=_SystemPluginFields)

    # Calling sync methods on the event loop thread fails fast with .aio hint
    with pytest.raises(RuntimeError, match=r"store\.aio\.get"):
        evt_store.get(event.id)

    with pytest.raises(RuntimeError, match=r"store\.aio\.get"):
        sys_store.get()

    # Calling sync methods from a worker thread bridges cleanly to ctx.evt_loop
    def _worker() -> tuple[_EventFields, tuple[int, ...], _SystemPluginFields]:
        evt_store.set(event.id, _EventFields(external_slug="finals-2026"))
        updated_evt = evt_store.update(event.id, external_slug="finals-v2")
        found = evt_store.find_ids(external_slug="finals-v2")

        sys_store.set(_SystemPluginFields(api_key="secret", enabled=True))
        updated_sys = sys_store.update(enabled=False)
        return updated_evt, found, updated_sys

    updated_evt, found, updated_sys = await asyncio.to_thread(_worker)
    assert updated_evt.external_slug == "finals-v2"
    assert found == (event.id,)
    assert updated_sys == _SystemPluginFields(api_key="secret", enabled=False)
    assert (
        await SystemAttribute.get(namespace="sync_test", name="api_key")
    ).get_value() == "secret"


@pytest.mark.usefixtures("database_init")
async def test_decorator_registration_and_store_lookup() -> None:
    """register_entity_fields and register_system_fields work as decorators."""

    @register_entity_fields(EntityTarget.PILOT, namespace="decorated")
    @field_schema
    class _DecoratedPilot(EntityFieldSchema):
        ext_id: int | None = int_field(
            default=None, display_name="Ext ID", min=1, nullable=True
        )

    @register_system_fields(namespace="decorated")
    @field_schema
    class _DecoratedSystem(SystemFieldSchema):
        token: str | None = str_field(default=None, display_name="Token", nullable=True)

    pilot = await Pilot.create(callsign="Deco")
    inst = _DecoratedPilot(ext_id=77)
    assert inst.ext_id == 77

    pilot_store = get_entity_store(
        EntityTarget.PILOT, namespace="decorated", schema=_DecoratedPilot
    )
    sys_store = get_system_store(namespace="decorated", schema=_DecoratedSystem)

    await pilot_store.aio.set(pilot.id, inst)
    assert (await pilot_store.aio.get(pilot.id)).ext_id == 77
    assert await pilot_store.aio.find_ids(ext_id=77) == (pilot.id,)

    await sys_store.aio.set(_DecoratedSystem(token="abc"))
    assert (await sys_store.aio.get()).token == "abc"

    with pytest.raises(KeyError):
        get_entity_store(
            EntityTarget.PILOT, namespace="missing", schema=_DecoratedPilot
        )

    with pytest.raises(KeyError):
        get_system_store(namespace="missing", schema=_DecoratedSystem)

    with pytest.raises(TypeError, match="not _PilotPluginFields"):
        get_entity_store(
            EntityTarget.PILOT,
            namespace="decorated",
            schema=_PilotPluginFields,
        )

    with pytest.raises(TypeError, match="not _SystemPluginFields"):
        get_system_store(
            namespace="decorated",
            schema=_SystemPluginFields,
        )
