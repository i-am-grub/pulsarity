"""Static and runtime diagnostics for Pulsarity plugin projects."""

from __future__ import annotations

import ast
import asyncio
import contextlib
import importlib
import platform
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pulsarity
from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.database.field_stores import EntityTarget
from pulsarity._core.permission import SystemPerms
from pulsarity._core.plugins.contract import (
    PLUGIN_ENTRY_POINT_GROUP,
    RESERVED_PLUGIN_NAMESPACES,
    GpuType,
    PluginMeta,
    PluginPlatform,
    PulsarityPlugin,
    validate_plugin_namespace,
)
from pulsarity._core.plugins.discovery import (
    check_runtime_compatibility,
    discover_entry_points,
    is_gil_enabled,
    normalize_platform,
)
from pulsarity._core.testing import (
    assert_valid_field_schema,
    assert_valid_plugin,
    assert_valid_ruleset,
    assert_valid_timer_interface,
    plugin_test_context,
)
from pulsarity._core.user_interface.registry import _DEFAULT_PAGE_NAMES

if TYPE_CHECKING:
    from collections.abc import Generator

_FORBIDDEN_PREFIXES = ("pulsarity._core", "pulsarity._native")


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckFinding:
    """Single diagnostic finding emitted by ``pulsarity plugin check``."""

    check: str
    """Diagnostic check identifier (e.g. ``'forbidden-import'``)."""
    passed: bool
    """Whether this check succeeded."""
    message: str
    """Human-readable diagnostic message."""
    location: str = ""
    """Optional ``file:line`` or symbol location."""

    def to_dict(self) -> dict[str, Any]:
        """Serialize this finding to a JSON-compatible dictionary."""
        return {
            "check": self.check,
            "passed": self.passed,
            "message": self.message,
            "location": self.location,
        }


