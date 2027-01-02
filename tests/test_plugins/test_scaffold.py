"""Tests for external plugin project scaffolding."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest
from pulsarity._core.plugins.diagnostics import run_plugin_check
from pulsarity._core.plugins.scaffold import (
    render_plugin_scaffold,
    write_plugin_scaffold,
)


def test_render_plugin_scaffold_normalizes_names_and_pip_defaults() -> None:
    """render_plugin_scaffold generates valid pyproject.toml, py.typed, and locales."""
    files = render_plugin_scaffold(
        namespace="lap-counter",
        display_name="  ",
        author="Pilot One",
        description="Counts laps.",
    )

    pyproject_raw = files[Path("pyproject.toml")]
    parsed = tomllib.loads(pyproject_raw)

    assert parsed["project"]["name"] == "pulsarity-lap-counter"
    assert parsed["project"]["optional-dependencies"]["dev"] == [
        "pytest",
        "pytest-asyncio",
    ]
    assert (
        parsed["project"]["entry-points"]["pulsarity.plugins"]["lap-counter"]
        == "lap_counter.plugin:LapCounterPlugin"
    )
    assert parsed["tool"]["pulsarity"] == {
        "namespace": "lap-counter",
        "display_name": "Lap Counter",
        "free-threaded": False,
    }
    assert Path("src/lap_counter/py.typed") in files
    assert files[Path("src/lap_counter/py.typed")] == ""

    l10n_data = json.loads(files[Path("src/lap_counter/locales/en-us.json")])
    assert l10n_data["messages"]["plugin_title"] == "Lap Counter"
    assert l10n_data["pluralization"] == {}
    assert 'pip install -e ".[dev]"' in files[Path("README.md")]


def test_create_plugin_scaffold_respects_force_and_passes_check(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Scaffolded project refuses overwrite without --force and passes plugin check."""
    target = tmp_path / "my_ext"
    files = render_plugin_scaffold(namespace="my_ext", display_name="My Ext")
    created = write_plugin_scaffold(target, files)

    assert len(created) == 8
    assert (target / "src" / "my_ext" / "py.typed").is_file()

    with pytest.raises(FileExistsError, match="not empty"):
        write_plugin_scaffold(target, files)

    overwritten = write_plugin_scaffold(target, files, force=True)
    assert len(overwritten) == 8

    monkeypatch.setattr(
        "pulsarity._core.plugins.diagnostics.is_gil_enabled",
        lambda: True,
    )
    report = run_plugin_check(target)
    assert report.passed is True, report.findings
    assert report.namespace == "my_ext"
    plugin_text = (target / "src" / "my_ext" / "plugin.py").read_text(encoding="utf-8")
    assert "PLUGIN_META = PluginMeta(" in plugin_text
    assert "registry = PluginRegistry(PLUGIN_META)" in plugin_text
    assert "__meta__ = PLUGIN_META" in plugin_text
    assert any(f.check == "import-side-effects" and f.passed for f in report.findings)
