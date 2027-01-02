"""Project scaffolder for external Pulsarity plugins."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

from pulsarity._core.plugins.contract import (
    PLUGIN_ENTRY_POINT_GROUP,
    validate_plugin_namespace,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


def _to_package_name(namespace: str) -> str:
    """Convert a validated plugin namespace into a Python package identifier."""
    return namespace.replace("-", "_")


def _to_class_name(namespace: str) -> str:
    """Convert a validated plugin namespace into a PascalCase class name."""
    parts = [part for part in re.split(r"[-_]+", namespace) if part]
    stem = "".join(part.capitalize() for part in parts) or "Custom"
    return stem if stem.endswith("Plugin") else f"{stem}Plugin"


def _default_display_name(namespace: str) -> str:
    """Generate a human-readable display name from a plugin namespace."""
    parts = [part for part in re.split(r"[-_]+", namespace) if part]
    return " ".join(part.capitalize() for part in parts) or namespace


def render_plugin_scaffold(
    *,
    namespace: str,
    display_name: str | None = None,
    author: str = "",
    description: str = "",
) -> dict[Path, str]:
    """Render relative file paths and contents for a new external plugin project.

    Args:
        namespace: Validated plugin namespace (1-64 chars ``[a-z0-9_-]``).
        display_name: Optional human-readable plugin name.
        author: Optional author name for ``pyproject.toml`` and ``PluginMeta``.
        description: Optional short plugin description.

    Returns:
        Mapping of relative ``Path`` to UTF-8 file content.
    """
    validate_plugin_namespace(namespace)
    pkg_name = _to_package_name(namespace)
    class_name = _to_class_name(namespace)
    resolved_display_name = (
        display_name.strip()
        if display_name is not None and display_name.strip()
        else None
    ) or _default_display_name(namespace)
    resolved_description = (
        description.strip() or f"{resolved_display_name} plugin for Pulsarity."
    )
    resolved_author = author.strip()
    dist_name = f"pulsarity-{namespace.replace('_', '-')}"
    authors_toml = (
        f"authors = [{{ name = {json.dumps(resolved_author)} }}]\n"
        if resolved_author
        else ""
    )

    pyproject_toml = (
        "[build-system]\n"
        'requires = ["hatchling"]\n'
        'build-backend = "hatchling.build"\n'
        "\n"
        "[project]\n"
        f"name = {json.dumps(dist_name)}\n"
        'version = "0.1.0"\n'
        f"description = {json.dumps(resolved_description)}\n"
        'readme = "README.md"\n'
        'requires-python = ">=3.14,<3.16"\n'
        f"{authors_toml}"
        'dependencies = ["pulsarity"]\n'
        "\n"
        "[project.optional-dependencies]\n"
        'dev = ["pytest", "pytest-asyncio"]\n'
        "\n"
        f'[project.entry-points."{PLUGIN_ENTRY_POINT_GROUP}"]\n'
        f'{namespace} = "{pkg_name}.plugin:{class_name}"\n'
        "\n"
        "[tool.hatch.build.targets.wheel]\n"
        f'packages = ["src/{pkg_name}"]\n'
        "\n"
        "[tool.pulsarity]\n"
        f"namespace = {json.dumps(namespace)}\n"
        f"display_name = {json.dumps(resolved_display_name)}\n"
        "free-threaded = false\n"
        "\n"
        "[tool.pytest.ini_options]\n"
        'asyncio_mode = "auto"\n'
    )

    init_py = (
        f'"""{resolved_display_name} plugin for Pulsarity."""\n\n'
        f"from {pkg_name}.plugin import {class_name}\n\n"
        f'__all__ = ("{class_name}",)\n'
    )

    plugin_py = (
        f'"""Entry-point plugin implementation for {resolved_display_name}."""\n\n'
        "from pathlib import Path\n"
        "from typing import override\n\n"
        "from pulsarity.api.plugin import (\n"
        "    PluginContext,\n"
        "    PluginMeta,\n"
        "    PluginRegistry,\n"
        "    PulsarityPlugin,\n"
        ")\n\n"
        "PLUGIN_META = PluginMeta(\n"
        f"    namespace={json.dumps(namespace)},\n"
        f"    display_name={json.dumps(resolved_display_name)},\n"
        f"    description={json.dumps(resolved_description)},\n"
        f"    author={json.dumps(resolved_author)},\n"
        "    free_threaded=False,\n"
        ")\n\n"
        "registry = PluginRegistry(PLUGIN_META)\n"
        'registry.localization_dir(Path(__file__).parent / "locales")\n'
        "\n\n"
        f"class {class_name}(PulsarityPlugin):\n"
        f'    """{resolved_display_name} external plugin."""\n\n'
        "    __meta__ = PLUGIN_META\n\n"
        "    @override\n"
        "    async def setup(self, ctx: PluginContext) -> None:\n"
        '        """Register plugin localizations and components on startup."""\n'
        "        registry.apply()\n"
        '        ctx.logger.info("Initialized %s v%s", ctx.namespace, ctx.version)\n\n'
        "    @override\n"
        "    async def teardown(self, ctx: PluginContext) -> None:\n"
        '        """Clean up plugin resources on shutdown."""\n'
        "        registry.unapply()\n"
        '        ctx.logger.info("Shutting down %s", ctx.namespace)\n'
    )

    en_us_json = (
        json.dumps(
            {
                "messages": {
                    "plugin_title": resolved_display_name,
                    "plugin_description": resolved_description,
                },
                "pluralization": {},
            },
            indent=2,
        )
        + "\n"
    )

    test_plugin_py = (
        f'"""Contract and lifecycle tests for {resolved_display_name}."""\n\n'
        "from pulsarity.api.testing import PluginTestContext, assert_valid_plugin\n\n"
        f"from {pkg_name}.plugin import {class_name}\n\n\n"
        "def test_plugin_contract() -> None:\n"
        '    """Verify plugin metadata and lifecycle signatures."""\n'
        f"    assert_valid_plugin({class_name})\n\n\n"
        "async def test_plugin_lifecycle(\n"
        "    pulsarity_context: PluginTestContext,\n"
        ") -> None:\n"
        '    """Verify setup registers en-us translations and teardown runs."""\n'
        f"    async with pulsarity_context.load_plugin({class_name}) as (\n"
        "        _plugin,\n"
        "        plugin_ctx,\n"
        "    ):\n"
        "        assert pulsarity_context.has_localization_key(\n"
        '            f"{plugin_ctx.namespace}:plugin_title"\n'
        "        )\n"
    )

    readme_md = (
        f"# {resolved_display_name}\n\n"
        f"{resolved_description}\n\n"
        "## Local Development (pip)\n\n"
        "```bash\n"
        "python -m venv .venv\n"
        "source .venv/bin/activate  # On Windows: .venv\\Scripts\\activate\n"
        'pip install -e ".[dev]"\n'
        "pytest\n"
        "pulsarity plugin check .\n"
        "```\n\n"
        "If you use `uv`, `uv pip install -e '.[dev]'` works identically.\n\n"
        "## Installing from GitHub\n\n"
        "```bash\n"
        "pip install git+https://github.com/<your-org>/<your-repo>.git\n"
        "```\n"
    )

    gitignore = (
        "__pycache__/\n*.py[cod]\n.venv/\ndist/\nbuild/\n*.egg-info/\n.pytest_cache/\n"
    )

    pkg_root = Path("src") / pkg_name
    return {
        Path("pyproject.toml"): pyproject_toml,
        pkg_root / "__init__.py": init_py,
        pkg_root / "py.typed": "",
        pkg_root / "plugin.py": plugin_py,
        pkg_root / "locales" / "en-us.json": en_us_json,
        Path("tests") / "test_plugin.py": test_plugin_py,
        Path("README.md"): readme_md,
        Path(".gitignore"): gitignore,
    }


def write_plugin_scaffold(
    output_dir: Path,
    files: Mapping[Path, str],
    *,
    force: bool = False,
) -> tuple[Path, ...]:
    """Write rendered scaffold files to ``output_dir``.

    Args:
        output_dir: Destination project directory.
        files: Mapping of relative file paths to UTF-8 contents.
        force: Overwrite files when ``output_dir`` already contains files.

    Returns:
        Tuple of created file paths.

    Raises:
        FileExistsError: If ``output_dir`` is non-empty and ``force`` is ``False``.
    """
    if output_dir.exists() and any(output_dir.iterdir()) and not force:
        msg = (
            f"Target directory {output_dir} is not empty; "
            "pass --force to overwrite existing files"
        )
        raise FileExistsError(msg)

    created: list[Path] = []

    for rel_path, content in files.items():
        dest = output_dir / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        created.append(dest)

    return tuple(created)