@dataclass(slots=True, kw_only=True)
class PluginCheckReport:
    """Aggregated result from ``pulsarity plugin check``."""

    target: str
    """Checked directory path or installed namespace."""
    namespace: str = ""
    """Discovered plugin namespace when available."""
    findings: list[CheckFinding] = field(default_factory=list)
    """Ordered list of diagnostic findings."""

    @property
    def passed(self) -> bool:
        """Return ``True`` when at least one check ran and all checks passed."""
        return bool(self.findings) and all(f.passed for f in self.findings)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this report to a JSON-compatible dictionary."""
        return {
            "target": self.target,
            "namespace": self.namespace,
            "passed": self.passed,
            "findings": [f.to_dict() for f in self.findings],
        }


def _is_forbidden_module(module_name: str | None) -> bool:
    """Return ``True`` if ``module_name`` targets internal Pulsarity packages."""
    if module_name is None or not module_name:
        return False

    return any(
        module_name == prefix or module_name.startswith(f"{prefix}.")
        for prefix in _FORBIDDEN_PREFIXES
    )


def check_forbidden_imports(root: Path) -> tuple[CheckFinding, ...]:
    """Scan Python source files under ``root`` for internal Pulsarity imports.

    Args:
        root: Directory tree containing plugin Python modules.

    Returns:
        Tuple of failing ``CheckFinding`` records for each forbidden import.
    """
    findings: list[CheckFinding] = []

    for py_file in sorted(root.rglob("*.py")):
        try:
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
        except (OSError, SyntaxError) as exc:
            findings.append(
                CheckFinding(
                    check="python-syntax",
                    passed=False,
                    message=f"Failed to parse Python file: {exc}",
                    location=str(py_file),
                )
            )
            continue

        rel_path = str(py_file.relative_to(root))

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                findings.extend(
                    CheckFinding(
                        check="forbidden-import",
                        passed=False,
                        message=(
                            f"Forbidden internal import {alias.name!r}; "
                            "import from pulsarity.api.* instead"
                        ),
                        location=f"{rel_path}:{node.lineno}",
                    )
                    for alias in node.names
                    if _is_forbidden_module(alias.name)
                )
            elif isinstance(node, ast.ImportFrom) and _is_forbidden_module(node.module):
                findings.append(
                    CheckFinding(
                        check="forbidden-import",
                        passed=False,
                        message=(
                            f"Forbidden internal import from {node.module!r}; "
                            "import from pulsarity.api.* instead"
                        ),
                        location=f"{rel_path}:{node.lineno}",
                    )
                )

    return tuple(findings)


@contextlib.contextmanager
def _temporary_sys_path(path: Path) -> Generator[None]:
    """Temporarily prepend ``path`` to ``sys.path`` and clear imported modules."""
    path_str = str(path.resolve())
    inserted = path_str not in sys.path
    before_modules = set(sys.modules)

    if inserted:
        sys.path.insert(0, path_str)

    try:
        yield
    finally:
        for mod_name in set(sys.modules) - before_modules:
            mod = sys.modules.get(mod_name)
            mod_file = getattr(mod, "__file__", None)

            if isinstance(mod_file, str) and Path(mod_file).resolve().is_relative_to(
                path.resolve()
            ):
                sys.modules.pop(mod_name, None)

        if inserted and path_str in sys.path:
            sys.path.remove(path_str)


def _load_target_attr(target_spec: str) -> Any:
    """Import ``module.path:AttrName`` entry-point target."""
    module_name, sep, attr_path = target_spec.partition(":")

    if not sep or not module_name or not attr_path:
        msg = f"Invalid entry-point target {target_spec!r}; expected 'module:attr'"
        raise ValueError(msg)

    obj: Any = importlib.import_module(module_name)

    for attr in attr_path.split("."):
        obj = getattr(obj, attr)

    return obj


async def _validate_rulesets_and_timers(report: PluginCheckReport) -> None:
    """Validate registered rulesets and timer interfaces in ``ctx``."""
    for ruleset_cls in ctx.ruleset_registry.list_registered():
        try:
            assert_valid_ruleset(ruleset_cls, check_localizations=True)
        except AssertionError as exc:
            report.findings.append(
                CheckFinding(
                    check="ruleset-contract",
                    passed=False,
                    message=str(exc),
                    location=ruleset_cls.__name__,
                )
            )
        else:
            report.findings.append(
                CheckFinding(
                    check="ruleset-contract",
                    passed=True,
                    message=f"Ruleset {ruleset_cls.__meta__.uid!r} passed contract",
                    location=ruleset_cls.__name__,
                )
            )

    for timer_spec in ctx.timer_registry.list_registered():
        try:
            await assert_valid_timer_interface(
                timer_spec.cls,
                check_localizations=True,
            )
        except AssertionError as exc:
            report.findings.append(
                CheckFinding(
                    check="timer-contract",
                    passed=False,
                    message=str(exc),
                    location=timer_spec.cls.__name__,
                )
            )
        else:
            report.findings.append(
                CheckFinding(
                    check="timer-contract",
                    passed=True,
                    message=f"Timer {timer_spec.meta.uid!r} passed contract",
                    location=timer_spec.cls.__name__,
                )
            )


def _validate_permissions_and_pages(report: PluginCheckReport) -> None:
    """Validate ``en-us`` localization keys on registered permissions and UI pages."""
    for perm_spec in ctx.permission_registry.specs.values():
        for key_name, key in (
            ("label_key", perm_spec.label_key),
            ("description_key", perm_spec.description_key),
        ):
            if key is not None and not ctx.localization_registry.has_default_message(
                key
            ):
                report.findings.append(
                    CheckFinding(
                        check="localization",
                        passed=False,
                        message=(
                            f"Permission {perm_spec.key!r} missing en-us "
                            f"{key_name} {key.qualified!r}"
                        ),
                        location=perm_spec.key,
                    )
                )

    for page in ctx.ui_registry.pages:
        if (
            page.title_key is not None
            and not ctx.localization_registry.has_default_message(page.title_key)
        ):
            report.findings.append(
                CheckFinding(
                    check="localization",
                    passed=False,
                    message=(
                        f"UI page {page.name!r} missing en-us title_key "
                        f"{page.title_key.qualified!r}"
                    ),
                    location=page.name,
                )
            )


async def _validate_registered_components(report: PluginCheckReport) -> None:
    """Run contract and localization checks on all components in ``ctx``."""
    await _validate_rulesets_and_timers(report)

    for sys_info in ctx.field_registry.list_system_schemas():
        _check_schema_contract(report, sys_info.schema, sys_info.namespace)

    for target in EntityTarget:
        for ent_info in ctx.field_registry.list_entity_schemas(target):
            _check_schema_contract(
                report,
                ent_info.schema,
                f"{target.value}:{ent_info.namespace}",
            )

    _validate_permissions_and_pages(report)


def _check_schema_contract(
    report: PluginCheckReport,
    schema_cls: type[Any],
    location: str,
) -> None:
    """Validate a single ``@field_schema`` class and record finding."""
    try:
        assert_valid_field_schema(schema_cls, check_localizations=True)
    except AssertionError as exc:
        report.findings.append(
            CheckFinding(
                check="field-schema",
                passed=False,
                message=str(exc),
                location=location,
            )
        )
    else:
        report.findings.append(
            CheckFinding(
                check="field-schema",
                passed=True,
                message=f"Schema {schema_cls.__name__} passed contract",
                location=location,
            )
        )


def _detect_import_side_effects() -> list[str]:
    """Return names of any global ``ctx`` registries mutated at import time."""
    mutated: list[str] = []

    if ctx.ruleset_registry.list_registered():
        mutated.append("ruleset_registry")

    if ctx.timer_registry.list_registered():
        mutated.append("timer_registry")

    if ctx.field_registry.list_system_schemas() or any(
        ctx.field_registry.list_entity_schemas(target) for target in EntityTarget
    ):
        mutated.append("field_registry")

    if any(not spec.builtin for spec in ctx.permission_registry.specs.values()):
        mutated.append("permission_registry")

    if ctx.localization_registry.has_plugin_registrations():
        mutated.append("localization_registry")

    if ctx.ui_registry.pages or ctx.ui_registry.trees:
        mutated.append("ui_registry")

    if ctx.event_broker.has_registered_callbacks():
        mutated.append("event_broker")

    return mutated


def _exercise_plugin_lifecycle(
    report: PluginCheckReport,
    test_ctx: Any,
    plugin_cls: type[PulsarityPlugin],
    version: str,
) -> None:
    """Run ``setup()``, component contract checks, and ``teardown()``."""

    async def _exercise() -> None:
        async with test_ctx.load_plugin(plugin_cls, version=version):
            await _validate_registered_components(report)

    try:
        asyncio.run(_exercise())
    except Exception as exc:  # noqa: BLE001
        report.findings.append(
            CheckFinding(
                check="lifecycle",
                passed=False,
                message=f"Plugin setup/teardown failed: {exc}",
            )
        )
        return

    report.findings.append(
        CheckFinding(
            check="lifecycle",
            passed=True,
            message="Plugin setup() and teardown() completed cleanly",
        )
    )


def _check_loaded_plugin(
    report: PluginCheckReport,
    *,
    expected_namespace: str,
    plugin_loader: Any,
    version: str,
) -> None:
    """Import, validate, exercise, and inspect a plugin inside an isolated context."""
    with plugin_test_context() as test_ctx:
        try:
            plugin_cls = plugin_loader()
        except Exception as exc:  # noqa: BLE001
            report.findings.append(
                CheckFinding(
                    check="import",
                    passed=False,
                    message=f"Failed to import plugin: {exc}",
                    location=expected_namespace,
                )
            )
            return

        mutated = _detect_import_side_effects()

        if mutated:
            report.findings.append(
                CheckFinding(
                    check="import-side-effects",
                    passed=False,
                    message=(
                        "Plugin mutated global registries on import "
                        f"({', '.join(mutated)}); register via PluginRegistry and "
                        "apply() inside setup() instead"
                    ),
                    location=expected_namespace,
                )
            )
            return

        report.findings.append(
            CheckFinding(
                check="import-side-effects",
                passed=True,
                message="No import-time registry side effects detected",
            )
        )

        try:
            assert_valid_plugin(plugin_cls)
        except AssertionError as exc:
            report.findings.append(
                CheckFinding(
                    check="plugin-contract",
                    passed=False,
                    message=str(exc),
                )
            )
            return

        if not isinstance(plugin_cls, type) or not issubclass(
            plugin_cls, PulsarityPlugin
        ):  # pragma: no cover - already enforced by assert_valid_plugin
            return

        meta: PluginMeta = plugin_cls.__meta__

        if meta.namespace != expected_namespace:
            report.findings.append(
                CheckFinding(
                    check="namespace-match",
                    passed=False,
                    message=(
                        f"PluginMeta.namespace {meta.namespace!r} does not match "
                        f"entry-point name {expected_namespace!r}"
                    ),
                )
            )
            return

        compatible, compat_reason = check_runtime_compatibility(
            meta,
            pulsarity_version=pulsarity.__version__,
            gil_enabled=is_gil_enabled(),
            current_platform=normalize_platform(sys.platform),
        )

        if not compatible:
            report.findings.append(
                CheckFinding(
                    check="runtime-compatibility",
                    passed=False,
                    message=compat_reason or "Incompatible Pulsarity runtime",
                )
            )
            return

        report.findings.append(
            CheckFinding(
                check="plugin-contract",
                passed=True,
                message=f"Plugin {meta.namespace!r} satisfies PulsarityPlugin contract",
            )
        )
        _exercise_plugin_lifecycle(report, test_ctx, plugin_cls, version)


def _check_local_project(project_dir: Path, report: PluginCheckReport) -> None:
    """Validate a local plugin directory containing ``pyproject.toml``."""
    pyproject_path = (
        project_dir
        if project_dir.name == "pyproject.toml"
        else project_dir / "pyproject.toml"
    )
    root_dir = pyproject_path.parent

    if not pyproject_path.is_file():
        report.findings.append(
            CheckFinding(
                check="pyproject",
                passed=False,
                message=f"No pyproject.toml found at {pyproject_path}",
            )
        )
        return

    try:
        data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        report.findings.append(
            CheckFinding(
                check="pyproject",
                passed=False,
                message=f"Failed to parse pyproject.toml: {exc}",
            )
        )
        return

    project_table = data.get("project", {})
    entry_points = project_table.get("entry-points", {}).get(
        PLUGIN_ENTRY_POINT_GROUP, {}
    )

    if not isinstance(entry_points, dict) or not entry_points:
        report.findings.append(
            CheckFinding(
                check="entry-points",
                passed=False,
                message=(
                    f'Missing [project.entry-points."{PLUGIN_ENTRY_POINT_GROUP}"] '
                    "entries in pyproject.toml"
                ),
            )
        )
        return

    src_root = root_dir / "src" if (root_dir / "src").is_dir() else root_dir
    forbidden = check_forbidden_imports(src_root)
    report.findings.extend(forbidden)

    if not forbidden:
        report.findings.append(
            CheckFinding(
                check="forbidden-import",
                passed=True,
                message="No forbidden pulsarity._core or pulsarity._native imports",
            )
        )

    tool_pulsarity = data.get("tool", {}).get("pulsarity", {})
    _validate_tool_pulsarity_table(tool_pulsarity, report)

    version = str(project_table.get("version", "0.0.0"))

    with _temporary_sys_path(src_root):
        for ep_name, ep_target in entry_points.items():
            try:
                validate_plugin_namespace(ep_name)
            except (TypeError, ValueError) as exc:
                report.findings.append(
                    CheckFinding(
                        check="namespace",
                        passed=False,
                        message=str(exc),
                        location=str(ep_name),
                    )
                )
                continue

            report.namespace = ep_name
            target_str = str(ep_target)
            _check_loaded_plugin(
                report,
                expected_namespace=ep_name,
                plugin_loader=lambda spec=target_str: _load_target_attr(spec),
                version=version,
            )


def _validate_tool_pulsarity_table(
    tool_table: object,
    report: PluginCheckReport,
) -> None:
    """Validate optional ``[tool.pulsarity]`` compatibility flags in pyproject.toml."""
    if not tool_table:
        return

    if not isinstance(tool_table, dict):
        report.findings.append(
            CheckFinding(
                check="tool-metadata",
                passed=False,
                message="[tool.pulsarity] must be a TOML table",
            )
        )
        return

    free_threaded = tool_table.get("free-threaded")

    if free_threaded is not None and not isinstance(free_threaded, bool):
        report.findings.append(
            CheckFinding(
                check="tool-metadata",
                passed=False,
                message="[tool.pulsarity].free-threaded must be a boolean",
            )
        )

    for key, enum_cls in (
        ("platforms", PluginPlatform),
        ("gpus", GpuType),
    ):
        raw_list = tool_table.get(key)

        if raw_list is None:
            continue

        if not isinstance(raw_list, list) or not all(
            isinstance(item, str) for item in raw_list
        ):
            report.findings.append(
                CheckFinding(
                    check="tool-metadata",
                    passed=False,
                    message=f"[tool.pulsarity].{key} must be a list of strings",
                )
            )
            continue

        allowed = {member.value for member in enum_cls}
        invalid = [item for item in raw_list if item not in allowed]

        if invalid:
            report.findings.append(
                CheckFinding(
                    check="tool-metadata",
                    passed=False,
                    message=(
                        f"Invalid [tool.pulsarity].{key} values: {', '.join(invalid)}"
                    ),
                )
            )


def run_plugin_check(target: str | Path | None = None) -> PluginCheckReport:
    """Run static and runtime contract checks on a local or installed plugin.

    Args:
        target: Local project directory, ``pyproject.toml`` path, or installed
            plugin namespace. Defaults to the current working directory.

    Returns:
        Structured ``PluginCheckReport`` with per-check findings.
    """
    resolved_target = Path.cwd() if target is None else Path(target)
    report = PluginCheckReport(target=str(resolved_target))

    if resolved_target.exists():
        _check_local_project(resolved_target, report)
        return report

    namespace = str(target)
    report.namespace = namespace
    eps = {ep.namespace: ep for ep in discover_entry_points()}
    ep = eps.get(namespace)

    if ep is None:
        report.findings.append(
            CheckFinding(
                check="discovery",
                passed=False,
                message=(
                    f"Target {namespace!r} is neither an existing path nor an "
                    f"installed {PLUGIN_ENTRY_POINT_GROUP!r} entry point"
                ),
            )
        )
        return report

    _check_loaded_plugin(
        report,
        expected_namespace=ep.namespace,
        plugin_loader=ep.loader,
        version=ep.dist_version,
    )
    return report


def build_plugin_inspect_payload() -> dict[str, Any]:
    """Return machine-readable metadata about the installed Pulsarity runtime."""
    current_platform = normalize_platform(sys.platform)
    return {
        "pulsarity_version": pulsarity.__version__,
        "entry_point_group": PLUGIN_ENTRY_POINT_GROUP,
        "reserved_namespaces": sorted(RESERVED_PLUGIN_NAMESPACES),
        "platforms": [p.value for p in PluginPlatform],
        "gpu_types": [g.value for g in GpuType],
        "runtime": {
            "python_version": platform.python_version(),
            "gil_enabled": is_gil_enabled(),
            "platform": (
                current_platform.value if current_platform is not None else "unknown"
            ),
        },
        "event_ids": sorted(EventID.keys()),
        "entity_targets": [target.value for target in EntityTarget],
        "default_ui_pages": sorted(_DEFAULT_PAGE_NAMES),
        "system_permissions": sorted(perm.value for perm in SystemPerms),
    }
