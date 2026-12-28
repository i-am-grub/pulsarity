"""Parameterized tests for pure race metric calculations."""

from typing import TYPE_CHECKING

import pytest
from pulsarity._core.race import metrics
from pulsarity._core.race.metrics import CombinedMetrics, ConsecutiveMetric
from pulsarity._core.timing_interface.timer_interface import FullLapData

if TYPE_CHECKING:
    from collections.abc import Sequence


def _laps(timestamps: Sequence[int]) -> list[FullLapData]:
    """Build primary-timer FullLapData instances from millisecond timestamps."""
    return [
        FullLapData(millis=ms, node_index=0, timer_identifier="timer", timer_index=0)
        for ms in timestamps
    ]


_SAMPLE = (50, 150, 300, 400, 600, 800, 1000)
# Fastest lap (40ms) and fastest 3-lap window (150ms) occur in the middle
_MIDDLE_FAST = (500, 1000, 1050, 1090, 1150, 2000)
# Fastest lap (30ms) and fastest 3-lap window (120ms) occur at the end
_END_FAST = (500, 1000, 1500, 1550, 1590, 1620)


@pytest.mark.parametrize(
    ("timestamps", "holeshot", "expected"),
    [
        pytest.param((), False, 0, id="empty-no-holeshot"),
        pytest.param((), True, 0, id="empty-holeshot"),
        pytest.param((50,), False, 1, id="single-no-holeshot"),
        pytest.param((50,), True, 0, id="single-holeshot"),
        pytest.param(_SAMPLE, False, 7, id="multi-no-holeshot"),
        pytest.param(_SAMPLE, True, 6, id="multi-holeshot"),
    ],
)
def test_calculate_num_laps(
    timestamps: Sequence[int], holeshot: bool, expected: int
) -> None:
    """Completed lap count handles empty, single, and multi-lap inputs."""
    assert metrics.calculate_num_laps(_laps(timestamps), holeshot) == expected


@pytest.mark.parametrize(
    ("timestamps", "holeshot", "expected"),
    [
        pytest.param((), False, 0, id="empty-no-holeshot"),
        pytest.param((), True, 0, id="empty-holeshot"),
        pytest.param((50,), False, 50, id="single-no-holeshot"),
        pytest.param((50,), True, 0, id="single-holeshot"),
        pytest.param(_SAMPLE, False, 1000, id="multi-no-holeshot"),
        pytest.param(_SAMPLE, True, 950, id="multi-holeshot"),
    ],
)
def test_calculate_total_time_ms(
    timestamps: Sequence[int], holeshot: bool, expected: int
) -> None:
    """Total race time accounts for optional holeshot offset."""
    assert metrics.calculate_total_time_ms(_laps(timestamps), holeshot) == expected


