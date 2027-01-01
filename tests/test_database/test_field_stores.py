"""Tests for plugin-extensible database fields, settings, registry, and stores."""

import datetime as dt
import inspect
from enum import Enum
from typing import Annotated

import pytest
from pulsarity._core import ctx
from pulsarity._core.database import (
    Pilot,
    PilotAttribute,
    RaceEvent,
    SystemSetting,
)
from pulsarity._core.permission import SystemPerms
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
from pulsarity._core.localization import LocalizationKey
from pulsarity._core.permission import SystemPerms
from pulsarity.api import database as api_database
from pulsarity.api.database import (
    EntityFieldSchema,
    EntityTarget,
    FieldOptions,
    FieldVisibility,
    SystemSettingsSchema,
    get_entity_field_store,
    get_system_settings_store,
    register_entity_fields,
    register_system_settings,
)


def _k(name: str) -> LocalizationKey:
    """Create a valid `LocalizationKey` for field store tests."""
    return LocalizationKey(name, "test_field_stores")


class _Tier(Enum):
    PRO = "pro"
    OPEN = "open"


@field_schema
class _PilotPluginFields(EntityFieldSchema):
    mgp_id: Annotated[
        int | None,
        FieldOptions(
            visibility=FieldVisibility.READ_ONLY,
            indexed=True,
            unique=True,
        ),
    ] = int_field(default=None, display_name_key=_k("mgp_id"), min=1, nullable=True)
    nickname: str | None = str_field(
        default=None, display_name_key=_k("nickname"), max_length=20, nullable=True
    )
    active: bool = bool_field(default=True, display_name_key=_k("active"))
    rating: float = float_field(default=1.0, display_name_key=_k("rating"), min=0.0)
    joined: dt.date | None = date_field(
        default=None, display_name_key=_k("joined"), nullable=True
    )
    checkin: dt.time | None = time_field(
        default=None, display_name_key=_k("checkin"), nullable=True
    )
    synced_at: dt.datetime | None = datetime_field(
        default=None, display_name_key=_k("synced_at"), nullable=True
    )
    tier: _Tier = enum_field(default=_Tier.OPEN, display_name_key=_k("tier"))
    region: str = choice_field(
        default="us",
        display_name_key=_k("region"),
        choices=(FieldChoice("US", "us"), FieldChoice("EU", "eu")),
    )


@field_schema
class _SystemPluginSettings(SystemSettingsSchema):
    api_key: Annotated[
        str | None,
        FieldOptions(
            visibility=FieldVisibility.EDITABLE,
            read_permission="custom:read",
            write_permission="custom:write",
        ),
    ] = str_field(default=None, display_name_key=_k("api_key"), nullable=True)
    enabled: bool = bool_field(default=False, display_name_key=_k("enabled"))
    interval: int = int_field(
        default=30, display_name_key=_k("interval"), min=5, max=300
    )


