"""Tests for NodeSettings overlay metadata, resolution, persistence, and lifecycle."""

from __future__ import annotations

from typing import Annotated, Any, ClassVar

import pytest
from pulsarity._core import ctx
from pulsarity.api import timing as api_timing
from pulsarity.api.fields import field_schema, int_field, str_field
from pulsarity.api.localization import LocalizationKey
from pulsarity.api.timing import (
    ConnectionStatus,
    EmptyConfig,
    EmptyTimerSettings,
    NodeFieldOptions,
    NodeSettings,
    OverlayScope,
    TimerEmitter,
    TimerMeta,
    register_timer,
)


def test_public_timing_api_exports_overlay_types() -> None:
    """pulsarity.api.timing exports NodeFieldOptions and OverlayScope."""
    assert api_timing.NodeFieldOptions is NodeFieldOptions
    assert api_timing.OverlayScope is OverlayScope
    assert NodeFieldOptions().overlay is OverlayScope.NONE


def test_node_field_options_rejects_invalid_overlay_scope() -> None:
    """NodeFieldOptions rejects non-OverlayScope values with TypeError."""
    with pytest.raises(TypeError, match="overlay must be an OverlayScope member"):
        NodeFieldOptions(overlay="pilot")  # ty: ignore[invalid-argument-type]


def test_registry_extracts_node_field_options() -> None:
    """TimerRegistry extracts NodeFieldOptions from Annotated NodeSettings fields."""

    @field_schema
    class OverlayNodeSettings(NodeSettings):
        frequency: int = int_field(
            default=5800,
            display_name_key=LocalizationKey("freq"),
        )
        band: Annotated[str, NodeFieldOptions(overlay=OverlayScope.NONE)] = str_field(
            default="R",
            display_name_key=LocalizationKey("band"),
        )
        transponder_id: Annotated[
            Annotated[int, NodeFieldOptions(overlay=OverlayScope.PILOT)],
            "nested-meta",
        ] = int_field(
            default=0,
            display_name_key=LocalizationKey("transponder"),
        )
        rssi_threshold: Annotated[
            int,
            "extra-metadata",
            NodeFieldOptions(overlay=OverlayScope.PILOT_NODE),
        ] = int_field(
            default=100,
            display_name_key=LocalizationKey("rssi"),
        )

    @register_timer
    class OverlayMetaTimer:
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="overlay_meta_timer",
            display_name_key=LocalizationKey("overlay_meta_timer"),
            node_settings=OverlayNodeSettings,
        )

        def __init__(self, config: EmptyConfig, emitter: TimerEmitter) -> None:
            self._config = config
            self._emitter = emitter

        @property
        def connection_status(self) -> ConnectionStatus:
            return ConnectionStatus.CONNECTED

        @property
        def timer_settings(self) -> EmptyTimerSettings:
            return EmptyTimerSettings()

        @property
        def nodes(self) -> tuple[OverlayNodeSettings, ...]:
            return ()

        async def start(self) -> None:
            pass

        async def shutdown(self) -> None:
            pass

        async def apply_timer_settings(
            self, settings: EmptyTimerSettings, changed: frozenset[str]
        ) -> None:
            pass

        async def apply_node_settings(
            self,
            node_index: int,
            settings: OverlayNodeSettings,
            changed: frozenset[str],
        ) -> None:
            pass

    spec = ctx.timer_registry.get("overlay_meta_timer")

    assert dict(spec.node_field_options) == {
        "frequency": NodeFieldOptions(overlay=OverlayScope.NONE),
        "band": NodeFieldOptions(overlay=OverlayScope.NONE),
        "transponder_id": NodeFieldOptions(overlay=OverlayScope.PILOT),
        "rssi_threshold": NodeFieldOptions(overlay=OverlayScope.PILOT_NODE),
    }
    assert isinstance(spec.node_field_options, type(spec.timer_actions))


def test_registry_rejects_duplicate_node_field_options() -> None:
    """TimerRegistry rejects NodeSettings fields with multiple NodeFieldOptions."""

    @field_schema
    class DuplicateOptionsNodeSettings(NodeSettings):
        rssi: Annotated[
            int,
            NodeFieldOptions(overlay=OverlayScope.PILOT),
            NodeFieldOptions(overlay=OverlayScope.PILOT_NODE),
        ] = int_field(
            default=100,
            display_name_key=LocalizationKey("rssi"),
        )

    class DuplicateOptionsTimer:
        __meta__: ClassVar[TimerMeta] = TimerMeta(
            uid="dup_options_timer",
            display_name_key=LocalizationKey("dup_options_timer"),
            node_settings=DuplicateOptionsNodeSettings,
        )

        def __init__(self, config: EmptyConfig, emitter: TimerEmitter) -> None:
            self._config = config
            self._emitter = emitter

        @property
        def connection_status(self) -> ConnectionStatus:
            return ConnectionStatus.CONNECTED

        @property
        def timer_settings(self) -> EmptyTimerSettings:
            return EmptyTimerSettings()

        @property
        def nodes(self) -> tuple[Any, ...]:
            return ()

        async def start(self) -> None:
            pass

        async def shutdown(self) -> None:
            pass

        async def apply_timer_settings(
            self, settings: EmptyTimerSettings, changed: frozenset[str]
        ) -> None:
            pass

        async def apply_node_settings(
            self, node_index: int, settings: Any, changed: frozenset[str]
        ) -> None:
            pass

    with pytest.raises(TypeError, match="may define at most one NodeFieldOptions"):
        ctx.timer_registry.register(DuplicateOptionsTimer)