@pytest.mark.parametrize(
    ("timestamps", "holeshot", "expected"),
    [
        pytest.param((), False, None, id="empty-no-holeshot"),
        pytest.param((), True, None, id="empty-holeshot"),
        pytest.param((50,), True, None, id="holeshot-only-no-completed-laps"),
        pytest.param((0,), False, 0, id="zero-total-time-single-lap"),
        pytest.param((50, 50), True, 0, id="duplicate-timestamp-zero-diff"),
        pytest.param((50,), False, 50, id="single-lap"),
        pytest.param(_SAMPLE, False, 1000 // 7, id="multi-no-holeshot"),
        pytest.param(_SAMPLE, True, 950 // 6, id="multi-holeshot"),
    ],
)
def test_calculate_average_lap_time_ms(
    timestamps: Sequence[int], holeshot: bool, expected: int | None
) -> None:
    """Integer-division average lap time returns 0 for 0ms laps and None if no laps."""
    assert (
        metrics.calculate_average_lap_time_ms(_laps(timestamps), holeshot) == expected
    )


@pytest.mark.parametrize(
    ("timestamps", "holeshot", "expected"),
    [
        pytest.param((), False, None, id="empty-no-holeshot"),
        pytest.param((), True, None, id="empty-holeshot"),
        pytest.param((50,), True, None, id="holeshot-only"),
        pytest.param((50,), False, 50, id="single-lap"),
        pytest.param((50, 50), True, 0, id="duplicate-timestamp-zero-diff"),
        pytest.param(_SAMPLE, False, 50, id="fastest-at-start-no-holeshot"),
        pytest.param(_SAMPLE, True, 100, id="fastest-at-start-holeshot"),
        pytest.param(_MIDDLE_FAST, False, 40, id="fastest-in-middle"),
        pytest.param(_END_FAST, True, 30, id="fastest-at-end"),
    ],
)
def test_calculate_fastest_time_ms(
    timestamps: Sequence[int], holeshot: bool, expected: int | None
) -> None:
    """Fastest individual lap time works on single-pass iterables at any position."""
    lap_gen = (lap for lap in _laps(timestamps))
    assert metrics.calculate_fastest_time_ms(lap_gen, holeshot) == expected


@pytest.mark.parametrize(
    ("timestamps", "holeshot", "consec_laps", "expected"),
    [
        pytest.param((), False, 3, None, id="empty"),
        pytest.param((50,), True, 3, None, id="holeshot-only"),
        pytest.param(
            (50, 150),
            False,
            3,
            ConsecutiveMetric(2, 150),
            id="fewer-laps-than-window",
        ),
        pytest.param(
            (50, 150, 300),
            False,
            3,
            ConsecutiveMetric(3, 300),
            id="exact-window-no-holeshot",
        ),
        pytest.param(
            (50, 150, 300, 400),
            True,
            3,
            ConsecutiveMetric(3, 350),
            id="exact-window-holeshot",
        ),
        pytest.param(
            _MIDDLE_FAST,
            False,
            1,
            ConsecutiveMetric(1, 40),
            id="single-lap-window",
        ),
        pytest.param(
            _SAMPLE,
            False,
            3,
            ConsecutiveMetric(3, 300),
            id="fastest-window-at-start-no-holeshot",
        ),
        pytest.param(
            _SAMPLE,
            True,
            3,
            ConsecutiveMetric(3, 350),
            id="fastest-window-at-start-holeshot",
        ),
        pytest.param(
            _MIDDLE_FAST,
            False,
            3,
            ConsecutiveMetric(3, 150),
            id="fastest-window-in-middle",
        ),
        pytest.param(
            _END_FAST,
            True,
            3,
            ConsecutiveMetric(3, 120),
            id="fastest-window-at-end",
        ),
    ],
)
def test_calculate_fastest_consecutive_metric(
    timestamps: Sequence[int],
    holeshot: bool,
    consec_laps: int,
    expected: ConsecutiveMetric | None,
) -> None:
    """Fastest consecutive lap window finds the minimum stretch on any iterable."""
    lap_gen = (lap for lap in _laps(timestamps))
    assert (
        metrics.calculate_fastest_consecutive_metric(lap_gen, holeshot, consec_laps)
        == expected
    )


@pytest.mark.parametrize(
    ("timestamps", "holeshot", "consec_laps", "expected"),
    [
        pytest.param((), False, 3, None, id="empty-no-holeshot"),
        pytest.param((), True, 3, None, id="empty-holeshot"),
        pytest.param((50,), True, 3, None, id="holeshot-only"),
        pytest.param(
            (0,),
            False,
            3,
            CombinedMetrics(
                total_laps=1,
                total_time_ms=0,
                average_lap_time_ms=0,
                fastest_time_ms=0,
                fastest_consec_base=1,
                fastest_consec_time_ms=0,
            ),
            id="zero-timestamp-single-lap",
        ),
        pytest.param(
            (50,),
            False,
            3,
            CombinedMetrics(
                total_laps=1,
                total_time_ms=50,
                average_lap_time_ms=50,
                fastest_time_ms=50,
                fastest_consec_base=1,
                fastest_consec_time_ms=50,
            ),
            id="single-lap",
        ),
        pytest.param(
            (100, 250),
            False,
            3,
            CombinedMetrics(
                total_laps=2,
                total_time_ms=250,
                average_lap_time_ms=125,
                fastest_time_ms=100,
                fastest_consec_base=2,
                fastest_consec_time_ms=250,
            ),
            id="consec-capped-by-lap-count",
        ),
        pytest.param(
            _MIDDLE_FAST,
            False,
            3,
            CombinedMetrics(
                total_laps=6,
                total_time_ms=2000,
                average_lap_time_ms=2000 // 6,
                fastest_time_ms=40,
                fastest_consec_base=3,
                fastest_consec_time_ms=150,
            ),
            id="fastest-window-in-middle",
        ),
        pytest.param(
            _END_FAST,
            True,
            3,
            CombinedMetrics(
                total_laps=5,
                total_time_ms=1120,
                average_lap_time_ms=1120 // 5,
                fastest_time_ms=30,
                fastest_consec_base=3,
                fastest_consec_time_ms=120,
            ),
            id="fastest-window-at-end-holeshot",
        ),
    ],
)
def test_calculate_combined_metrics(
    timestamps: Sequence[int],
    holeshot: bool,
    consec_laps: int,
    expected: CombinedMetrics | None,
) -> None:
    """Combined metrics match individual metric contracts across boundary cases."""
    lap_gen = (lap for lap in _laps(timestamps))
    assert (
        metrics.calculate_combined_metrics(lap_gen, holeshot, consec_laps) == expected
    )
