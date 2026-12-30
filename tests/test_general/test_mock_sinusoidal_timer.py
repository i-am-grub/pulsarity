"""Unit and lifecycle tests for the sinusoidal mock timer interface."""

import asyncio
import math

import pytest
from pulsarity._core import ctx
from pulsarity._core.timing_interface.timer_interface import (
    ConnectionStatus,
    FullSignalData,
)
from pulsarity._core.timing_interface.timer_manager import TimerInterfaceManager
from pulsarity._native.timers.sinusoidal_timer import (
    SinusoidalMockTimer,
    compute_sinusoidal_sample,
)


@pytest.mark.parametrize(
    ("elapsed_sec", "frequency_hz", "phase_deg", "amplitude", "expected"),
    [
        pytest.param(0.0, 1.0, 0.0, 255.0, 127.5, id="midpoint-at-zero-phase"),
        pytest.param(0.0, 1.0, 90.0, 255.0, 255.0, id="peak-at-90-deg"),
        pytest.param(0.0, 1.0, 270.0, 255.0, 0.0, id="trough-always-zero-at-270-deg"),
        pytest.param(0.0, 1.0, 90.0, 100.0, 100.0, id="custom-amplitude-peak"),
        pytest.param(0.0, 1.0, 270.0, 100.0, 0.0, id="custom-amplitude-lower-bound-0"),
        pytest.param(0.25, 1.0, 0.0, 200.0, 200.0, id="quarter-period-peak"),
        pytest.param(0.75, 1.0, 0.0, 200.0, 0.0, id="three-quarter-period-trough"),
        pytest.param(0.5, 1.0, 90.0, 0.0, 0.0, id="zero-amplitude-stays-zero"),
    ],
)
def test_compute_sinusoidal_sample(
    elapsed_sec: float,
    frequency_hz: float,
    phase_deg: float,
    amplitude: float,
    expected: float,
) -> None:
    """Sinusoidal samples stay bounded in [0.0, amplitude] across phase and time."""
    actual = compute_sinusoidal_sample(
        elapsed_sec,
        frequency_hz=frequency_hz,
        phase_deg=phase_deg,
        amplitude=amplitude,
    )
    assert math.isclose(actual, expected, abs_tol=1e-9)


async def test_sinusoidal_mock_timer_lifecycle_and_node_controls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SinusoidalMockTimer emits signals, applies settings, and shuts down cleanly."""
    TimerInterfaceManager.register(SinusoidalMockTimer)
    ctx.timer_manager.start()

    received: list[FullSignalData] = []
    enough_samples = asyncio.Event()

    def capture_signal(record: FullSignalData) -> None:
        received.append(record)

        if len(received) >= 4:
            enough_samples.set()

    monkeypatch.setattr(ctx.race_manager, "status_aware_signal_record", capture_signal)

    try:
        timer_id = await ctx.timer_manager.create_timer(
            "mock_sinusoidal",
            {"node_count": 2, "sample_rate_hz": 50.0},
        )

        active = ctx.timer_manager.list_active()
        assert len(active) == 1
        assert active[0].connection_status is ConnectionStatus.CONNECTED
        assert active[0].node_count == 2

        await asyncio.wait_for(enough_samples.wait(), timeout=2.0)
        assert all(0.0 <= rec.value <= 255.0 for rec in received)
        assert {rec.node_index for rec in received} == {0, 1}

        await ctx.timer_manager.update_node_settings(
            timer_id, 0, {"amplitude": 50.0, "phase_deg": 270.0}
        )
        await ctx.timer_manager.update_timer_settings(timer_id, {"frequency_hz": 1.0})

        received.clear()
        enough_samples.clear()
        await asyncio.wait_for(enough_samples.wait(), timeout=2.0)

        node0_samples = [rec.value for rec in received if rec.node_index == 0]
        assert node0_samples
        assert all(0.0 <= val <= 50.0 for val in node0_samples)

        await ctx.timer_manager.remove_timer(timer_id)
        assert ctx.timer_manager.list_active() == ()
    finally:
        await ctx.timer_manager.shutdown()
