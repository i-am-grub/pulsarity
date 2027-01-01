# Hardware Timing Interfaces

Pulsarity plugins can integrate custom serial or network timing hardware using
{py:mod}`pulsarity.api.timing`. Timer interfaces are `asyncio`-native and
follow a structural {py:class}`~pulsarity.api.timing.TimerInterface` protocol,
so no base-class inheritance is required.

## Core Building Blocks

1.  **Schemas ({py:mod}`pulsarity.api.fields`):** Declare startup config
    ({py:class}`~pulsarity.api.timing.TimerConfig`), timer-level settings
    ({py:class}`~pulsarity.api.timing.TimerSettings`), and per-node settings
    ({py:class}`~pulsarity.api.timing.NodeSettings`) using
    {py:func}`~pulsarity.api.fields.field_schema` and typed field specifiers
    (`bool_field`, `int_field`, `float_field`, `str_field`, `enum_field`,
    `choice_field`, etc.) from {py:mod}`pulsarity.api.fields`. Opt individual
    {py:class}`~pulsarity.api.timing.NodeSettings` fields into per-pilot or
    per-slot overlays with `Annotated[T, NodeFieldOptions(overlay=...)]` using
    {py:class}`~pulsarity.api.timing.OverlayScope` (`NONE` default, `PILOT`
    shared across nodes, or `PILOT_NODE` supporting per-node tuning).
2.  **Metadata ({py:class}`~pulsarity.api.timing.TimerMeta`):** Attach
    `__meta__: ClassVar[TimerMeta]` on the class with a unique `uid`,
    `display_name_key` ({py:class}`~pulsarity.api.localization.LocalizationKey`),
    optional `description_key`, and the schema classes.
3.  **Actions:** Decorate `async def` methods with
    {py:func}`~pulsarity.api.timing.timer_action` (timer-level) or
    {py:func}`~pulsarity.api.timing.node_action` (per-node, taking
    `node_index: int`).
4.  **Emitter ({py:class}`~pulsarity.api.timing.TimerEmitter`):** Use the
    manager-supplied `emitter` to push race-relative laps (`emit_lap`), signal
    samples (`emit_signal`), connection status (`set_connection_status`), and
    firmware-driven `notify_nodes_changed` / `notify_settings_changed` updates.

> [!IMPORTANT]
> All {py:class}`~pulsarity.api.timing.TimerEmitter` methods must be called on
> the `asyncio` event loop thread. If your driver uses a blocking worker thread
> or C callback, marshal calls back via `loop.call_soon_threadsafe(...)`.

## Minimal Example

```python
from collections.abc import Sequence
from typing import Annotated, ClassVar

import serialx
from pulsarity.api.fields import (
    FieldChoice,
    bool_field,
    choice_field,
    field_schema,
    int_field,
)
from pulsarity.api.localization import LocalizationPack, register_localizations
from pulsarity.api.timing import (
    ConnectionStatus,
    NodeFieldOptions,
    NodeSettings,
    OverlayScope,
    TimerConfig,
    TimerEmitter,
    TimerMeta,
    TimerSettings,
    node_action,
    register_timer,
    timer_action,
)


async def list_serial_ports() -> tuple[FieldChoice[str], ...]:
    ports = await serialx.async_comports()
    return tuple(FieldChoice(p.device, p.device) for p in ports)


l10n = register_localizations(
    "example_plugin",
    en_us=LocalizationPack(
        messages={
            "serial_port": "Serial Port",
            "baud_rate": "Baud Rate",
            "min_lap": "Minimum Lap (ms)",
            "frequency": "Frequency (MHz)",
            "rssi_threshold": "RSSI Threshold",
            "active": "Active",
            "calibrate_all": "Calibrate All",
            "calibrate_node": "Calibrate Node",
            "serial_timer_name": "Example Serial Timer",
            "serial_timer_desc": "Connects to a serial timing device.",
        },
    ),
)


@field_schema
class SerialConfig(TimerConfig):
    port: str = choice_field(
        display_name_key=l10n.key("serial_port"),
        choices=list_serial_ports,
        allow_custom=True,
    )
    baud_rate: int = int_field(
        default=115200,
        display_name_key=l10n.key("baud_rate"),
        min=9600,
    )


@field_schema
class ExampleTimerSettings(TimerSettings):
    min_lap_ms: int = int_field(
        default=3000,
        display_name_key=l10n.key("min_lap"),
        min=0,
    )


@field_schema
class ExampleNodeSettings(NodeSettings):
    frequency: int = int_field(
        default=5800,
        display_name_key=l10n.key("frequency"),
        min=5300,
        max=5950,
    )
    rssi_threshold: Annotated[
        int, NodeFieldOptions(overlay=OverlayScope.PILOT_NODE)
    ] = int_field(
        default=100,
        display_name_key=l10n.key("rssi_threshold"),
        min=0,
        max=255,
    )
    active: bool = bool_field(default=True, display_name_key=l10n.key("active"))


@register_timer
class ExampleTimer:
    __meta__: ClassVar[TimerMeta] = TimerMeta(
        uid="example_serial",
        display_name_key=l10n.key("serial_timer_name"),
        description_key=l10n.key("serial_timer_desc"),
        config_fields=SerialConfig,
        timer_settings=ExampleTimerSettings,
        node_settings=ExampleNodeSettings,
    )

    def __init__(self, config: SerialConfig, emitter: TimerEmitter) -> None:
        self._config = config
        self._emitter = emitter
        self._status = ConnectionStatus.DISCONNECTED
        self._timer_settings = ExampleTimerSettings()
        self._nodes: list[ExampleNodeSettings] = []

    @property
    def connection_status(self) -> ConnectionStatus:
        return self._status

    @property
    def timer_settings(self) -> ExampleTimerSettings:
        return self._timer_settings

    @property
    def nodes(self) -> Sequence[ExampleNodeSettings]:
        return tuple(self._nodes)

    async def start(self) -> None:
        self._status = ConnectionStatus.CONNECTED
        self._emitter.set_connection_status(self._status)
        # Populate nodes from hardware firmware and notify the manager:
        self._nodes = [ExampleNodeSettings() for _ in range(4)]
        self._emitter.notify_nodes_changed()

    async def shutdown(self) -> None:
        self._status = ConnectionStatus.DISCONNECTED

    async def apply_timer_settings(
        self, settings: ExampleTimerSettings, changed: frozenset[str]
    ) -> None:
        self._timer_settings = settings

    async def apply_node_settings(
        self, node_index: int, settings: ExampleNodeSettings, changed: frozenset[str]
    ) -> None:
        self._nodes[node_index] = settings

    @timer_action(uid="calibrate", display_name_key=l10n.key("calibrate_all"))
    async def calibrate_all(self) -> None: ...

    @node_action(uid="calibrate", display_name_key=l10n.key("calibrate_node"))
    async def calibrate_node(self, node_index: int) -> None: ...
```
