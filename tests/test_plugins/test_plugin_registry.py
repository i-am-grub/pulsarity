"""Tests for deferred PluginRegistry and @field_schema wrapping."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, override

import pytest
from pulsarity._core import ctx
from pulsarity.api.database import (
    EntityFieldSchema,
    EntityTarget,
    SystemSettingsSchema,
)
from pulsarity.api.events import CallbackPriority, EventID
from pulsarity.api.fields import bool_field, field_schema, str_field
from pulsarity.api.localization import LocalizationPack
from pulsarity.api.plugin import (
    PluginContext,
    PluginMeta,
    PluginRegistry,
    PulsarityPlugin,
)
from pulsarity.api.ruleset import (
    RulesetMeta,
    SoloLapsManager,
    SoloRuleset,
    SoloRulesetFields,
)
from pulsarity.api.testing import plugin_test_context
from pulsarity.api.timing import (
    EmptyConfig,
    EmptyNodeSettings,
    EmptyTimerSettings,
    TimerInterface,
    TimerMeta,
)

if TYPE_CHECKING:
    from pathlib import Path


async def test_plugin_registry_defers_until_apply_and_replays_cleanly(
    tmp_path: Path,
) -> None:
    """PluginRegistry records declarations with zero ctx mutation until apply()."""
    locale_dir = tmp_path / "locales"
    locale_dir.mkdir()
    (locale_dir / "en-us.json").write_text(
        json.dumps(
            {
                "messages": {
                    "dir_msg": "From Dir",
                    "perm_view": "View Demo",
                    "sys_flag": "Sys Flag",
                    "pilot_tag": "Pilot Tag",
                    "ruleset_name": "Demo Ruleset",
                    "timer_name": "Demo Timer",
                },
                "pluralization": {},
            }
        ),
        encoding="utf-8",
    )

    plugin_meta = PluginMeta(namespace="deferred_demo", display_name="Deferred Demo")
    registry = PluginRegistry(plugin_meta)
    assert registry.meta is plugin_meta
    assert registry.namespace == "deferred_demo"
    registry.localization_dir(locale_dir)
    registry.localizations(
        en_us=LocalizationPack(messages={"pack_msg": "From Pack"}),
    )
    view_perm = registry.permission(
        "view",
        label_key=registry.l10n.key("perm_view"),
    )
    assert view_perm == "deferred_demo:view"

    @registry.system_settings
    class DemoSettings(SystemSettingsSchema):
        enabled: bool = bool_field(
            default=True,
            display_name_key=registry.l10n.key("sys_flag"),
        )

    @registry.entity_fields(EntityTarget.PILOT)
    class DemoPilotFields(EntityFieldSchema):
        tag: str = str_field(
            default="alpha",
            display_name_key=registry.l10n.key("pilot_tag"),
        )

    # Also verify explicit @field_schema stacked underneath is accepted
    extra_reg = PluginRegistry(
        PluginMeta(namespace="extra_demo", display_name="Extra Demo")
    )

    @extra_reg.system_settings
    @field_schema
    class ExtraSettings(SystemSettingsSchema):
        extra: bool = bool_field(
            default=False,
            display_name_key=extra_reg.l10n.key("sys_flag"),
        )

    @registry.ruleset
    class DemoRuleset(SoloRuleset[SoloRulesetFields, SoloLapsManager]):
        __meta__ = RulesetMeta(
            uid="deferred_demo_ruleset",
            display_name_key=registry.l10n.key("ruleset_name"),
            fields=SoloRulesetFields,
        )

    @registry.timer
    class DemoTimer(TimerInterface[EmptyConfig, EmptyTimerSettings, EmptyNodeSettings]):
        __meta__ = TimerMeta(
            uid="deferred_demo_timer",
            display_name_key=registry.l10n.key("timer_name"),
        )

        @override
        async def start(self) -> None:
            return None

        @override
        async def shutdown(self) -> None:
            return None

    received: list[str] = []

    @registry.on_event(EventID.EVENT_STARTUP, priority=CallbackPriority.CRITICAL)
    async def _on_startup(data: dict[str, object]) -> None:
        _ = data
        received.append("started")

    # Verify @dataclass_transform works statically & at runtime without @field_schema
    assert DemoSettings(enabled=False).enabled is False
    assert DemoPilotFields(tag="beta").tag == "beta"
    assert ExtraSettings(extra=True).extra is True

    # Nothing mutated ctx before apply()
    assert not ctx.localization_registry.has_default_message(
        registry.l10n.key("dir_msg")
    )
    assert "deferred_demo:view" not in ctx.permission_registry.specs
    assert ctx.field_registry.list_system_schemas() == ()
    assert ctx.ruleset_registry.list_registered() == ()
    assert ctx.timer_registry.list_registered() == ()

    class DemoPlugin(PulsarityPlugin):
        __meta__ = plugin_meta

        @override
        async def setup(self, ctx: PluginContext) -> None:
            _ = ctx
            registry.apply()

        @override
        async def teardown(self, ctx: PluginContext) -> None:
            _ = ctx
            registry.unapply()

    # Apply across two independent isolated contexts to prove reusability
    for _ in range(2):
        received.clear()

        with plugin_test_context() as test_ctx:
            async with test_ctx.load_plugin(DemoPlugin):
                extra_reg.apply()
                assert test_ctx.has_localization_key("deferred_demo:dir_msg")
                assert test_ctx.has_localization_key("deferred_demo:pack_msg")
                assert "deferred_demo:view" in test_ctx.registered_permissions
                assert "deferred_demo_ruleset" in test_ctx.registered_rulesets
                assert "deferred_demo_timer" in test_ctx.registered_timers
                assert len(ctx.field_registry.list_system_schemas()) == 2
                assert (
                    len(ctx.field_registry.list_entity_schemas(EntityTarget.PILOT)) == 1
                )
                await test_ctx.events.dispatch(EventID.EVENT_STARTUP)
                assert received == ["started"]

            # After teardown (unapply), event callback is removed (and idempotent)
            registry.unapply()
            received.clear()
            await test_ctx.events.dispatch(EventID.EVENT_STARTUP)
            assert received == []


def test_plugin_registry_empty_apply_without_auth_cache() -> None:
    """Empty PluginRegistry.apply() and permission apply without auth_cache succeed."""
    empty_reg = PluginRegistry(
        PluginMeta(namespace="empty_demo", display_name="Empty Demo")
    )

    with plugin_test_context():
        empty_reg.apply()
        empty_reg.unapply()

    perm_reg = PluginRegistry(
        PluginMeta(namespace="perm_no_cache", display_name="Perm No Cache")
    )
    perm_reg.permission("read", label_key=perm_reg.l10n.key("read"))

    with plugin_test_context():
        delattr(ctx, "auth_cache")
        perm_reg.apply()
        assert "perm_no_cache:read" in ctx.permission_registry.specs


def test_plugin_registry_validation_errors() -> None:
    """PluginRegistry validates meta, permissions, entity targets, and callbacks."""
    bad_meta: Any = "err_demo"
    with pytest.raises(TypeError, match="PluginRegistry requires a PluginMeta"):
        PluginRegistry(bad_meta)

    registry = PluginRegistry(PluginMeta(namespace="err_demo", display_name="Err Demo"))
    registry.permission("view", label_key=registry.l10n.key("view"))

    with pytest.raises(ValueError, match="already registered in this PluginRegistry"):
        registry.permission("view", label_key=registry.l10n.key("view"))

    bad_target: Any = "pilot"
    with pytest.raises(TypeError, match="EntityTarget member"):
        registry.entity_fields(bad_target)

    bad_priority: Any = "high"
    with pytest.raises(TypeError, match="CallbackPriority member"):
        registry.on_event(EventID.EVENT_STARTUP, priority=bad_priority)

    def _sync_cb(data: dict[str, object]) -> None:
        _ = data

    sync_any: Any = _sync_cb
    with pytest.raises(TypeError, match="async coroutine functions"):
        registry.on_event(EventID.EVENT_STARTUP)(sync_any)
