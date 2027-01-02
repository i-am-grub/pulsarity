"""Tests for the unified Pulsarity CLI, bundled docs, skill, and _scripts."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

import pulsarity
import pytest
from pulsarity._core import cli, server
from pulsarity._scripts.benchmark_race_start_jitter import summarize_drifts

_REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("", "", id="empty"),
        pytest.param(
            "See {py:mod}`pulsarity.api.fields`.",
            "See `pulsarity.api.fields`.\n",
            id="module-role",
        ),
        pytest.param(
            "Use {py:func}`~pulsarity.api.fields.field_schema`.\n\n\n",
            "Use `pulsarity.api.fields.field_schema`.\n",
            id="tilde-role-trims-trailing-newlines",
        ),
        pytest.param(
            "See {py:class}`Field Schema <~pulsarity.api.fields.FieldSchema>`",
            "See Field Schema (`pulsarity.api.fields.FieldSchema`)\n",
            id="labeled-role",
        ),
    ],
)
def test_normalize_myst_markdown(raw: str, expected: str) -> None:
    """Normalize MyST Python cross-references into plain Markdown."""
    assert cli.normalize_myst_markdown(raw) == expected


@pytest.mark.parametrize(
    ("content", "fallback", "expected"),
    [
        pytest.param(
            "# Typed Field Schemas\n\nBody", "fields", "Typed Field Schemas", id="h1"
        ),
        pytest.param(
            "#   \n# Second Heading",
            "fields",
            "Second Heading",
            id="blank-h1-then-valid",
        ),
        pytest.param(
            "## Subheading only", "fields", "fields", id="no-h1-uses-fallback"
        ),
    ],
)
def test_extract_markdown_title(content: str, fallback: str, expected: str) -> None:
    """Extract the first non-empty H1 heading or fall back to the topic name."""
    assert cli.extract_markdown_title(content, fallback) == expected


def test_format_topic_list() -> None:
    """Format topic list with version, topics, and CLI usage hints."""
    output = cli.format_topic_list(
        [("events", "System Events"), ("fields", "Typed Field Schemas")],
        "1.2.3",
    )

    assert "# Pulsarity Plugin Documentation (v1.2.3)" in output
    assert "- `events`: System Events" in output
    assert "- `fields`: Typed Field Schemas" in output
    assert "`pulsarity docs <topic>`" in output
    assert output.endswith("\n")


def test_format_all_docs() -> None:
    """Concatenate non-empty docs with separators and handle empty input."""
    empty_output = cli.format_all_docs([], "1.2.3")
    assert empty_output == "# Pulsarity Plugin Development Documentation (v1.2.3)\n"

    output = cli.format_all_docs(
        [
            ("empty", ""),
            ("fields", "# Fields\n\nUse {py:mod}`pulsarity.api.fields`."),
            ("utils", "# Utils\n\nHelpers."),
        ],
        "1.2.3",
    )

    assert "# Pulsarity Plugin Development Documentation (v1.2.3)" in output
    assert "`pulsarity.api.fields`" in output
    assert "\n---\n\n# Utils" in output
    assert output.count("---") == 2


@pytest.mark.parametrize(
    ("target", "global_install", "expected"),
    [
        pytest.param(
            None,
            False,
            Path("/work/.agents/skills/pulsarity-plugin-dev"),
            id="default-cwd",
        ),
        pytest.param(
            None,
            True,
            Path("/home/user/.agents/skills/pulsarity-plugin-dev"),
            id="global-home",
        ),
        pytest.param(
            Path("/custom/skills"),
            False,
            Path("/custom/skills/pulsarity-plugin-dev"),
            id="target-parent",
        ),
        pytest.param(
            Path("/custom/skills/pulsarity-plugin-dev"),
            False,
            Path("/custom/skills/pulsarity-plugin-dev"),
            id="target-already-named",
        ),
    ],
)
def test_resolve_skill_install_dir(
    target: Path | None,
    global_install: bool,
    expected: Path,
) -> None:
    """Resolve destination directory for project, global, and explicit targets."""
    resolved = cli.resolve_skill_install_dir(
        target=target,
        global_install=global_install,
        cwd=Path("/work"),
        home=Path("/home/user"),
    )
    assert resolved == expected


def test_stamp_skill_version() -> None:
    """Stamp or update metadata.pulsarity-version in SKILL.md frontmatter."""
    with pytest.raises(ValueError, match="missing YAML frontmatter"):
        cli.stamp_skill_version("# No frontmatter\n", "1.0.0")

    no_meta = "---\nname: pulsarity-plugin-dev\ndescription: Test\n---\n\n# Body\n"
    stamped = cli.stamp_skill_version(no_meta, "1.2.3")
    assert 'metadata:\n  pulsarity-version: "1.2.3"\n---' in stamped
    assert stamped.endswith("\n# Body\n")

    existing_meta_other_key = (
        "---\nname: test\nmetadata:\n  author: team\nother: val\n---\nBody\n"
    )
    stamped_other = cli.stamp_skill_version(existing_meta_other_key, "2.0.0")
    assert 'metadata:\n  author: team\n  pulsarity-version: "2.0.0"\nother: val' in (
        stamped_other
    )

    existing_meta_at_end = "---\nname: test\nmetadata:\n  author: team\n---\n"
    stamped_end = cli.stamp_skill_version(existing_meta_at_end, "3.0.0")
    assert 'metadata:\n  author: team\n  pulsarity-version: "3.0.0"\n---' in (
        stamped_end
    )

    existing_version = "---\nname: test\nmetadata:\n  pulsarity-version: '0.1.0'\n---\n"
    updated = cli.stamp_skill_version(existing_version, "0.2.0")
    assert '  pulsarity-version: "0.2.0"\n---' in updated


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param("# No frontmatter\n", None, id="no-frontmatter"),
        pytest.param("---\nname: test\n---\n", None, id="no-metadata"),
        pytest.param(
            "---\nname: test\npulsarity-version: 1.0.0\n---\n",
            None,
            id="outside-metadata",
        ),
        pytest.param(
            "---\nname: test\nmetadata:\n  author: team\nother: val\n---\n",
            None,
            id="metadata-without-version",
        ),
        pytest.param(
            '---\nname: test\nmetadata:\n  pulsarity-version: ""\n---\n',
            None,
            id="blank-quoted-version",
        ),
        pytest.param(
            '---\nname: test\nmetadata:\n  pulsarity-version: "1.2.3"\n---\n',
            "1.2.3",
            id="double-quoted",
        ),
        pytest.param(
            "---\nname: test\nmetadata:\n  pulsarity-version: '1.2.3'\n---\n",
            "1.2.3",
            id="single-quoted",
        ),
        pytest.param(
            "---\nname: test\nmetadata:\n  pulsarity-version: 1.2.3\n---\n",
            "1.2.3",
            id="unquoted",
        ),
    ],
)
def test_extract_skill_version(content: str, expected: str | None) -> None:
    """Extract metadata.pulsarity-version across YAML quoting and edge cases."""
    assert cli.extract_skill_version(content) == expected


def test_resource_lookup_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Raise clear errors when package paths or bundled assets are missing."""
    monkeypatch.setattr(pulsarity, "__file__", None)

    with pytest.raises(RuntimeError, match="Cannot locate pulsarity package directory"):
        cli.get_skill_dir()

    fake_pkg_init = tmp_path / "site-packages" / "pulsarity" / "__init__.py"
    fake_pkg_init.parent.mkdir(parents=True)
    fake_pkg_init.write_text("", encoding="utf-8")
    monkeypatch.setattr(pulsarity, "__file__", str(fake_pkg_init))

    with pytest.raises(
        FileNotFoundError, match="Bundled plugin documentation directory"
    ):
        cli.get_plugin_docs_dir()

    with pytest.raises(FileNotFoundError, match="Bundled skill pulsarity-plugin-dev"):
        cli.get_skill_dir()

    bundled_docs = fake_pkg_init.parent / "_data" / "docs" / "plugin_dev"
    bundled_docs.mkdir(parents=True)
    assert cli.get_plugin_docs_dir() == bundled_docs


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    """Print installed version on --version and exit cleanly."""
    with pytest.raises(SystemExit) as exc_info:
        cli.run_cli(["--version"])

    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert f"pulsarity {pulsarity.__version__}" in captured.out


