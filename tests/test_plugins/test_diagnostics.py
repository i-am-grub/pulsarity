"""Tests for plugin diagnostics (`check` and `inspect`)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pulsarity._core.plugins.diagnostics import (
    build_plugin_inspect_payload,
    check_forbidden_imports,
    run_plugin_check,
)
from pulsarity._core.plugins.scaffold import (
    render_plugin_scaffold,
    write_plugin_scaffold,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_check_forbidden_imports_flags_core_and_native_and_syntax_errors(
    tmp_path: Path,
) -> None:
    """AST scanner flags pulsarity._core, pulsarity._native, and syntax errors."""
    (tmp_path / "good.py").write_text(
        "from pulsarity.api.plugin import PulsarityPlugin\n",
        encoding="utf-8",
    )
    (tmp_path / "bad_core.py").write_text(
        "import pulsarity._core.ctx\nfrom pulsarity._native import rulesets\n",
        encoding="utf-8",
    )
    (tmp_path / "broken.py").write_text("def oops(:\n", encoding="utf-8")

    findings = check_forbidden_imports(tmp_path)

    assert len(findings) == 3
    checks = [f.check for f in findings]
    assert checks == ["forbidden-import", "forbidden-import", "python-syntax"]
    assert all(not f.passed for f in findings)


def test_run_plugin_check_reports_missing_en_us_and_invalid_schema(
    tmp_path: Path,
) -> None:
    """run_plugin_check catches missing en-us keys, invalid schemas, and _core use."""
    project_dir = tmp_path / "bad_plugin"
    write_plugin_scaffold(
        project_dir,
        render_plugin_scaffold(namespace="bad_plugin"),
    )

    # Replace plugin.py with one that registers a system setting missing en-us key
    # and imports pulsarity._core.
    plugin_file = project_dir / "src" / "bad_plugin" / "plugin.py"
    plugin_file.write_text(
        """from typing import override

from pulsarity._core import ctx as _forbidden  # noqa: F401
from pulsarity.api.database import SystemSettingsSchema
from pulsarity.api.fields import int_field
from pulsarity.api.plugin import (
    PluginContext,
    PluginMeta,
    PluginRegistry,
    PulsarityPlugin,
)

PLUGIN_META = PluginMeta(namespace="bad_plugin", display_name="Bad Plugin")
registry = PluginRegistry(PLUGIN_META)


@registry.system_settings
class BadSettings(SystemSettingsSchema):
    count: int = int_field(default=1, display_name_key=registry.l10n.key("missing_key"))


class BadPlugin(PulsarityPlugin):
    __meta__ = PLUGIN_META

    @override
    async def setup(self, ctx: PluginContext) -> None:
        _ = ctx
        registry.apply()
""",
        encoding="utf-8",
    )

    report = run_plugin_check(project_dir)
    assert report.passed is False
    report_dict = report.to_dict()
    assert report_dict["passed"] is False

    failed_checks = {f.check for f in report.findings if not f.passed}
    assert "forbidden-import" in failed_checks
    assert "field-schema" in failed_checks


def test_run_plugin_check_fails_on_import_side_effects(tmp_path: Path) -> None:
    """run_plugin_check fails if importing plugin.py mutates global ctx."""
    project_dir = tmp_path / "leaky_plugin"
    write_plugin_scaffold(
        project_dir,
        render_plugin_scaffold(namespace="leaky_plugin"),
    )

    plugin_file = project_dir / "src" / "leaky_plugin" / "plugin.py"
    plugin_file.write_text(
        """from typing import override

from pulsarity.api.localization import LocalizationPack, register_localizations
from pulsarity.api.plugin import PluginContext, PluginMeta, PulsarityPlugin

register_localizations("leaky_plugin", en_us=LocalizationPack(messages={"a": "A"}))


class LeakyPlugin(PulsarityPlugin):
    __meta__ = PluginMeta(namespace="leaky_plugin", display_name="Leaky Plugin")

    @override
    async def setup(self, ctx: PluginContext) -> None:
        _ = ctx
""",
        encoding="utf-8",
    )

    report = run_plugin_check(project_dir)
    assert report.passed is False
    failed_checks = {f.check for f in report.findings if not f.passed}
    assert failed_checks == {"import-side-effects"}


def test_run_plugin_check_handles_missing_pyproject_and_unknown_namespace(
    tmp_path: Path,
) -> None:
    """run_plugin_check fails cleanly on missing pyproject.toml or unknown target."""
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    missing_toml = run_plugin_check(empty_dir)
    assert missing_toml.passed is False
    assert missing_toml.findings[0].check == "pyproject"

    unknown_ns = run_plugin_check("nonexistent_plugin_ns_xyz")
    assert unknown_ns.passed is False
    assert unknown_ns.findings[0].check == "discovery"


def test_build_plugin_inspect_payload_exposes_runtime_contracts() -> None:
    """build_plugin_inspect_payload reflects live EventIDs, targets, and perms."""
    payload = build_plugin_inspect_payload()

    assert payload["entry_point_group"] == "pulsarity.plugins"
    assert "timers" in payload["reserved_namespaces"]
    assert "EVENT_RACE_START" in payload["event_ids"]
    assert "pilot" in payload["entity_targets"]
    assert "admin" in payload["default_ui_pages"]
    assert "timers" in payload["default_ui_pages"]
    assert "system:control" in payload["system_permissions"]
    assert payload["platforms"] == ["linux", "macos", "windows"]
    assert "cuda" in payload["gpu_types"]
    assert "gil_enabled" in payload["runtime"]


def test_run_plugin_check_validates_tool_pulsarity_flags(tmp_path: Path) -> None:
    """run_plugin_check rejects invalid [tool.pulsarity] platforms and gpus."""
    project_dir = tmp_path / "bad_tool_meta"
    write_plugin_scaffold(
        project_dir,
        render_plugin_scaffold(namespace="bad_tool_meta"),
    )
    toml_path = project_dir / "pyproject.toml"
    toml_path.write_text(
        toml_path.read_text(encoding="utf-8").replace(
            "free-threaded = false\n",
            'free-threaded = false\nplatforms = ["amiga"]\ngpus = ["voodoo"]\n',
        ),
        encoding="utf-8",
    )

    report = run_plugin_check(project_dir)
    assert report.passed is False
    tool_msgs = [
        f.message
        for f in report.findings
        if f.check == "tool-metadata" and not f.passed
    ]
    assert len(tool_msgs) == 2
