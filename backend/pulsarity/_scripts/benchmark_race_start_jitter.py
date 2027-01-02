"""Standalone benchmark harness for measuring race-start wakeup jitter."""

import argparse
import asyncio
import contextlib
import json
import math
import statistics
import sys
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

import pulsarity._core.events.server as server_evts
from pulsarity._core import ctx
from pulsarity._core._protobuf.websocket_pb2 import EventID
from pulsarity._core.events import EventBroker
from pulsarity._core.race._state import (
    DEFAULT_START_WAKEUP_DRIFT_WARN_MS,
    RaceStateManager,
)
from pulsarity._core.race.manager import RaceManager
from pulsarity._core.race.ruleset import RulesetCustomFields, SafeRaceFormat
from pulsarity._core.timing_interface.timer_interface import FullSignalData
from pulsarity._core.utils.background import BackgroundTaskManager

if TYPE_CHECKING:
    from collections.abc import Sequence


@dataclass(frozen=True, slots=True)
class BenchmarkConfig:
    """Configuration options for the race-start wakeup jitter benchmark."""

    iterations: int = 25
    """Number of staged-to-start transitions to measure."""
    stage_time_sec: int = 0
    """Deterministic staging delay in seconds per iteration."""
    random_stage_delay_ms: int = 100
    """Maximum random staging delay in milliseconds."""
    ws_subscribers: int = 8
    """Number of simulated WebSocket subscriber tasks."""
    ws_rate_hz: float = 20.0
    """Heartbeat broadcast rate in Hz."""
    signal_rate_hz: float = 50.0
    """Signal batch ingestion rate in Hz."""
    signal_nodes: int = 8
    """Number of timer nodes per signal batch."""
    warn_threshold_ms: float = DEFAULT_START_WAKEUP_DRIFT_WARN_MS
    """Drift warning threshold in milliseconds."""


@dataclass(frozen=True, slots=True)
class DriftSummary:
    """Aggregated race-start wakeup drift statistics in milliseconds."""

    count: int
    """Number of measured race starts."""
    min_ms: float
    """Minimum observed wakeup drift in milliseconds."""
    p50_ms: float
    """Median (50th percentile) wakeup drift in milliseconds."""
    p95_ms: float
    """95th percentile wakeup drift in milliseconds."""
    p99_ms: float
    """99th percentile wakeup drift in milliseconds."""
    max_ms: float
    """Maximum observed wakeup drift in milliseconds."""
    mean_ms: float
    """Arithmetic mean wakeup drift in milliseconds."""
    over_threshold_count: int
    """Number of starts exceeding the warning threshold."""


def _percentile(sorted_values: Sequence[float], percentile: float) -> float:
    """Compute a linearly interpolated percentile from pre-sorted values.

    Args:
        sorted_values: Non-empty sequence of numbers sorted in ascending order.
        percentile: Percentile in the inclusive range `[0.0, 100.0]`.

    Returns:
        The interpolated percentile value.
    """
    if len(sorted_values) == 1:
        return sorted_values[0]

    rank = (percentile / 100.0) * (len(sorted_values) - 1)
    lower_idx = math.floor(rank)
    upper_idx = math.ceil(rank)

    if lower_idx == upper_idx:
        return sorted_values[lower_idx]

    fraction = rank - lower_idx
    lower_val = sorted_values[lower_idx]
    upper_val = sorted_values[upper_idx]
    return lower_val + (upper_val - lower_val) * fraction


def summarize_drifts(
    samples_ms: Sequence[float],
    warn_threshold_ms: float,
) -> DriftSummary:
    """Summarize wakeup drift samples into percentile and threshold metrics.

    Args:
        samples_ms: Measured wakeup drift samples in milliseconds.
        warn_threshold_ms: Threshold in milliseconds for counting high-drift starts.

    Returns:
        A `DriftSummary` containing min, p50, p95, p99, max, mean, and exceedances.

    Raises:
        ValueError: If `samples_ms` is empty.
    """
    if not samples_ms:
        msg = "samples_ms must not be empty"
        raise ValueError(msg)

    ordered = sorted(samples_ms)
    over_count = sum(1 for value in ordered if value > warn_threshold_ms)

    return DriftSummary(
        count=len(ordered),
        min_ms=ordered[0],
        p50_ms=_percentile(ordered, 50.0),
        p95_ms=_percentile(ordered, 95.0),
        p99_ms=_percentile(ordered, 99.0),
        max_ms=ordered[-1],
        mean_ms=statistics.fmean(ordered),
        over_threshold_count=over_count,
    )


