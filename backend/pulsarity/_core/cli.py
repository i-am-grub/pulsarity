"""Command-line interface and bundled documentation/skill helpers."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pulsarity
from pulsarity._core.plugins import (
    PluginMeta,
    check_runtime_compatibility,
    discover_entry_points,
    is_gil_enabled,
    normalize_platform,
)
from pulsarity._core.plugins.diagnostics import (
    build_plugin_inspect_payload,
    run_plugin_check,
)
from pulsarity._core.plugins.scaffold import (
    render_plugin_scaffold,
    write_plugin_scaffold,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

SKILL_NAME = "pulsarity-plugin-dev"
"""Directory name of the bundled plugin-development Agent Skill."""

_MYST_LABELED_PY_ROLE_RE = re.compile(r"\{py:\w+\}`([^`<]+?)\s*<~?([^`>]+)>`")
_MYST_PY_ROLE_RE = re.compile(r"\{py:\w+\}`~?([^`]+)`")
_FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)


def normalize_myst_markdown(content: str) -> str:
    """Convert Sphinx/MyST Python cross-reference roles into plain Markdown.

    Args:
        content: Raw Markdown source text, possibly containing ``{py:...}``
            MyST roles.

    Returns:
        Normalized Markdown with full dotted symbol paths preserved and a
        single trailing newline when non-empty.
    """
    if not content:
        return ""

    normalized = _MYST_LABELED_PY_ROLE_RE.sub(r"\1 (`\2`)", content)
    normalized = _MYST_PY_ROLE_RE.sub(r"`\1`", normalized)
    return normalized.rstrip("\n") + "\n"


def extract_markdown_title(content: str, fallback: str) -> str:
    """Extract the first ATX level-1 heading from Markdown text.

    Args:
        content: Markdown document text.
        fallback: Value returned when no ``# `` heading is present.

    Returns:
        The heading text without leading ``# `` or trailing whitespace, or
        ``fallback`` if no level-1 heading exists.
    """
    for line in content.splitlines():
        stripped = line.strip()

        if stripped.startswith("# "):
            return stripped[2:].strip()

    return fallback


def format_topic_list(topics: Sequence[tuple[str, str]], version: str) -> str:
    """Format available plugin documentation topics as Markdown.

    Args:
        topics: Sequence of ``(topic_name, title)`` pairs.
        version: Installed ``pulsarity`` version string.

    Returns:
        Markdown-formatted topic index and CLI usage summary.
    """
    lines = [
        f"# Pulsarity Plugin Documentation (v{version})",
        "",
        "Available topics:",
        "",
    ]

    for topic, title in topics:
        lines.append(f"- `{topic}`: {title}")

    lines.extend(
        [
            "",
            "Usage:",
            "- `pulsarity docs <topic>` to read a single guide.",
            "- `pulsarity docs --all` to print all guides together.",
            "- `pulsarity docs --path` to print the bundled docs directory.",
        ]
    )
    return "\n".join(lines) + "\n"


def format_all_docs(docs: Sequence[tuple[str, str]], version: str) -> str:
    """Concatenate normalized plugin guides into a single Markdown stream.

    Args:
        docs: Sequence of ``(topic_name, markdown_content)`` pairs.
        version: Installed ``pulsarity`` version string.

    Returns:
        Consolidated Markdown output ending with a trailing newline.
    """
    header = f"# Pulsarity Plugin Development Documentation (v{version})\n"

    if not docs:
        return header

    sections = [header]

    for _topic, content in docs:
        normalized = normalize_myst_markdown(content).rstrip("\n")

        if normalized:
            sections.append(normalized)

    return "\n---\n\n".join(sections) + "\n"


def resolve_skill_install_dir(
    *,
    target: Path | None,
    global_install: bool,
    cwd: Path,
    home: Path,
) -> Path:
    """Resolve the destination directory for installing the plugin-dev skill.

    Args:
        target: Explicit destination directory or parent directory.
        global_install: Whether to install into the user's global
            ``~/.agents/skills`` directory.
        cwd: Current working directory.
        home: User home directory.

    Returns:
        Target directory path ending with ``pulsarity-plugin-dev``.
    """
    if target is not None:
        if target.name == SKILL_NAME:
            return target

        return target / SKILL_NAME

    if global_install:
        return home / ".agents" / "skills" / SKILL_NAME

    return cwd / ".agents" / "skills" / SKILL_NAME


def stamp_skill_version(content: str, version: str) -> str:
    """Inject or update ``metadata.pulsarity-version`` in skill frontmatter.

    Args:
        content: Raw ``SKILL.md`` markdown content with YAML frontmatter.
        version: Installed ``pulsarity`` version string to stamp.

    Returns:
        Updated ``SKILL.md`` text with ``metadata.pulsarity-version`` set.

    Raises:
        ValueError: If ``content`` does not start with valid YAML frontmatter.
    """
    match = _FRONTMATTER_RE.match(content)

    if match is None:
        msg = "SKILL.md is missing YAML frontmatter"
        raise ValueError(msg)

    frontmatter_lines = match.group(1).splitlines()
    body = content[match.end() :]
    stamped_line = f'  pulsarity-version: "{version}"'
    updated_lines: list[str] = []
    in_metadata = False
    has_metadata = False
    replaced = False

    for line in frontmatter_lines:
        if line == "metadata:":
            has_metadata = True
            in_metadata = True
            updated_lines.append(line)
            continue

        if in_metadata and line.startswith((" ", "\t")):
            if line.lstrip().startswith("pulsarity-version:"):
                indent = line[: len(line) - len(line.lstrip())]
                updated_lines.append(f'{indent}pulsarity-version: "{version}"')
                replaced = True
                continue

            updated_lines.append(line)
            continue

        if in_metadata and not replaced:
            updated_lines.append(stamped_line)
            replaced = True

        in_metadata = False
        updated_lines.append(line)

    if in_metadata and not replaced:
        updated_lines.append(stamped_line)
    elif not has_metadata:
        updated_lines.extend(["metadata:", stamped_line])

    frontmatter = "\n".join(updated_lines)
    return f"---\n{frontmatter}\n---\n{body}"


def extract_skill_version(content: str) -> str | None:
    """Extract ``metadata.pulsarity-version`` from skill YAML frontmatter.

    Args:
        content: ``SKILL.md`` text to inspect.

    Returns:
        The extracted version string, or ``None`` if absent or blank.
    """
    match = _FRONTMATTER_RE.match(content)

    if match is None:
        return None

    in_metadata = False

    for line in str(match.group(1)).splitlines():
        if line == "metadata:":
            in_metadata = True
            continue

        if not in_metadata:
            continue

        if not line.startswith((" ", "\t")):
            in_metadata = False
            continue

        stripped = line.strip()

        if stripped.startswith("pulsarity-version:"):
            raw_value = stripped.partition(":")[2].strip()
            unquoted = raw_value.strip("\"'").strip()

            if not unquoted:
                return None

            return unquoted

    return None


def _get_package_dir() -> Path:
    """Return the installed ``pulsarity`` package directory."""
    pkg_file = pulsarity.__file__

    if pkg_file is None:
        msg = "Cannot locate pulsarity package directory"
        raise RuntimeError(msg)

    return Path(pkg_file).resolve().parent


def get_plugin_docs_dir() -> Path:
    """Locate the bundled or editable-checkout plugin documentation directory.

    Returns:
        Path to the directory containing plugin development Markdown guides.

    Raises:
        FileNotFoundError: If neither bundled nor repository docs are present.
    """
    package_dir = _get_package_dir()
    bundled_dir = package_dir / "_data" / "docs" / "plugin_dev"

    if bundled_dir.is_dir():
        return bundled_dir

    repo_docs_dir = package_dir.parent.parent / "docs" / "plugin_dev"

    if repo_docs_dir.is_dir():
        return repo_docs_dir

    msg = "Bundled plugin documentation directory was not found"
    raise FileNotFoundError(msg)


def get_skill_dir() -> Path:
    """Locate the bundled ``pulsarity-plugin-dev`` skill directory.

    Returns:
        Path to the skill directory containing ``SKILL.md``.

    Raises:
        FileNotFoundError: If the bundled ``SKILL.md`` does not exist.
    """
    skill_dir = _get_package_dir() / "_data" / "skills" / SKILL_NAME

    if not (skill_dir / "SKILL.md").is_file():
        msg = f"Bundled skill {SKILL_NAME} was not found at {skill_dir}"
        raise FileNotFoundError(msg)

    return skill_dir


def list_doc_topics(docs_dir: Path) -> tuple[tuple[str, Path], ...]:
    """Return sorted ``(topic_name, path)`` pairs for Markdown guides.

    Args:
        docs_dir: Directory containing plugin development Markdown files.

    Returns:
        Sorted tuple of ``(topic_stem, file_path)`` pairs excluding
        ``index.md``.
    """
    topics = [
        (path.stem, path)
        for path in sorted(docs_dir.glob("*.md"))
        if path.name != "index.md"
    ]
    return tuple(topics)


def install_skill(
    source_dir: Path,
    dest_dir: Path,
    *,
    version: str,
    force: bool,
) -> Path:
    """Copy the bundled Agent Skill into ``dest_dir`` and stamp its version.

    Args:
        source_dir: Directory containing the bundled ``SKILL.md``.
        dest_dir: Destination skill directory.
        version: Installed ``pulsarity`` version string to stamp.
        force: Whether to overwrite an existing ``SKILL.md`` in ``dest_dir``.

    Returns:
        Path to the installed ``SKILL.md`` file.

    Raises:
        FileExistsError: If ``dest_dir / "SKILL.md"`` already exists and
            ``force`` is ``False``.
    """
    installed_skill = dest_dir / "SKILL.md"

    if installed_skill.exists() and not force:
        msg = f"Skill already exists at {installed_skill}; pass --force to overwrite"
        raise FileExistsError(msg)

    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source_dir, dest_dir, dirs_exist_ok=True)
    stamped = stamp_skill_version(
        installed_skill.read_text(encoding="utf-8"),
        version,
    )
    installed_skill.write_text(stamped, encoding="utf-8")
    return installed_skill


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level ``pulsarity`` CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="pulsarity",
        description="Pulsarity race timing server, plugin docs, and utilities.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"pulsarity {pulsarity.__version__}",
    )
    parser.add_argument(
        "--no-plugins",
        action="store_true",
        help="Start the server in safe mode without loading external plugins.",
    )

    subparsers = parser.add_subparsers(dest="command")
    serve_parser = subparsers.add_parser(
        "serve",
        help="Start the Pulsarity web server (default when no command is given).",
    )
    serve_parser.add_argument(
        "--no-plugins",
        action="store_true",
        help="Start the server in safe mode without loading external plugins.",
    )

    docs_parser = subparsers.add_parser(
        "docs",
        help="Inspect bundled Markdown plugin development documentation.",
    )
    docs_parser.add_argument(
        "topic",
        nargs="?",
        help="Optional topic name (e.g. fields, timing, ruleset).",
    )
    docs_mode = docs_parser.add_mutually_exclusive_group()
    docs_mode.add_argument(
        "--all",
        action="store_true",
        help="Print all plugin development guides concatenated.",
    )
    docs_mode.add_argument(
        "--path",
        action="store_true",
        help="Print the directory path to the bundled Markdown docs.",
    )

    skill_parser = subparsers.add_parser(
        "skill",
        help="Inspect or install the bundled pulsarity-plugin-dev Agent Skill.",
    )
    skill_subparsers = skill_parser.add_subparsers(dest="skill_command", required=True)
    skill_subparsers.add_parser(
        "path",
        help="Print the path to the bundled SKILL.md.",
    )
    skill_subparsers.add_parser(
        "show",
        help="Print the bundled SKILL.md to stdout.",
    )

    install_parser = skill_subparsers.add_parser(
        "install",
        help="Copy the bundled pulsarity-plugin-dev skill into a skills directory.",
    )
    install_target = install_parser.add_mutually_exclusive_group()
    install_target.add_argument(
        "--target",
        type=Path,
        default=None,
        help="Target skills directory (defaults to ./.agents/skills).",
    )
    install_target.add_argument(
        "--global",
        dest="global_install",
        action="store_true",
        help="Install into ~/.agents/skills/pulsarity-plugin-dev.",
    )
    install_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing installed SKILL.md.",
    )

    check_parser = skill_subparsers.add_parser(
        "check",
        help="Check whether an installed SKILL.md matches this pulsarity version.",
    )
    check_target = check_parser.add_mutually_exclusive_group()
    check_target.add_argument(
        "--target",
        type=Path,
        default=None,
        help="Target skills directory (defaults to ./.agents/skills).",
    )
    check_target.add_argument(
        "--global",
        dest="global_install",
        action="store_true",
        help="Check ~/.agents/skills/pulsarity-plugin-dev.",
    )

    bench_parser = subparsers.add_parser(
        "benchmark",
        help="Run built-in performance benchmarks.",
    )
    bench_subparsers = bench_parser.add_subparsers(
        dest="benchmark_command",
        required=True,
    )
    bench_subparsers.add_parser(
        "race-start-jitter",
        add_help=False,
        help="Measure race-start asyncio wakeup jitter under simulated load.",
    )

    plugin_parser = subparsers.add_parser(
        "plugin",
        help="Inspect, scaffold, and validate external Pulsarity plugins.",
    )
    plugin_subparsers = plugin_parser.add_subparsers(
        dest="plugin_command",
        required=True,
    )
    plugin_subparsers.add_parser(
        "list",
        help="List installed external plugins discovered via entry points.",
    )

    plugin_new = plugin_subparsers.add_parser(
        "new",
        help="Scaffold a new external Pulsarity plugin package.",
    )
    plugin_new.add_argument(
        "namespace",
        help="Unique plugin namespace (1-64 chars matching [a-z0-9_-]).",
    )
    plugin_new.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Destination directory (defaults to ./<namespace>).",
    )
    plugin_new.add_argument(
        "--display-name",
        default=None,
        help="Human-readable plugin display name.",
    )
    plugin_new.add_argument(
        "--author",
        default="",
        help="Plugin author name.",
    )
    plugin_new.add_argument(
        "--description",
        default="",
        help="Short plugin description.",
    )
    plugin_new.add_argument(
        "--force",
        action="store_true",
        help="Overwrite files if the target directory is not empty.",
    )

    plugin_check = plugin_subparsers.add_parser(
        "check",
        help="Validate a local plugin directory or installed plugin namespace.",
    )
    plugin_check.add_argument(
        "target",
        nargs="?",
        default=None,
        help="Plugin directory, pyproject.toml, or installed namespace (default: .).",
    )
    plugin_check.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )

    plugin_inspect = plugin_subparsers.add_parser(
        "inspect",
        help="Print Pulsarity runtime metadata for plugin development.",
    )
    plugin_inspect.add_argument(
        "--format",
        choices=("json", "text"),
        default="json",
        help="Output format (default: json).",
    )

    return parser


def _handle_docs(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """Execute the ``pulsarity docs`` subcommand."""
    if args.topic is not None and (args.all or args.path):
        parser.error("Cannot combine a topic name with --all or --path")

    docs_dir = get_plugin_docs_dir()

    if args.path:
        sys.stdout.write(f"{docs_dir}\n")
        return 0

    topics = list_doc_topics(docs_dir)

    if args.all:
        loaded = [(name, path.read_text(encoding="utf-8")) for name, path in topics]
        sys.stdout.write(format_all_docs(loaded, pulsarity.__version__))
        return 0

    if args.topic is not None:
        topic_map = dict(topics)
        selected = topic_map.get(args.topic)

        if selected is None:
            available = ", ".join(name for name, _ in topics)
            sys.stderr.write(
                f"Unknown documentation topic {args.topic!r}. "
                f"Available topics: {available}\n"
            )
            return 2

        content = selected.read_text(encoding="utf-8")
        sys.stdout.write(normalize_myst_markdown(content))
        return 0

    topic_titles = [
        (name, extract_markdown_title(path.read_text(encoding="utf-8"), name))
        for name, path in topics
    ]
    sys.stdout.write(format_topic_list(topic_titles, pulsarity.__version__))
    return 0


def _check_installed_skill(dest_dir: Path) -> int:
    """Check whether an installed ``SKILL.md`` matches this ``pulsarity`` version."""
    installed_skill = dest_dir / "SKILL.md"

    if not installed_skill.is_file():
        sys.stderr.write(
            f"{SKILL_NAME} is not installed at {installed_skill}. "
            "Run 'pulsarity skill install' to install it.\n"
        )
        return 1

    installed_version = extract_skill_version(
        installed_skill.read_text(encoding="utf-8")
    )

    if installed_version != pulsarity.__version__:
        found = installed_version or "unknown"
        sys.stderr.write(
            f"{SKILL_NAME} at {installed_skill} is out of date "
            f"(skill: {found}, installed pulsarity: {pulsarity.__version__}). "
            "Run 'pulsarity skill install --force' to update.\n"
        )
        return 1

    sys.stdout.write(
        f"{SKILL_NAME} at {installed_skill} is up to date (v{pulsarity.__version__}).\n"
    )
    return 0


def _handle_skill(args: argparse.Namespace) -> int:
    """Execute the ``pulsarity skill`` subcommand."""
    skill_dir = get_skill_dir()
    skill_file = skill_dir / "SKILL.md"

    if args.skill_command == "path":
        sys.stdout.write(f"{skill_file}\n")
        return 0

    if args.skill_command == "show":
        stamped = stamp_skill_version(
            skill_file.read_text(encoding="utf-8"),
            pulsarity.__version__,
        )
        sys.stdout.write(stamped)
        return 0

    dest_dir = resolve_skill_install_dir(
        target=args.target,
        global_install=args.global_install,
        cwd=Path.cwd(),
        home=Path.home(),
    )

    if args.skill_command == "check":
        return _check_installed_skill(dest_dir)

    try:
        installed = install_skill(
            skill_dir,
            dest_dir,
            version=pulsarity.__version__,
            force=args.force,
        )
    except FileExistsError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1

    sys.stdout.write(f"Installed {SKILL_NAME} to {installed}\n")
    return 0


def _handle_plugin_list() -> int:
    """Print discovered external plugins and compatibility status."""
    discovered = discover_entry_points()

    if not discovered:
        sys.stdout.write("No external plugins discovered.\n")
        return 0

    for ep in discovered:
        status = "ready"
        detail = ep.value

        try:
            target = ep.loader()
            meta = getattr(target, "__meta__", None)

            if isinstance(meta, PluginMeta):
                ok, reason = check_runtime_compatibility(
                    meta,
                    pulsarity_version=pulsarity.__version__,
                    gil_enabled=is_gil_enabled(),
                    current_platform=normalize_platform(sys.platform),
                )

                if not ok:
                    status = "incompatible"
                    detail = reason or detail
            else:
                status = "invalid"
        except Exception as exc:  # noqa: BLE001
            status = "error"
            detail = str(exc)

        sys.stdout.write(
            f"{ep.namespace}\t{ep.dist_name} {ep.dist_version}\t{status}\t{detail}\n"
        )

    return 0


def _handle_plugin_new(args: argparse.Namespace) -> int:
    """Scaffold a new external plugin project."""
    output_dir = args.output or Path(args.namespace)

    try:
        files = render_plugin_scaffold(
            namespace=args.namespace,
            display_name=args.display_name,
            author=args.author,
            description=args.description,
        )
        created = write_plugin_scaffold(output_dir, files, force=args.force)
    except (FileExistsError, TypeError, ValueError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1

    sys.stdout.write(
        f"Scaffolded plugin '{args.namespace}' ({len(created)} files) in {output_dir}\n"
    )
    return 0


def _handle_plugin_check(args: argparse.Namespace) -> int:
    """Run static and runtime contract checks on a plugin."""
    report = run_plugin_check(args.target)

    if args.json:
        sys.stdout.write(json.dumps(report.to_dict(), indent=2) + "\n")
    else:
        header = "PASS" if report.passed else "FAIL"
        ns_label = f" ({report.namespace})" if report.namespace else ""
        sys.stdout.write(f"[{header}] {report.target}{ns_label}\n")

        for finding in report.findings:
            mark = "PASS" if finding.passed else "FAIL"
            loc = f" [{finding.location}]" if finding.location else ""
            sys.stdout.write(f"  - {mark} {finding.check}{loc}: {finding.message}\n")

    return 0 if report.passed else 1


def _handle_plugin_inspect(args: argparse.Namespace) -> int:
    """Print Pulsarity runtime metadata for plugin development."""
    payload = build_plugin_inspect_payload()

    if args.format == "json":
        sys.stdout.write(json.dumps(payload, indent=2) + "\n")
        return 0

    sys.stdout.write(f"Pulsarity: {payload['pulsarity_version']}\n")
    sys.stdout.write(f"Entry point group: {payload['entry_point_group']}\n")
    sys.stdout.write(f"Entity targets: {', '.join(payload['entity_targets'])}\n")
    sys.stdout.write(f"Default UI pages: {', '.join(payload['default_ui_pages'])}\n")
    sys.stdout.write(f"Event IDs ({len(payload['event_ids'])}):\n")

    for event_id in payload["event_ids"]:
        sys.stdout.write(f"  - {event_id}\n")

    sys.stdout.write(f"System permissions ({len(payload['system_permissions'])}):\n")

    for perm in payload["system_permissions"]:
        sys.stdout.write(f"  - {perm}\n")

    return 0


def _handle_plugin(args: argparse.Namespace) -> int:
    """Execute the ``pulsarity plugin`` subcommands."""
    if args.plugin_command == "list":
        return _handle_plugin_list()

    if args.plugin_command == "new":
        return _handle_plugin_new(args)

    if args.plugin_command == "check":
        return _handle_plugin_check(args)

    return _handle_plugin_inspect(args)


def run_cli(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments and dispatch to the selected command.

    Args:
        argv: Optional argument sequence; defaults to ``sys.argv[1:]``.

    Returns:
        Process exit status code.
    """
    parser = build_parser()
    args, remaining = parser.parse_known_args(argv)

    if args.command == "benchmark":
        from pulsarity._scripts.benchmark_race_start_jitter import (  # noqa: PLC0415
            main as run_jitter,
        )

        return run_jitter(remaining, prog="pulsarity benchmark race-start-jitter")

    if remaining:
        parser.error(f"unrecognized arguments: {' '.join(remaining)}")

    if args.command in (None, "serve"):
        from pulsarity._core.server import run_server  # noqa: PLC0415

        return run_server(no_plugins=True) if args.no_plugins else run_server()

    if args.command == "docs":
        return _handle_docs(parser, args)

    if args.command == "plugin":
        return _handle_plugin(args)

    return _handle_skill(args)
