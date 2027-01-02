"""Integration tests for PluginManager, DB persistence, and server lifecycle."""

from __future__ import annotations

from pathlib import Path
from typing import Any, override

import pytest
from pulsarity._core import ctx, server
from pulsarity._core.database.system.permission import Permission
from pulsarity._core.database.system.plugin import PluginState
from pulsarity._core.plugins import (
    DiscoveredEntryPoint,
    PluginContext,
    PluginManager,
    PluginMeta,
    PluginStatus,
    PulsarityPlugin,
)
from pulsarity._core.utils.config import PulsarityConfig
from pulsarity.api.localization import LocalizationPack, register_localizations
from pulsarity.api.permissions import PermissionNamespace


def _make_ep(
    namespace: str,
    target: object,
    *,
    value: str | None = None,
    dist_name: str = "demo-pkg",
    dist_version: str = "1.0.0",
) -> DiscoveredEntryPoint:
    """Create a test ``DiscoveredEntryPoint`` returning ``target``."""
    return DiscoveredEntryPoint(
        namespace=namespace,
        value=value or f"{namespace}.plugin:Plugin",
        dist_name=dist_name,
        dist_version=dist_version,
        loader=lambda: target,
    )


@pytest.mark.usefixtures("database_init")
async def test_plugin_manager_orders_setup_and_reverses_teardown(
    tmp_path: Path,
) -> None:
    """Plugins initialize in dependency order and tear down in reverse order."""
    events: list[str] = []

    class BasePlugin(PulsarityPlugin):
        __meta__ = PluginMeta(namespace="base_ext", display_name="Base Ext")

        @override
        async def setup(self, ctx: PluginContext) -> None:
            events.append(f"setup:{ctx.namespace}:{ctx.version}")
            (ctx.data_dir / "marker.txt").write_text("ok", encoding="utf-8")

        @override
        async def teardown(self, ctx: PluginContext) -> None:
            events.append(f"teardown:{ctx.namespace}")

    class ChildPlugin(PulsarityPlugin):
        __meta__ = PluginMeta(
            namespace="child_ext",
            display_name="Child Ext",
            requires=("base_ext",),
            pulsarity_version=">=0.1.0,<2.0.0",
        )

        @override
        async def setup(self, ctx: PluginContext) -> None:
            events.append(f"setup:{ctx.namespace}:{ctx.version}")

        @override
        async def teardown(self, ctx: PluginContext) -> None:
            events.append(f"teardown:{ctx.namespace}")

    manager = PluginManager(data_dir=tmp_path)
    await manager.startup(
        entry_points=(
            _make_ep("child_ext", ChildPlugin, dist_version="2.1.0"),
            _make_ep("base_ext", BasePlugin, dist_version="1.0.0"),
        ),
        pulsarity_version="0.5.0",
        gil_enabled=True,
    )

    assert events == ["setup:base_ext:1.0.0", "setup:child_ext:2.1.0"]
    assert (tmp_path / "base_ext" / "marker.txt").read_text(encoding="utf-8") == "ok"
    assert not (tmp_path / "child_ext").exists()

    base_rec = manager.get_plugin("base_ext")
    child_rec = manager.get_plugin("child_ext")
    assert base_rec is not None
    assert base_rec.status is PluginStatus.LOADED
    assert child_rec is not None
    assert child_rec.status is PluginStatus.LOADED
    assert manager.get_plugin("unknown") is None

    db_rows = await PluginState.all().order_by("namespace")
    assert [(row.namespace, row.enabled) for row in db_rows] == [
        ("base_ext", True),
        ("child_ext", True),
    ]

    await manager.shutdown()
    assert events == [
        "setup:base_ext:1.0.0",
        "setup:child_ext:2.1.0",
        "teardown:child_ext",
        "teardown:base_ext",
    ]


