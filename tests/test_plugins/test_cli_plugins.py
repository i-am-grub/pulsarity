"""Tests for plugin CLI commands and --no-plugins flag."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from pulsarity._core import cli
from pulsarity._core.plugins.discovery import DiscoveredEntryPoint

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_cli_no_plugins_flag_forwarded_to_run_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """pulsarity --no-plugins and pulsarity serve --no-plugins pass no_plugins=True."""
    calls: list[bool] = []

    def _fake_run_server(*, no_plugins: bool = False) -> int:
        calls.append(no_plugins)
        return 0

    monkeypatch.setattr("pulsarity._core.server.run_server", _fake_run_server)

    assert cli.run_cli(["--no-plugins"]) == 0
    assert cli.run_cli(["serve", "--no-plugins"]) == 0
    assert cli.run_cli(["serve"]) == 0
    assert calls == [True, True, False]


def test_cli_plugin_new_check_inspect_and_list(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """pulsarity plugin new/check/inspect/list emit expected output and exit codes."""
    dest = tmp_path / "cli_demo"
    assert cli.run_cli(["plugin", "new", "cli_demo", "--output", str(dest)]) == 0
    out = capsys.readouterr().out
    assert "Scaffolded plugin 'cli_demo'" in out

    # Duplicate without --force fails
    assert cli.run_cli(["plugin", "new", "cli_demo", "--output", str(dest)]) == 1
    err = capsys.readouterr().err
    assert "not empty" in err

    # Check JSON output (simulate GIL-enabled runtime for default free_threaded=False)
    monkeypatch.setattr(
        "pulsarity._core.plugins.diagnostics.is_gil_enabled",
        lambda: True,
    )
    assert cli.run_cli(["plugin", "check", str(dest), "--json"]) == 0
    check_payload = json.loads(capsys.readouterr().out)
    assert check_payload["passed"] is True
    assert check_payload["namespace"] == "cli_demo"

    # Inspect JSON output
    assert cli.run_cli(["plugin", "inspect"]) == 0
    inspect_payload = json.loads(capsys.readouterr().out)
    assert inspect_payload["entry_point_group"] == "pulsarity.plugins"

    # Inspect text output
    assert cli.run_cli(["plugin", "inspect", "--format", "text"]) == 0
    inspect_text = capsys.readouterr().out
    assert "Entry point group: pulsarity.plugins" in inspect_text

    # List when no plugins discovered
    monkeypatch.setattr(cli, "discover_entry_points", lambda: ())
    assert cli.run_cli(["plugin", "list"]) == 0
    assert "No external plugins discovered." in capsys.readouterr().out

    # List with discovered plugin
    monkeypatch.setattr(
        cli,
        "discover_entry_points",
        lambda: (
            DiscoveredEntryPoint(
                namespace="broken_ep",
                value="broken:Plugin",
                dist_name="broken-pkg",
                dist_version="0.1.0",
                loader=object,
            ),
        ),
    )
    assert cli.run_cli(["plugin", "list"]) == 0
    list_out = capsys.readouterr().out
    assert "broken_ep\tbroken-pkg 0.1.0\tinvalid" in list_out
