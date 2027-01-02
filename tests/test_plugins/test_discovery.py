"""Tests for plugin entry-point discovery, compatibility, and dependency ordering."""

from __future__ import annotations

import importlib.metadata
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from pulsarity._core.plugins.contract import PluginMeta, PluginPlatform
from pulsarity._core.plugins.discovery import (
    check_pulsarity_compatibility,
    check_runtime_compatibility,
    discover_entry_points,
    is_gil_enabled,
    normalize_platform,
    resolve_load_order,
)

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True, slots=True)
class _FakeDist:
    name: str
    version: str


@dataclass(frozen=True, slots=True)
class _FakeEntryPoint:
    name: str
    value: str
    dist: _FakeDist | None
    load: Callable[[], object]


@pytest.mark.parametrize(
    ("specifier", "current", "expected_ok", "expected_substr"),
    [
        pytest.param("", "0.1.0", True, None, id="empty-specifier"),
        pytest.param(">=0.1.0,<1.0.0", "0.2.5", True, None, id="matching-release"),
        pytest.param(
            ">=0.1.0,<1.0.0",
            "0.2.0.dev3+g1234",
            True,
            None,
            id="matching-dev-release",
        ),
        pytest.param(
            ">=0.1.0,<1.0.0",
            "0.2.0a1",
            True,
            None,
            id="matching-prerelease",
        ),
        pytest.param(
            ">=1.0.0",
            "0.5.0",
            False,
            "Requires Pulsarity >=1.0.0, but running 0.5.0",
            id="version-mismatch",
        ),
        pytest.param(
            "invalid!!!",
            "0.1.0",
            False,
            "Invalid pulsarity_version specifier",
            id="invalid-specifier",
        ),
        pytest.param(
            ">=0.1.0",
            "not-a-version",
            False,
            "Invalid Pulsarity version",
            id="invalid-current-version",
        ),
    ],
)
def test_check_pulsarity_compatibility(
    specifier: str,
    current: str,
    expected_ok: bool,
    expected_substr: str | None,
) -> None:
    """Compatibility check enforces PEP 440 bounds while allowing dev/prereleases."""
    ok, reason = check_pulsarity_compatibility(specifier, current)

    assert ok is expected_ok

    if expected_substr is None:
        assert reason is None
    else:
        assert reason is not None
        assert expected_substr in reason


def test_discover_entry_points_sorts_deterministically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """discover_entry_points sorts by (name, value) with optional dist metadata."""
    target_a = object()
    target_b = object()
    fake_eps = [
        _FakeEntryPoint(
            name="zeta",
            value="zeta_mod:ZetaPlugin",
            dist=None,
            load=lambda: target_b,
        ),
        _FakeEntryPoint(
            name="alpha",
            value="alpha_mod:AlphaPlugin",
            dist=_FakeDist(name="alpha-pkg", version="1.4.0"),
            load=lambda: target_a,
        ),
    ]

    def _fake_entry_points(*, group: str) -> list[_FakeEntryPoint]:
        assert group == "pulsarity.plugins"
        return fake_eps

    monkeypatch.setattr(importlib.metadata, "entry_points", _fake_entry_points)

    discovered = discover_entry_points()

    assert len(discovered) == 2
    assert discovered[0].namespace == "alpha"
    assert discovered[0].dist_name == "alpha-pkg"
    assert discovered[0].dist_version == "1.4.0"
    assert discovered[0].loader() is target_a

    assert discovered[1].namespace == "zeta"
    assert discovered[1].dist_name == ""
    assert discovered[1].dist_version == "0.0.0"
    assert discovered[1].loader() is target_b


def test_resolve_load_order_empty() -> None:
    """Empty metadata mapping produces empty order and no errors."""
    order, errors = resolve_load_order({})

    assert order == ()
    assert errors == {}


def test_resolve_load_order_alphabetical_and_diamond_dag() -> None:
    """Independent plugins sort alphabetically and diamonds respect dependencies."""
    metas = {
        "top": PluginMeta(
            namespace="top",
            display_name="Top",
            requires=("left", "right"),
        ),
        "right": PluginMeta(
            namespace="right",
            display_name="Right",
            requires=("base",),
        ),
        "left": PluginMeta(
            namespace="left",
            display_name="Left",
            requires=("base",),
        ),
        "base": PluginMeta(namespace="base", display_name="Base"),
        "aardvark": PluginMeta(namespace="aardvark", display_name="Aardvark"),
    }

    order, errors = resolve_load_order(metas)

    assert errors == {}
    assert order == ("aardvark", "base", "left", "right", "top")