@pytest.mark.usefixtures("database_init")
async def test_disabled_plugin_is_never_imported_and_persists(
    tmp_path: Path,
) -> None:
    """Disabled plugins skip import/setup and block dependents."""
    imported = False

    def _fail_if_imported() -> object:
        nonlocal imported
        imported = True
        msg = "Disabled plugin should not be imported"
        raise AssertionError(msg)

    class DependentPlugin(PulsarityPlugin):
        __meta__ = PluginMeta(
            namespace="dependent_ext",
            display_name="Dependent",
            requires=("disabled_ext",),
        )

        @override
        async def setup(self, ctx: PluginContext) -> None:
            _ = ctx

    await PluginState.create(namespace="disabled_ext", enabled=False)
    manager = PluginManager(data_dir=tmp_path)

    await manager.startup(
        entry_points=(
            DiscoveredEntryPoint(
                namespace="disabled_ext",
                value="disabled.mod:Plugin",
                dist_name="disabled-pkg",
                dist_version="1.0.0",
                loader=_fail_if_imported,
            ),
            _make_ep("dependent_ext", DependentPlugin),
        ),
        pulsarity_version="0.5.0",
        gil_enabled=True,
    )

    assert not imported
    disabled_rec = manager.get_plugin("disabled_ext")
    dep_rec = manager.get_plugin("dependent_ext")
    assert disabled_rec is not None
    assert disabled_rec.status is PluginStatus.DISABLED
    assert disabled_rec.enabled is False
    assert dep_rec is not None
    assert dep_rec.status is PluginStatus.FAILED
    assert dep_rec.error is not None
    assert "disabled_ext" in dep_rec.error

    # Re-enable in DB for next restart and verify persistence
    updated = await manager.set_enabled("disabled_ext", True)
    assert updated.enabled is True
    assert disabled_rec.enabled is True

    # Calling set_enabled with the same value is an idempotent no-op
    same = await manager.set_enabled("disabled_ext", True)
    assert same.enabled is True


@pytest.mark.usefixtures("database_init")
async def test_safe_mode_skips_all_plugins(tmp_path: Path) -> None:
    """PluginManager(enabled=False) skips discovery and loading."""
    called = False

    def _loader() -> object:
        nonlocal called
        called = True
        return object()

    manager = PluginManager(data_dir=tmp_path, enabled=False)
    assert manager.enabled is False

    await manager.startup(
        entry_points=(
            DiscoveredEntryPoint(
                namespace="any_ext",
                value="any:Plugin",
                dist_name="any",
                dist_version="1.0.0",
                loader=_loader,
            ),
        ),
        pulsarity_version="0.5.0",
    )

    assert not called
    assert manager.list_plugins() == ()


def _assert_status(
    manager: PluginManager,
    namespace: str,
    expected: PluginStatus,
) -> None:
    """Assert that ``namespace`` is recorded with ``expected`` status."""
    record = manager.get_plugin(namespace)
    assert record is not None
    assert record.status is expected


class _AbstractPlugin(PulsarityPlugin):
    __meta__ = PluginMeta(namespace="abstract_ext", display_name="Abstract")


class _MissingMetaPlugin(PulsarityPlugin):
    @override
    async def setup(self, ctx: PluginContext) -> None:
        _ = ctx


class _MismatchedNamespacePlugin(PulsarityPlugin):
    __meta__ = PluginMeta(namespace="other_ns", display_name="Mismatch")

    @override
    async def setup(self, ctx: PluginContext) -> None:
        _ = ctx


class _IncompatiblePlugin(PulsarityPlugin):
    __meta__ = PluginMeta(
        namespace="incompat_ext",
        display_name="Incompatible",
        pulsarity_version=">=99.0.0",
    )

    @override
    async def setup(self, ctx: PluginContext) -> None:
        _ = ctx


class _BrokenSetupPlugin(PulsarityPlugin):
    __meta__ = PluginMeta(namespace="broken_setup", display_name="Broken Setup")

    @override
    async def setup(self, ctx: PluginContext) -> None:
        _ = ctx
        msg = "boom during setup"
        raise RuntimeError(msg)


class _BlockedBySetupPlugin(PulsarityPlugin):
    __meta__ = PluginMeta(
        namespace="blocked_by_setup",
        display_name="Blocked",
        requires=("broken_setup",),
    )

    @override
    async def setup(self, ctx: PluginContext) -> None:
        _ = ctx