def test_registration_validation_and_metadata() -> None:
    """FieldStoreRegistry validates namespaces, base classes, defaults, and options."""
    registered_pilot = register_entity_fields(
        EntityTarget.PILOT, namespace="multigp.sync", schema=_PilotPluginFields
    )
    assert registered_pilot is _PilotPluginFields
    store = get_entity_field_store(
        EntityTarget.PILOT, namespace="multigp.sync", schema=_PilotPluginFields
    )
    assert inspect.iscoroutinefunction(store.get)

    info = ctx.field_registry.get_entity_schema(EntityTarget.PILOT, "multigp.sync")
    assert info.fields["mgp_id"].options.unique is True
    assert info.fields["mgp_id"].options.visibility is FieldVisibility.READ_ONLY
    assert info.fields["mgp_id"].read_permission == SystemPerms.PILOTS_READ
    assert info.fields["mgp_id"].write_permission == SystemPerms.PILOTS_WRITE
    assert info.fields["active"].options.visibility is FieldVisibility.EDITABLE

    registered_sys = register_system_settings(
        namespace="multigp.sync", schema=_SystemPluginSettings
    )
    assert registered_sys is _SystemPluginSettings
    sys_store = get_system_settings_store(
        namespace="multigp.sync", schema=_SystemPluginSettings
    )
    assert inspect.iscoroutinefunction(sys_store.get)
    sys_info = ctx.field_registry.get_system_schema("multigp.sync")
    assert sys_info.fields["api_key"].read_permission == "custom:read"
    assert sys_info.fields["api_key"].write_permission == "custom:write"
    assert sys_info.fields["enabled"].read_permission == SystemPerms.SYSTEM_CONTROL

    # Duplicate registrations fail
    with pytest.raises(RuntimeError, match="already registered"):
        register_entity_fields(
            EntityTarget.PILOT, namespace="multigp.sync", schema=_PilotPluginFields
        )

    with pytest.raises(RuntimeError, match="already registered"):
        register_system_settings(namespace="multigp.sync", schema=_SystemPluginSettings)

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
            schema=_SystemPluginSettings,
        )

    with pytest.raises(TypeError, match="SystemSettingsSchema"):
        register_system_settings(  # ty: ignore[no-matching-overload]
            namespace="bad_base",
            schema=_PilotPluginFields,
        )

    # Missing default fails
    @field_schema
    class _MissingDefault(EntityFieldSchema):
        req: int = int_field(display_name_key=_k("required"))

    with pytest.raises(ValueError, match="must define a default"):
        register_entity_fields(
            EntityTarget.PILOT, namespace="no_def", schema=_MissingDefault
        )

    # Unique on non-nullable or non-None default fails
    @field_schema
    class _BadUnique(EntityFieldSchema):
        ext_id: Annotated[int | None, FieldOptions(unique=True)] = int_field(
            default=1, display_name_key=_k("ext_id"), nullable=True
        )

    with pytest.raises(ValueError, match="nullable=True and default=None"):
        register_entity_fields(
            EntityTarget.PILOT, namespace="bad_uniq", schema=_BadUnique
        )

    # Unique on system schema fails
    @field_schema
    class _SysUnique(SystemSettingsSchema):
        ext_id: Annotated[int | None, FieldOptions(unique=True)] = int_field(
            default=None, display_name_key=_k("ext_id"), nullable=True
        )

    with pytest.raises(ValueError, match="System setting"):
        register_system_settings(namespace="sys_uniq", schema=_SysUnique)

    # Multiple FieldOptions fail
    @field_schema
    class _DoubleOpts(EntityFieldSchema):
        val: Annotated[int, FieldOptions(indexed=True), FieldOptions(indexed=False)] = (
            int_field(default=0, display_name_key=_k("val"))
        )

    with pytest.raises(TypeError, match="at most one FieldOptions"):
        register_entity_fields(
            EntityTarget.PILOT, namespace="dbl_opts", schema=_DoubleOpts
        )


