"""Tests for external plugin contract, metadata, and runtime context."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, override

import pytest
from pulsarity._core.plugins.contract import (
    PLUGIN_ENTRY_POINT_GROUP,
    RESERVED_PLUGIN_NAMESPACES,
    GpuType,
    PluginContext,
    PluginMeta,
    PluginPlatform,
    PulsarityPlugin,
    validate_plugin_namespace,
)
from pulsarity.api import plugin as plugin_api

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    "namespace",
    [
        pytest.param("a", id="single-char"),
        pytest.param("my_plugin", id="underscores"),
        pytest.param("my-plugin-2", id="hyphens-digits"),
        pytest.param("a" * 64, id="max-length"),
    ],
)
def test_validate_plugin_namespace_accepts_valid(namespace: str) -> None:
    """Valid plugin namespaces pass validation unchanged."""
    assert validate_plugin_namespace(namespace) == namespace


def test_validate_plugin_namespace_rejects_non_string() -> None:
    """Non-string namespaces raise TypeError."""
    bad_namespace: Any = 123

    with pytest.raises(TypeError, match="Plugin namespace must be a string"):
        validate_plugin_namespace(bad_namespace)


@pytest.mark.parametrize(
    "namespace",
    [
        pytest.param("", id="empty"),
        pytest.param("MyPlugin", id="uppercase"),
        pytest.param("my.plugin", id="dot"),
        pytest.param("my plugin", id="space"),
        pytest.param("a" * 65, id="too-long"),
    ],
)
def test_validate_plugin_namespace_rejects_invalid_format(namespace: str) -> None:
    """Invalid namespace characters or lengths raise ValueError."""
    with pytest.raises(ValueError, match="Invalid plugin namespace"):
        validate_plugin_namespace(namespace)


@pytest.mark.parametrize("reserved", sorted(RESERVED_PLUGIN_NAMESPACES))
def test_validate_plugin_namespace_rejects_reserved(reserved: str) -> None:
    """Core-reserved namespaces cannot be claimed by external plugins."""
    with pytest.raises(ValueError, match="reserved by Pulsarity core"):
        validate_plugin_namespace(reserved)


def test_plugin_meta_accepts_valid_fields() -> None:
    """PluginMeta stores validated metadata and optional specifiers."""
    raw_platforms: Any = ("linux", PluginPlatform.MACOS)
    raw_gpus: Any = ("cuda", GpuType.VULKAN)
    meta = PluginMeta(
        namespace="lap_stats",
        display_name="Lap Stats",
        description="Computes lap telemetry.",
        author="Pilot",
        homepage="https://example.com",
        requires=("base_plugin",),
        pulsarity_version=">=0.1.0,<1.0.0",
        free_threaded=True,
        platforms=raw_platforms,
        gpus=raw_gpus,
    )

    assert meta.namespace == "lap_stats"
    assert meta.display_name == "Lap Stats"
    assert meta.requires == ("base_plugin",)
    assert meta.pulsarity_version == ">=0.1.0,<1.0.0"
    assert meta.free_threaded is True
    assert meta.platforms == (PluginPlatform.LINUX, PluginPlatform.MACOS)
    assert meta.gpus == (GpuType.CUDA, GpuType.VULKAN)


@pytest.mark.parametrize(
    ("kwargs", "exc_type", "pattern"),
    [
        pytest.param(
            {"namespace": "demo", "display_name": "   "},
            ValueError,
            "display_name must be a non-empty string",
            id="blank-display-name",
        ),
        pytest.param(
            {"namespace": "demo", "display_name": 42},
            TypeError,
            "display_name must be a string",
            id="non-str-display-name",
        ),
        pytest.param(
            {"namespace": "demo", "display_name": "Demo", "description": 1},
            TypeError,
            "description must be a string",
            id="non-str-description",
        ),
        pytest.param(
            {"namespace": "demo", "display_name": "Demo", "author": None},
            TypeError,
            "author must be a string",
            id="non-str-author",
        ),
        pytest.param(
            {"namespace": "demo", "display_name": "Demo", "homepage": 99},
            TypeError,
            "homepage must be a string",
            id="non-str-homepage",
        ),
        pytest.param(
            {"namespace": "demo", "display_name": "Demo", "requires": ["other"]},
            TypeError,
            "requires must be a tuple",
            id="non-tuple-requires",
        ),
        pytest.param(
            {"namespace": "demo", "display_name": "Demo", "requires": ("demo",)},
            ValueError,
            "cannot depend on itself",
            id="self-dependency",
        ),
        pytest.param(
            {
                "namespace": "demo",
                "display_name": "Demo",
                "requires": ("dep_a", "dep_a"),
            },
            ValueError,
            "duplicate dependency 'dep_a'",
            id="duplicate-dependency",
        ),
        pytest.param(
            {
                "namespace": "demo",
                "display_name": "Demo",
                "pulsarity_version": 123,
            },
            TypeError,
            "pulsarity_version must be a string",
            id="non-str-version-spec",
        ),
        pytest.param(
            {
                "namespace": "demo",
                "display_name": "Demo",
                "pulsarity_version": "not-a-specifier!!!",
            },
            ValueError,
            "not a valid PEP 440 specifier",
            id="invalid-version-spec",
        ),
        pytest.param(
            {"namespace": "demo", "display_name": "Demo", "free_threaded": "yes"},
            TypeError,
            "free_threaded must be a bool",
            id="non-bool-free-threaded",
        ),
        pytest.param(
            {"namespace": "demo", "display_name": "Demo", "platforms": ["linux"]},
            TypeError,
            "platforms must be a tuple",
            id="non-tuple-platforms",
        ),
        pytest.param(
            {"namespace": "demo", "display_name": "Demo", "platforms": (123,)},
            TypeError,
            "platforms entries must be PluginPlatform or str",
            id="non-str-platform-entry",
        ),
        pytest.param(
            {"namespace": "demo", "display_name": "Demo", "platforms": ("bsd",)},
            ValueError,
            "Invalid platforms entry 'bsd'",
            id="invalid-platform-entry",
        ),
        pytest.param(
            {
                "namespace": "demo",
                "display_name": "Demo",
                "platforms": ("linux", "linux"),
            },
            ValueError,
            "Duplicate platforms entry 'linux'",
            id="duplicate-platform-entry",
        ),
        pytest.param(
            {"namespace": "demo", "display_name": "Demo", "gpus": ("tpu",)},
            ValueError,
            "Invalid gpus entry 'tpu'",
            id="invalid-gpu-entry",
        ),
    ],
)
def test_plugin_meta_validation_errors(
    kwargs: dict[str, Any],
    exc_type: type[Exception],
    pattern: str,
) -> None:
    """Invalid PluginMeta arguments raise explicit TypeError or ValueError."""
    with pytest.raises(exc_type, match=pattern):
        PluginMeta(**kwargs)


def test_plugin_context_lazy_data_dir_and_properties(tmp_path: Path) -> None:
    """PluginContext exposes metadata/logger and creates data_dir lazily."""
    base_dir = tmp_path / "plugins_data"
    meta = PluginMeta(namespace="isolated_demo", display_name="Isolated Demo")
    plugin_ctx = PluginContext(meta=meta, version="1.2.3", base_data_dir=base_dir)

    assert plugin_ctx.namespace == "isolated_demo"
    assert plugin_ctx.meta is meta
    assert plugin_ctx.version == "1.2.3"
    assert plugin_ctx.logger.name == "pulsarity.plugins.isolated_demo"
    assert not (base_dir / "isolated_demo").exists()

    first_access = plugin_ctx.data_dir
    assert first_access == (base_dir / "isolated_demo").resolve()
    assert first_access.is_dir()
    assert plugin_ctx.data_dir == first_access


def test_plugin_context_rejects_escaped_data_dir(tmp_path: Path) -> None:
    """PluginContext prevents symlink/path escape outside base_data_dir."""
    base_dir = tmp_path / "plugins_data"
    base_dir.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    (base_dir / "escaped").symlink_to(outside_dir)

    meta = PluginMeta(namespace="escaped", display_name="Escaped")
    plugin_ctx = PluginContext(meta=meta, version="1.0.0", base_data_dir=base_dir)

    with pytest.raises(ValueError, match="escapes base root"):
        _ = plugin_ctx.data_dir


async def test_pulsarity_plugin_default_teardown_and_public_exports(
    tmp_path: Path,
) -> None:
    """PulsarityPlugin default teardown is a no-op and public API re-exports match."""

    class SamplePlugin(PulsarityPlugin):
        __meta__ = PluginMeta(namespace="sample_plugin", display_name="Sample Plugin")

        @override
        async def setup(self, ctx: PluginContext) -> None:
            _ = ctx

    plugin = SamplePlugin()
    plugin_ctx = PluginContext(
        meta=SamplePlugin.__meta__,
        version="0.1.0",
        base_data_dir=tmp_path,
    )

    await plugin.setup(plugin_ctx)
    await plugin.teardown(plugin_ctx)

    assert plugin_api.PLUGIN_ENTRY_POINT_GROUP == PLUGIN_ENTRY_POINT_GROUP
    assert plugin_api.PluginContext is PluginContext
    assert plugin_api.PluginMeta is PluginMeta
    assert plugin_api.PulsarityPlugin is PulsarityPlugin