async def _ws_subscriber_loop(received: list[int], idx: int) -> None:
    """Consume broadcast events and serialize them like a WebSocket client."""
    async with ctx.event_broker.subscribe() as stream:
        async for event in stream:
            _ = event.message_dump_protobuf()
            received[idx] += 1


async def _ws_publisher_loop(rate_hz: float) -> None:
    """Publish periodic heartbeat events to simulate WebSocket broadcast load."""
    interval = 1.0 / rate_hz

    while True:
        now_ms = ctx.evt_loop.time() * 1000.0
        ctx.event_broker.publish(
            server_evts.SystemHeartBeat(
                client_send_ms=now_ms,
                server_recv_ms=now_ms,
                server_send_ms=now_ms,
            )
        )
        await asyncio.sleep(interval)


async def _signal_traffic_loop(rate_hz: float, node_count: int) -> None:
    """Feed simulated timer signal readings into `ctx.race_manager`."""
    interval = 1.0 / rate_hz
    seq = 0

    while True:
        now_ms = int(ctx.evt_loop.time() * 1000.0)

        for node_index in range(node_count):
            ctx.race_manager.add_signal_record(
                FullSignalData(
                    millis=now_ms,
                    node_index=node_index,
                    value=float((seq + node_index) % 256),
                    timer_uid="benchmark-timer",
                    timer_index=0,
                )
            )

        seq += 1
        await asyncio.sleep(interval)


async def run_benchmark(config: BenchmarkConfig) -> DriftSummary:
    """Run staged-to-start race transitions under simulated event-loop traffic.

    Args:
        config: Benchmark load and timing parameters.

    Returns:
        Aggregated `DriftSummary` across all measured race starts.

    Raises:
        RuntimeError: If a race start does not record wakeup drift.
    """
    ctx.evt_loop = asyncio.get_running_loop()
    ctx.background_tasks = BackgroundTaskManager()
    ctx.event_broker = EventBroker()
    ctx.race_manager = RaceManager()

    state_manager = RaceStateManager(wakeup_drift_warn_ms=config.warn_threshold_ms)
    race_format = SafeRaceFormat(
        stage_time_sec=config.stage_time_sec,
        random_stage_delay=config.random_stage_delay_ms,
        unlimited_time=True,
        race_time_sec=0,
        overtime_sec=0,
        fields=RulesetCustomFields(),
    )

    start_event = asyncio.Event()

    async def _on_race_start(_data: object) -> None:
        start_event.set()

    ctx.event_broker.register_event_callback(_on_race_start, EventID.EVENT_RACE_START)

    received_counts = [0] * config.ws_subscribers
    bg_tasks: list[asyncio.Task[None]] = [
        asyncio.create_task(_ws_subscriber_loop(received_counts, idx))
        for idx in range(config.ws_subscribers)
    ]

    if config.ws_rate_hz > 0.0 and config.ws_subscribers > 0:
        bg_tasks.append(asyncio.create_task(_ws_publisher_loop(config.ws_rate_hz)))

    if config.signal_rate_hz > 0.0 and config.signal_nodes > 0:
        bg_tasks.append(
            asyncio.create_task(
                _signal_traffic_loop(config.signal_rate_hz, config.signal_nodes)
            )
        )

    samples_ms: list[float] = []

    try:
        # Allow subscriber tasks to register before scheduling the first race.
        await asyncio.sleep(0)

        for _ in range(config.iterations):
            start_event.clear()
            assigned_start = ctx.evt_loop.time() + 0.01
            state_manager.schedule_race(race_format, assigned_start=assigned_start)
            await start_event.wait()

            drift_ms = state_manager.last_start_wakeup_drift_ms

            if drift_ms is None:
                msg = "Race start did not record wakeup drift"
                raise RuntimeError(msg)

            samples_ms.append(drift_ms)
            state_manager.stop_race()
            state_manager.reset()
            ctx.race_manager._signal_data.clear()

    finally:
        for task in bg_tasks:
            task.cancel()

        for task in bg_tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task

        await ctx.background_tasks.shutdown(5)

    return summarize_drifts(samples_ms, config.warn_threshold_ms)