@pytest.mark.usefixtures("database_init")
async def test_entity_store_crud_uniqueness_and_find_ids() -> None:
    """EntityFieldStore supports CRUD, validation, uniqueness, and queries."""
    register_entity_fields(
        EntityTarget.PILOT, namespace="multigp", schema=_PilotPluginFields
    )
    store = get_entity_field_store(
        EntityTarget.PILOT, namespace="multigp", schema=_PilotPluginFields
    )
    p1 = await Pilot.create(callsign="Alpha")
    p2 = await Pilot.create(callsign="Bravo")
    p3 = await Pilot.create(callsign="Charlie")

    # Pre-existing pilot with no rows resolves to defaults
    assert await store.get(p1.id) == _PilotPluginFields()

    # Missing entity raises LookupError
    with pytest.raises(LookupError, match="does not exist"):
        await store.get(99999)

    with pytest.raises(LookupError, match="does not exist"):
        await store.set(99999, _PilotPluginFields())

    # set() persists explicit rows for every field including defaults and None
    await store.set(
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

    loaded_p1 = await store.get(p1.id)
    assert loaded_p1.mgp_id == 101
    assert loaded_p1.tier is _Tier.PRO

    # Multiple pilots may have mgp_id=None even with unique=True
    await store.set(p2.id, _PilotPluginFields(mgp_id=None, tier=_Tier.PRO))
    assert (await store.get(p2.id)).mgp_id is None

    # Duplicate non-None unique value raises ValueError
    with pytest.raises(ValueError, match="Unique constraint violated"):
        await store.update(p2.id, mgp_id=101)

    # update() validates constraints and persists partial changes
    with pytest.raises(ValueError, match="must be >= 1"):
        await store.update(p2.id, mgp_id=0)

    updated_p2 = await store.update(p2.id, mgp_id=202, nickname="Brav")
    assert updated_p2.mgp_id == 202
    assert updated_p2.nickname == "Brav"
    assert await store.update(p2.id) == updated_p2

    # find_ids() supports exact matches, multi-field intersection, and None
    assert await store.find_ids() == (p1.id, p2.id, p3.id)
    assert await store.find_ids(mgp_id=101) == (p1.id,)
    assert await store.find_ids(tier=_Tier.PRO) == (p1.id, p2.id)
    assert await store.find_ids(tier=_Tier.PRO, active=True) == (p2.id,)
    assert await store.find_ids(mgp_id=None) == (p3.id,)
    assert await store.find_ids(mgp_id=9999) == ()

    # Clear mgp_id back to None and verify find_ids(mgp_id=None) finds both p2 and p3
    await store.update(p2.id, mgp_id=None)
    assert await store.find_ids(mgp_id=None) == (p2.id, p3.id)

    # Rows from another/uninstalled plugin remain untouched
    await PilotAttribute.create(
        pilot=p1,
        namespace="other_plugin",
        name="legacy",
        **PilotAttribute.encode_value_columns("keep-me"),
    )
    await store.set(p1.id, _PilotPluginFields())
    assert (
        await PilotAttribute.get(pilot=p1, namespace="other_plugin", name="legacy")
    ).get_value() == "keep-me"

    # Strict get() raises if a stored row violates updated constraints
    bad_row = await PilotAttribute.get(pilot=p1, namespace="multigp", name="mgp_id")
    bad_row.set_value(-5)
    await bad_row.save()

    with pytest.raises(ValueError, match="must be >= 1"):
        await store.get(p1.id)


@pytest.mark.usefixtures("database_init")
async def test_system_store_async_crud() -> None:
    """SystemSettingsStore and EntityFieldStore operate asynchronously."""
    event = await RaceEvent.create(name_="Finals")

    @field_schema
    class _EventFields(EntityFieldSchema):
        external_slug: str | None = str_field(
            default=None, display_name_key=_k("slug"), nullable=True
        )

    register_entity_fields(
        EntityTarget.RACE_EVENT, namespace="async_test", schema=_EventFields
    )
    evt_store = get_entity_field_store(
        EntityTarget.RACE_EVENT, namespace="async_test", schema=_EventFields
    )
    register_system_settings(namespace="async_test", schema=_SystemPluginSettings)
    sys_store = get_system_settings_store(
        namespace="async_test", schema=_SystemPluginSettings
    )

    await evt_store.set(event.id, _EventFields(external_slug="finals-2026"))
    updated_evt = await evt_store.update(event.id, external_slug="finals-v2")
    found = await evt_store.find_ids(external_slug="finals-v2")

    await sys_store.set(_SystemPluginSettings(api_key="secret", enabled=True))
    updated_sys = await sys_store.update(enabled=False)

    assert updated_evt.external_slug == "finals-v2"
    assert found == (event.id,)
    assert updated_sys == _SystemPluginSettings(api_key="secret", enabled=False)
    assert (
        await SystemSetting.get(namespace="async_test", name="api_key")
    ).get_value() == "secret"


@pytest.mark.usefixtures("database_init")
async def test_system_settings_store_pub_sub() -> None:
    """SystemSettingsStore notifies subscribers across handles and isolates errors."""
    register_system_settings(namespace="pubsub_test", schema=_SystemPluginSettings)
    store_a = get_system_settings_store(
        namespace="pubsub_test", schema=_SystemPluginSettings
    )
    store_b = get_system_settings_store(
        namespace="pubsub_test", schema=_SystemPluginSettings
    )

    sync_events: list[tuple[_SystemPluginSettings, frozenset[str]]] = []
    async_events: list[tuple[_SystemPluginSettings, frozenset[str]]] = []

    def _bad_subscriber(_s: _SystemPluginSettings, _c: frozenset[str]) -> None:
        msg = "boom"
        raise RuntimeError(msg)

    def _sync_sub(settings: _SystemPluginSettings, changed: frozenset[str]) -> None:
        sync_events.append((settings, changed))

    async def _async_sub(
        settings: _SystemPluginSettings, changed: frozenset[str]
    ) -> None:
        async_events.append((settings, changed))

    unsub_bad = store_a.subscribe(_bad_subscriber)
    unsub_sync = store_a.subscribe(_sync_sub)
    unsub_async = store_b.subscribe(_async_sub)

    with pytest.raises(TypeError, match="callable"):
        store_a.subscribe("not-callable")  # ty: ignore[invalid-argument-type]

    await store_a.update(enabled=True, interval=45)
    assert len(sync_events) == 1
    assert sync_events[0][0].enabled is True
    assert sync_events[0][0].interval == 45
    assert sync_events[0][1] == frozenset({"enabled", "interval"})
    assert async_events == sync_events

    await store_b.update(enabled=True)
    assert len(sync_events) == 1

    await store_b.set(_SystemPluginSettings(api_key="tok", enabled=True, interval=45))
    assert len(sync_events) == 2
    assert sync_events[1][1] == frozenset({"api_key"})

    unsub_bad()
    unsub_bad()
    unsub_sync()
    unsub_async()

    await store_a.update(enabled=False)
    assert len(sync_events) == 2
    assert len(async_events) == 2


@pytest.mark.usefixtures("database_init")
async def test_system_settings_store_apply_with_hook() -> None:
    """_apply_with_hook supports pre-commit rejection and clamping."""
    register_system_settings(namespace="hook_test", schema=_SystemPluginSettings)
    store = get_system_settings_store(
        namespace="hook_test", schema=_SystemPluginSettings
    )
    events: list[tuple[_SystemPluginSettings, frozenset[str]]] = []
    store.subscribe(lambda s, c: events.append((s, c)))
    await store.update(interval=45)

    def _reject_fast_poll(
        _cur: _SystemPluginSettings, upd: _SystemPluginSettings
    ) -> _SystemPluginSettings | None:
        if upd.interval < 15:
            msg = "Interval too fast"
            raise ValueError(msg)
        return None

    with pytest.raises(ValueError, match="Interval too fast"):
        await store._apply_with_hook({"interval": 10}, pre_commit=_reject_fast_poll)

    assert (await store.get()).interval == 45
    assert len(events) == 1

    async def _clamp_interval(
        _cur: _SystemPluginSettings, upd: _SystemPluginSettings
    ) -> _SystemPluginSettings | None:
        if upd.interval > 100:
            return _SystemPluginSettings(
                api_key=upd.api_key, enabled=upd.enabled, interval=100
            )
        return None

    clamped, changed = await store._apply_with_hook(
        {"interval": 250}, pre_commit=_clamp_interval
    )
    assert clamped.interval == 100
    assert changed == frozenset({"interval"})
    assert (await store.get()).interval == 100
    assert len(events) == 2


@pytest.mark.usefixtures("database_init")
async def test_decorator_registration_and_store_lookup() -> None:
    """register_entity_fields and register_system_settings work as decorators."""

    @register_entity_fields(EntityTarget.PILOT, namespace="decorated")
    @field_schema
    class _DecoratedPilot(EntityFieldSchema):
        ext_id: int | None = int_field(
            default=None, display_name_key=_k("ext_id"), min=1, nullable=True
        )

    @register_system_settings(namespace="decorated")
    @field_schema
    class _DecoratedSystem(SystemSettingsSchema):
        token: str | None = str_field(
            default=None, display_name_key=_k("token"), nullable=True
        )

    pilot = await Pilot.create(callsign="Deco")
    inst = _DecoratedPilot(ext_id=77)
    assert inst.ext_id == 77

    pilot_store = get_entity_field_store(
        EntityTarget.PILOT, namespace="decorated", schema=_DecoratedPilot
    )
    sys_store = get_system_settings_store(
        namespace="decorated", schema=_DecoratedSystem
    )

    await pilot_store.set(pilot.id, inst)
    assert (await pilot_store.get(pilot.id)).ext_id == 77
    assert await pilot_store.find_ids(ext_id=77) == (pilot.id,)

    await sys_store.set(_DecoratedSystem(token="abc"))
    assert (await sys_store.get()).token == "abc"

    with pytest.raises(KeyError):
        get_entity_field_store(
            EntityTarget.PILOT, namespace="missing", schema=_DecoratedPilot
        )

    with pytest.raises(KeyError):
        get_system_settings_store(namespace="missing", schema=_DecoratedSystem)

    with pytest.raises(TypeError, match="not _PilotPluginFields"):
        get_entity_field_store(
            EntityTarget.PILOT,
            namespace="decorated",
            schema=_PilotPluginFields,
        )

    with pytest.raises(TypeError, match="not _SystemPluginSettings"):
        get_system_settings_store(
            namespace="decorated",
            schema=_SystemPluginSettings,
        )

    assert "SystemAttribute" not in api_database.__all__
    assert "AttributeOptions" not in api_database.__all__
    assert not hasattr(api_database, "SystemAttribute")