def test_resolve_load_order_missing_and_transitive_failures() -> None:
    """Missing dependencies fail direct and transitive dependents."""
    metas = {
        "leaf": PluginMeta(
            namespace="leaf",
            display_name="Leaf",
            requires=("mid_a", "mid_b"),
        ),
        "mid_a": PluginMeta(
            namespace="mid_a",
            display_name="Mid A",
            requires=("missing_base",),
        ),
        "mid_b": PluginMeta(
            namespace="mid_b",
            display_name="Mid B",
            requires=("missing_base",),
        ),
        "healthy": PluginMeta(namespace="healthy", display_name="Healthy"),
    }

    order, errors = resolve_load_order(metas)

    assert order == ("healthy",)
    assert "Missing required plugin(s): missing_base" in errors["mid_a"]
    assert "Missing required plugin(s): missing_base" in errors["mid_b"]
    assert "Required plugin" in errors["leaf"]


def test_resolve_load_order_cycle_detection_with_healthy_plugin() -> None:
    """Circular dependencies are isolated while acyclic plugins still load."""
    metas = {
        "cycle_a": PluginMeta(
            namespace="cycle_a",
            display_name="Cycle A",
            requires=("cycle_b",),
        ),
        "cycle_b": PluginMeta(
            namespace="cycle_b",
            display_name="Cycle B",
            requires=("cycle_a",),
        ),
        "healthy": PluginMeta(namespace="healthy", display_name="Healthy"),
    }

    order, errors = resolve_load_order(metas)

    assert order == ("healthy",)
    assert errors == {
        "cycle_a": "Circular plugin dependency detected",
        "cycle_b": "Circular plugin dependency detected",
    }


@pytest.mark.parametrize(
    ("raw_platform", "expected"),
    [
        pytest.param("linux", PluginPlatform.LINUX, id="linux"),
        pytest.param("linux2", PluginPlatform.LINUX, id="linux2"),
        pytest.param("darwin", PluginPlatform.MACOS, id="darwin"),
        pytest.param("win32", PluginPlatform.WINDOWS, id="win32"),
        pytest.param("cygwin", PluginPlatform.WINDOWS, id="cygwin"),
        pytest.param("freebsd14", None, id="unknown"),
    ],
)
def test_normalize_platform(
    raw_platform: str,
    expected: PluginPlatform | None,
) -> None:
    """normalize_platform maps sys.platform strings to PluginPlatform."""
    assert normalize_platform(raw_platform) is expected


def test_is_gil_enabled_and_check_runtime_compatibility() -> None:
    """Runtime compatibility gates free-threading (opt-in) and platforms."""
    assert isinstance(is_gil_enabled(), bool)

    default_meta = PluginMeta(namespace="default_ext", display_name="Default")
    ok, reason = check_runtime_compatibility(
        default_meta,
        pulsarity_version="0.5.0",
        gil_enabled=True,
        current_platform=PluginPlatform.LINUX,
    )
    assert ok is True
    assert reason is None

    # GIL-disabled rejects default opt-in free_threaded=False
    ok_ft, reason_ft = check_runtime_compatibility(
        default_meta,
        pulsarity_version="0.5.0",
        gil_enabled=False,
        current_platform=PluginPlatform.LINUX,
    )
    assert ok_ft is False
    assert reason_ft is not None
    assert "free_threaded=True" in reason_ft

    # Platform mismatch rejected
    linux_ft_meta = PluginMeta(
        namespace="linux_ft",
        display_name="Linux FT",
        free_threaded=True,
        platforms=(PluginPlatform.LINUX,),
    )
    ok_mac, reason_mac = check_runtime_compatibility(
        linux_ft_meta,
        pulsarity_version="0.5.0",
        gil_enabled=False,
        current_platform=PluginPlatform.MACOS,
    )
    assert ok_mac is False
    assert reason_mac is not None
    assert "Requires platform linux, but running on macos" in reason_mac

    # Matching GIL-disabled + platform passes
    ok_linux, reason_linux = check_runtime_compatibility(
        linux_ft_meta,
        pulsarity_version="0.5.0",
        gil_enabled=False,
        current_platform=PluginPlatform.LINUX,
    )
    assert ok_linux is True
    assert reason_linux is None