@pytest.mark.usefixtures("database_init")
async def test_plugin_manager_isolates_validation_compat_and_lifecycle_errors(
    tmp_path: Path,
) -> None:
    """Broken, duplicate, incompatible, or crashing plugins isolate cleanly."""
    teardown_calls: list[str] = []

    class BrokenTeardownPlugin(PulsarityPlugin):
        __meta__ = PluginMeta(
            namespace="broken_teardown", display_name="Broken Teardown"
        )

        @override
        async def setup(self, ctx: PluginContext) -> None:
            _ = ctx

        @override
        async def teardown(self, ctx: PluginContext) -> None:
            _ = ctx
            teardown_calls.append("broken_teardown")
            msg = "boom during teardown"
            raise RuntimeError(msg)

    class HealthyPlugin(PulsarityPlugin):
        __meta__ = PluginMeta(namespace="healthy_ext", display_name="Healthy")

        @override
        async def setup(self, ctx: PluginContext) -> None:
            _ = ctx

        @override
        async def teardown(self, ctx: PluginContext) -> None:
            _ = ctx
            teardown_calls.append("healthy_ext")

    def _import_error() -> object:
        msg = "missing optional wheel"
        raise ImportError(msg)

    manager = PluginManager(data_dir=tmp_path)
    await manager.startup(
        entry_points=(
            _make_ep("timers", HealthyPlugin),  # Reserved namespace
            _make_ep("dup_ext", HealthyPlugin, value="a:P1"),
            _make_ep("dup_ext", HealthyPlugin, value="b:P2"),
            DiscoveredEntryPoint(
                namespace="import_err",
                value="bad:Plugin",
                dist_name="bad",
                dist_version="1.0.0",
                loader=_import_error,
            ),
            _make_ep("not_cls", object()),
            _make_ep("abstract_ext", _AbstractPlugin),
            _make_ep("no_meta", _MissingMetaPlugin),
            _make_ep("mismatch_ext", _MismatchedNamespacePlugin),
            _make_ep("incompat_ext", _IncompatiblePlugin),
            _make_ep("broken_setup", _BrokenSetupPlugin),
            _make_ep("blocked_by_setup", _BlockedBySetupPlugin),
            _make_ep("broken_teardown", BrokenTeardownPlugin),
            _make_ep("healthy_ext", HealthyPlugin),
        ),
        pulsarity_version="0.5.0",
        gil_enabled=True,
    )

    expected_statuses = {
        "timers": PluginStatus.FAILED,
        "dup_ext": PluginStatus.FAILED,
        "import_err": PluginStatus.FAILED,
        "not_cls": PluginStatus.FAILED,
        "abstract_ext": PluginStatus.FAILED,
        "no_meta": PluginStatus.FAILED,
        "mismatch_ext": PluginStatus.FAILED,
        "incompat_ext": PluginStatus.INCOMPATIBLE,
        "broken_setup": PluginStatus.FAILED,
        "blocked_by_setup": PluginStatus.FAILED,
        "broken_teardown": PluginStatus.LOADED,
        "healthy_ext": PluginStatus.LOADED,
    }

    for ns, expected in expected_statuses.items():
        _assert_status(manager, ns, expected)

    await manager.shutdown()
    assert teardown_calls == ["healthy_ext", "broken_teardown"]


@pytest.mark.usefixtures("database_init")
async def test_server_startup_syncs_plugin_permissions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """server_startup_workflow runs PluginManager.startup() before sync_permissions."""
    torn_down = False

    class PermPlugin(PulsarityPlugin):
        __meta__ = PluginMeta(namespace="perm_ext", display_name="Perm Ext")

        @override
        async def setup(self, ctx: PluginContext) -> None:
            l10n = register_localizations(
                ctx.namespace,
                en_us=LocalizationPack(messages={"view_label": "View Perm Ext"}),
            )
            perms = PermissionNamespace(ctx.namespace)
            perms.register("view", label_key=l10n.key("view_label"))

        @override
        async def teardown(self, ctx: PluginContext) -> None:
            nonlocal torn_down
            _ = ctx
            torn_down = True

    ctx.plugin_manager = PluginManager(data_dir=tmp_path)
    monkeypatch.setattr(
        "pulsarity._core.plugins.manager.discover_entry_points",
        lambda: (_make_ep("perm_ext", PermPlugin),),
    )
    monkeypatch.setattr("pulsarity._core.plugins.manager.is_gil_enabled", lambda: True)

    await server.server_startup_workflow()

    try:
        perm_row = await Permission.get_or_none(value="perm_ext:view")
        assert perm_row is not None
        assert ctx.localization_registry.has_default_message("perm_ext:view_label")
    finally:
        await server.server_shutdown_workflow()

    assert torn_down is True


def test_plugins_config_validation() -> None:
    """PulsarityConfig.plugins coerces strings and rejects invalid data_dir values."""
    valid_raw: Any = {"data_dir": "custom_plugins"}
    blank_raw: Any = {"data_dir": "   "}
    bad_type_raw: Any = {"data_dir": 123}

    cfg = PulsarityConfig(plugins=valid_raw)
    assert cfg.plugins.data_dir == Path("custom_plugins")

    with pytest.raises(ValueError, match="must not be empty"):
        PulsarityConfig(plugins=blank_raw)

    with pytest.raises(TypeError, match="must be a Path or string"):
        PulsarityConfig(plugins=bad_type_raw)
