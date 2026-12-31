"""Sinusoidal signal generator mock timer interface."""

import asyncio
import contextlib
import math
from typing import TYPE_CHECKING, ClassVar, Final, final

from pulsarity.api.fields import field_schema, float_field, int_field
from pulsarity.api.localization import LocalizationKey
from pulsarity.api.timing import (
    ConnectionStatus,
    NodeSettings,
    TimerConfig,
    TimerEmitter,
    TimerMeta,
    TimerSettings,
    register_timer,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

_MAX_SIGNAL: Final[float] = 255.0
_FULL_CIRCLE_DEG: Final[float] = 360.0
_MILLIS_PER_SEC: Final[float] = 1000.0


def compute_sinusoidal_sample(
    elapsed_sec: float,
    *,
    frequency_hz: float,
    phase_deg: float,
    amplitude: float,
) -> float:
    """Compute a sinusoidal signal value bounded between `0.0` and `amplitude`.

    The lower bound is always `0.0`; `amplitude` sets the upper peak within
    `[0.0, 255.0]`.

    Args:
        elapsed_sec: Elapsed seconds since the generator started.
        frequency_hz: Oscillation frequency in Hertz.
        phase_deg: Phase offset in degrees.
        amplitude: Maximum peak value in `[0.0, 255.0]`.

    Returns:
        Sample value in `[0.0, amplitude]`.
    """
    radians = (2.0 * math.pi * frequency_hz * elapsed_sec) + math.radians(phase_deg)
    return (amplitude * 0.5) * (1.0 + math.sin(radians))


@final
@field_schema
class SinusoidalTimerConfig(TimerConfig):
    """Startup configuration for `SinusoidalMockTimer`."""

    node_count: int = int_field(
        default=4,
        display_name_key=LocalizationKey("timer_mock_sinusoidal_node_count_name"),
        description_key=LocalizationKey("timer_mock_sinusoidal_node_count_description"),
        min=1,
        max=8,
    )
    sample_rate_hz: float = float_field(
        default=10.0,
        display_name_key=LocalizationKey("timer_mock_sinusoidal_sample_rate_name"),
        description_key=LocalizationKey(
            "timer_mock_sinusoidal_sample_rate_description"
        ),
        min=0.5,
        max=60.0,
        step=0.5,
    )


@final
@field_schema
class SinusoidalTimerSettings(TimerSettings):
    """Timer-level runtime controls for `SinusoidalMockTimer`."""

    frequency_hz: float = float_field(
        default=0.25,
        display_name_key=LocalizationKey("timer_mock_sinusoidal_frequency_name"),
        description_key=LocalizationKey("timer_mock_sinusoidal_frequency_description"),
        min=0.05,
        max=5.0,
        step=0.05,
        use_slider=True,
    )


@final
@field_schema
class SinusoidalNodeSettings(NodeSettings):
    """Per-node runtime controls for `SinusoidalMockTimer`."""

    amplitude: float = float_field(
        default=_MAX_SIGNAL,
        display_name_key=LocalizationKey("timer_mock_sinusoidal_amplitude_name"),
        description_key=LocalizationKey("timer_mock_sinusoidal_amplitude_description"),
        min=0.0,
        max=_MAX_SIGNAL,
        step=1.0,
        use_slider=True,
    )
    phase_deg: float = float_field(
        default=0.0,
        display_name_key=LocalizationKey("timer_mock_sinusoidal_phase_name"),
        description_key=LocalizationKey("timer_mock_sinusoidal_phase_description"),
        min=0.0,
        max=_FULL_CIRCLE_DEG,
        step=5.0,
        use_slider=True,
    )


@register_timer
@final
class SinusoidalMockTimer:
    """Mock timer generating sinusoidal signals in `[0, 255]` for each node."""

    __slots__ = (
        "_config",
        "_emitter",
        "_nodes",
        "_sample_task",
        "_start_time",
        "_status",
        "_timer_settings",
    )

    __meta__: ClassVar[TimerMeta] = TimerMeta(
        uid="mock_sinusoidal",
        display_name_key=LocalizationKey("timer_mock_sinusoidal_name"),
        description_key=LocalizationKey("timer_mock_sinusoidal_description"),
        config_fields=SinusoidalTimerConfig,
        timer_settings=SinusoidalTimerSettings,
        node_settings=SinusoidalNodeSettings,
    )

    def __init__(
        self,
        config: SinusoidalTimerConfig,
        emitter: TimerEmitter,
    ) -> None:
        self._config = config
        self._emitter = emitter
        self._status = ConnectionStatus.DISCONNECTED
        self._timer_settings = SinusoidalTimerSettings()
        self._nodes: list[SinusoidalNodeSettings] = [
            SinusoidalNodeSettings(
                phase_deg=(idx * _FULL_CIRCLE_DEG / config.node_count)
                % _FULL_CIRCLE_DEG
            )
            for idx in range(config.node_count)
        ]
        self._sample_task: asyncio.Task[None] | None = None
        self._start_time: float = 0.0

    @property
    def connection_status(self) -> ConnectionStatus:
        """Current simulated hardware connection state."""
        return self._status

    @property
    def timer_settings(self) -> SinusoidalTimerSettings:
        """Current timer-level oscillation frequency settings."""
        return self._timer_settings

    @property
    def nodes(self) -> Sequence[SinusoidalNodeSettings]:
        """Current per-node amplitude and phase settings."""
        return tuple(self._nodes)

    async def start(self) -> None:
        """Start the sinusoidal signal generator task."""
        loop = asyncio.get_running_loop()
        self._start_time = loop.time()
        self._status = ConnectionStatus.CONNECTED
        self._emitter.set_connection_status(self._status)
        self._sample_task = loop.create_task(
            self._sample_loop(),
            name="sinusoidal_mock_timer_loop",
        )

    async def shutdown(self) -> None:
        """Stop the generator task and transition to disconnected."""
        task = self._sample_task
        self._sample_task = None

        if task is not None and not task.done():
            task.cancel()

            with contextlib.suppress(asyncio.CancelledError):
                await task

        self._status = ConnectionStatus.DISCONNECTED
        self._emitter.set_connection_status(self._status)

    async def apply_timer_settings(
        self,
        settings: SinusoidalTimerSettings,
        changed: frozenset[str],
    ) -> None:
        """Apply updated timer-level settings."""
        _ = changed
        self._timer_settings = settings

    async def apply_node_settings(
        self,
        node_index: int,
        settings: SinusoidalNodeSettings,
        changed: frozenset[str],
    ) -> None:
        """Apply updated phase and amplitude settings to a specific node."""
        _ = changed
        self._nodes[node_index] = settings

    async def _sample_loop(self) -> None:
        """Emit sinusoidal signal samples for all nodes at `sample_rate_hz`."""
        loop = asyncio.get_running_loop()
        period_sec = 1.0 / self._config.sample_rate_hz

        while True:
            elapsed_sec = loop.time() - self._start_time
            elapsed_ms = max(0, int(elapsed_sec * _MILLIS_PER_SEC))
            freq = self._timer_settings.frequency_hz

            for idx, node in enumerate(self._nodes):
                sample = compute_sinusoidal_sample(
                    elapsed_sec,
                    frequency_hz=freq,
                    phase_deg=node.phase_deg,
                    amplitude=node.amplitude,
                )
                self._emitter.emit_signal(
                    millis=elapsed_ms,
                    node_index=idx,
                    value=sample,
                )

            await asyncio.sleep(period_sec)