def test_cli_docs_commands(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify docs listing, single topic, --all, --path, and error paths."""
    assert cli.run_cli(["docs"]) == 0
    list_out = capsys.readouterr().out
    assert "`fields`" in list_out
    assert "`timing`" in list_out

    assert cli.run_cli(["docs", "fields"]) == 0
    topic_out = capsys.readouterr().out
    assert "# Typed Field Schemas" in topic_out
    assert "{py:" not in topic_out
    assert "`pulsarity.api.fields`" in topic_out

    assert cli.run_cli(["docs", "nonexistent-topic"]) == 2
    err_out = capsys.readouterr().err
    assert "Unknown documentation topic 'nonexistent-topic'" in err_out

    assert cli.run_cli(["docs", "--all"]) == 0
    all_out = capsys.readouterr().out
    assert "# Typed Field Schemas" in all_out
    assert "# Hardware Timing Interfaces" in all_out

    assert cli.run_cli(["docs", "--path"]) == 0
    path_out = capsys.readouterr().out.strip()
    assert Path(path_out).is_dir()

    with pytest.raises(SystemExit) as exc_info:
        cli.run_cli(["docs", "fields", "--all"])

    assert exc_info.value.code == 2

    with pytest.raises(SystemExit) as exc_info:
        cli.run_cli(["docs", "--unknown-flag"])

    assert exc_info.value.code == 2


def test_cli_skill_commands(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify skill path, show, and install behaviors including --force."""
    assert cli.run_cli(["skill", "path"]) == 0
    skill_path = Path(capsys.readouterr().out.strip())
    assert skill_path.name == "SKILL.md"
    assert skill_path.is_file()

    assert cli.run_cli(["skill", "show"]) == 0
    skill_text = capsys.readouterr().out
    assert "name: pulsarity-plugin-dev" in skill_text
    assert cli.extract_skill_version(skill_text) == pulsarity.__version__

    project_dir = tmp_path / "project"
    project_dir.mkdir()
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.chdir(project_dir)
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: home_dir))

    assert cli.run_cli(["skill", "check"]) == 1
    assert "not installed" in capsys.readouterr().err

    assert cli.run_cli(["skill", "install"]) == 0
    default_installed = (
        project_dir / ".agents" / "skills" / "pulsarity-plugin-dev" / "SKILL.md"
    )
    assert default_installed.is_file()
    assert str(default_installed) in capsys.readouterr().out
    assert (
        cli.extract_skill_version(default_installed.read_text(encoding="utf-8"))
        == pulsarity.__version__
    )

    assert cli.run_cli(["skill", "check"]) == 0
    assert "up to date" in capsys.readouterr().out

    default_installed.write_text(
        cli.stamp_skill_version(
            default_installed.read_text(encoding="utf-8"),
            "0.0.1-old",
        ),
        encoding="utf-8",
    )
    assert cli.run_cli(["skill", "check"]) == 1
    check_err = capsys.readouterr().err
    assert "out of date" in check_err
    assert "0.0.1-old" in check_err

    assert cli.run_cli(["skill", "install"]) == 1
    assert "--force" in capsys.readouterr().err

    assert cli.run_cli(["skill", "install", "--force"]) == 0
    _ = capsys.readouterr()
    assert cli.run_cli(["skill", "check"]) == 0
    _ = capsys.readouterr()

    assert cli.run_cli(["skill", "install", "--global"]) == 0
    assert (
        home_dir / ".agents" / "skills" / "pulsarity-plugin-dev" / "SKILL.md"
    ).is_file()
    _ = capsys.readouterr()
    assert cli.run_cli(["skill", "check", "--global"]) == 0
    _ = capsys.readouterr()

    custom_parent = tmp_path / "custom"
    assert cli.run_cli(["skill", "install", "--target", str(custom_parent)]) == 0
    assert (custom_parent / "pulsarity-plugin-dev" / "SKILL.md").is_file()
    _ = capsys.readouterr()
    assert cli.run_cli(["skill", "check", "--target", str(custom_parent)]) == 0
    _ = capsys.readouterr()