def _build_parser(prog: str | None = None) -> argparse.ArgumentParser:
    """Create the CLI argument parser for the jitter benchmark."""
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Measure race-start asyncio wakeup jitter under simulated load.",
    )
    parser.add_argument(
        "-n",
        "--iterations",
        type=int,
        default=25,
        help="Number of staged-to-start transitions to run (default: 25).",
    )
    parser.add_argument(
        "--stage-time-sec",
        type=int,
        default=0,
        help="Deterministic stage delay in seconds (default: 0).",
    )
    parser.add_argument(
        "--random-stage-delay-ms",
        type=int,
        default=100,
        help="Maximum random stage delay in milliseconds (default: 100).",
    )
    parser.add_argument(
        "--ws-subscribers",
        type=int,
        default=8,
        help="Simulated WebSocket subscriber tasks (default: 8).",
    )
    parser.add_argument(
        "--ws-rate-hz",
        type=float,
        default=20.0,
        help="Simulated WebSocket heartbeat broadcast rate in Hz (default: 20.0).",
    )
    parser.add_argument(
        "--signal-rate-hz",
        type=float,
        default=50.0,
        help="Simulated timer signal ingestion rate in Hz (default: 50.0).",
    )
    parser.add_argument(
        "--signal-nodes",
        type=int,
        default=8,
        help="Number of simulated timer nodes per signal batch (default: 8).",
    )
    parser.add_argument(
        "--warn-threshold-ms",
        type=float,
        default=DEFAULT_START_WAKEUP_DRIFT_WARN_MS,
        help="Drift warning threshold in milliseconds (default: 10.0).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit benchmark summary as JSON.",
    )
    return parser


def _format_report(summary: DriftSummary, warn_threshold_ms: float) -> str:
    """Format a human-readable benchmark report."""
    lines = [
        "Race-Start Wakeup Jitter Benchmark",
        f"  Samples:        {summary.count}",
        f"  Min drift:      {summary.min_ms:.3f} ms",
        f"  p50 drift:      {summary.p50_ms:.3f} ms",
        f"  p95 drift:      {summary.p95_ms:.3f} ms",
        f"  p99 drift:      {summary.p99_ms:.3f} ms",
        f"  Max drift:      {summary.max_ms:.3f} ms",
        f"  Mean drift:     {summary.mean_ms:.3f} ms",
        f"  Over {warn_threshold_ms:.3f} ms: {summary.over_threshold_count}",
    ]
    return "\n".join(lines) + "\n"


def main(
    argv: Sequence[str] | None = None,
    *,
    prog: str | None = None,
) -> int:
    """Run the race-start jitter benchmark CLI."""
    args = _build_parser(prog=prog).parse_args(argv)
    config = BenchmarkConfig(
        iterations=args.iterations,
        stage_time_sec=args.stage_time_sec,
        random_stage_delay_ms=args.random_stage_delay_ms,
        ws_subscribers=args.ws_subscribers,
        ws_rate_hz=args.ws_rate_hz,
        signal_rate_hz=args.signal_rate_hz,
        signal_nodes=args.signal_nodes,
        warn_threshold_ms=args.warn_threshold_ms,
    )
    summary = asyncio.run(run_benchmark(config))

    if args.json:
        sys.stdout.write(json.dumps(asdict(summary), indent=2) + "\n")
    else:
        sys.stdout.write(_format_report(summary, args.warn_threshold_ms))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