def test_cli_server_dispatch_and_unknown_subcommand(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dispatch bare pulsarity and serve to run_server, but reject typos."""
    calls = 0

    def _fake_run_server() -> int:
        nonlocal calls
        calls += 1
        return 0

    monkeypatch.setattr(server, "run_server", _fake_run_server)

    assert cli.run_cli([]) == 0
    assert cli.run_cli(["serve"]) == 0
    assert calls == 2

    with pytest.raises(SystemExit) as exc_info:
        cli.run_cli(["unknown-subcommand"])

    assert exc_info.value.code == 2
    assert calls == 2


def test_cli_benchmark_dispatch(capsys: pytest.CaptureFixture[str]) -> None:
    """Forward benchmark help and flags to _scripts.benchmark_race_start_jitter."""
    with pytest.raises(SystemExit) as exc_info:
        cli.run_cli(["benchmark", "race-start-jitter", "--help"])

    assert exc_info.value.code == 0
    help_out = capsys.readouterr().out
    assert "pulsarity benchmark race-start-jitter" in help_out

    rc = cli.run_cli(
        [
            "benchmark",
            "race-start-jitter",
            "--iterations",
            "1",
            "--random-stage-delay-ms",
            "0",
            "--ws-subscribers",
            "0",
            "--signal-nodes",
            "0",
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 1
    assert payload["min_ms"] == payload["max_ms"]


def test_scripts_renamed_summarize_drifts() -> None:
    """Verify benchmark helper remains importable under pulsarity._scripts."""
    summary = summarize_drifts([1.0, 2.0, 12.0], warn_threshold_ms=10.0)
    assert summary.count == 3
    assert summary.p50_ms == 2.0
    assert summary.over_threshold_count == 1


def test_api_docs_and_wheel_force_include_parity() -> None:
    """Ensure every pulsarity.api submodule has a guide bundled in pyproject.toml."""
    api_modules = sorted(
        path.stem
        for path in (_REPO_ROOT / "backend" / "pulsarity" / "api").glob("*.py")
        if path.name != "__init__.py"
    )
    docs_dir = _REPO_ROOT / "docs" / "plugin_dev"
    doc_topics = sorted(
        path.stem for path in docs_dir.glob("*.md") if path.name != "index.md"
    )

    assert api_modules == doc_topics

    pyproject_data = tomllib.loads(
        (_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    force_include = pyproject_data["tool"]["hatch"]["build"]["targets"]["wheel"][
        "force-include"
    ]
    assert isinstance(force_include, dict)

    expected_mapping = {
        f"docs/plugin_dev/{topic}.md": f"pulsarity/_data/docs/plugin_dev/{topic}.md"
        for topic in doc_topics
    }
    for src, dst in expected_mapping.items():
        assert force_include.get(src) == dst


def test_bundled_skill_frontmatter_and_topic_references() -> None:
    """Ensure bundled SKILL.md has valid frontmatter and valid doc topic refs."""
    skill_text = (cli.get_skill_dir() / "SKILL.md").read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n", skill_text, flags=re.DOTALL)
    assert match is not None

    frontmatter = match.group(1)
    assert "name: pulsarity-plugin-dev" in frontmatter
    assert "description:" in frontmatter

    topics = {name for name, _ in cli.list_doc_topics(cli.get_plugin_docs_dir())}
    referenced_topics = re.findall(r"pulsarity docs ([a-z][a-z0-9_-]*)", skill_text)
    assert referenced_topics
    for topic in referenced_topics:
        assert topic in topics
