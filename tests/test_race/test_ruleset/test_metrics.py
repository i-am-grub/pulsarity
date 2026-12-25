"""Parameterized 100%-coverage tests for pure race metric calculations."""

from typing import TYPE_CHECKING

import pytest
from pulsarity._core.race import metrics
from pulsarity._core.race.metrics import CombinedMetrics, ConsecutiveMetric
from pulsarity._core.timing_interface.timer_manager import FullLapData

if TYPE_CHECKING:
    from collections.abc import Sequence


def _laps(timestamps: Sequence[int]) -> list[FullLapData]:
    """Build primary-timer FullLapData instances from millisecond timestamps."""
    return [FullLapData(ms, 0, "timer", 0) for ms in timestamps]


_SAMPLE = (50, 150, 300, 400, 600, 800, 1000)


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
    """Verify completed lap count across empty, single, and multi-lap inputs."""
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
    """Verify total race time with and without holeshot offset."""
    assert metrics.calculate_total_time_ms(_laps(timestamps), holeshot) == expected


@pytest.mark.parametrize(
    ("timestamps", "holeshot", "expected"),
    [
        pytest.param((), False, None, id="empty-no-holeshot"),
        pytest.param((), True, None, id="empty-holeshot"),
        pytest.param((0,), False, None, id="zero-total-time"),
        pytest.param((50,), True, None, id="holeshot-only-no-completed-laps"),
        pytest.param((50,), False, 50, id="single-lap"),
        pytest.param(_SAMPLE, False, 1000 // 7, id="multi-no-holeshot"),
        pytest.param(_SAMPLE, True, 950 // 6, id="multi-holeshot"),
    ],
)
def test_calculate_average_lap_time_ms(
    timestamps: Sequence[int], holeshot: bool, expected: int | None
) -> None:
    """Verify integer-division average lap time and None edge cases."""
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
        pytest.param(_SAMPLE, False, 50, id="multi-no-holeshot"),
        pytest.param(_SAMPLE, True, 100, id="multi-holeshot"),
    ],
)
def test_calculate_fastest_time_ms(
    timestamps: Sequence[int], holeshot: bool, expected: int | None
) -> None:
    """Verify fastest individual lap time calculation."""
    assert metrics.calculate_fastest_time_ms(_laps(timestamps), holeshot) == expected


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
            _SAMPLE,
            False,
            3,
            ConsecutiveMetric(3, 300),
            id="multi-no-holeshot",
        ),
        pytest.param(
            _SAMPLE,
            True,
            3,
            ConsecutiveMetric(3, 350),
            id="multi-holeshot",
        ),
    ],
)
def test_calculate_fastest_consecutive_metric(
    timestamps: Sequence[int],
    holeshot: bool,
    consec_laps: int,
    expected: ConsecutiveMetric | None,
) -> None:
    """Verify fastest consecutive lap window calculation."""
    assert (
        metrics.calculate_fastest_consecutive_metric(
            _laps(timestamps), holeshot, consec_laps
        )
        == expected
    )


@pytest.mark.parametrize(
    ("timestamps", "holeshot", "consec_laps", "expected"),
    [
        pytest.param((), False, 3, None, id="empty-no-holeshot"),
        pytest.param((), True, 3, None, id="empty-holeshot"),
        pytest.param((50,), True, 3, None, id="holeshot-only"),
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
            _SAMPLE,
            False,
            3,
            CombinedMetrics(
                total_laps=7,
                total_time_ms=1000,
                average_lap_time_ms=1000 // 7,
                fastest_time_ms=50,
                fastest_consec_base=3,
                fastest_consec_time_ms=300,
            ),
            id="multi-no-holeshot",
        ),
        pytest.param(
            _SAMPLE,
            True,
            3,
            CombinedMetrics(
                total_laps=6,
                total_time_ms=950,
                average_lap_time_ms=950 // 6,
                fastest_time_ms=100,
                fastest_consec_base=3,
                fastest_consec_time_ms=350,
            ),
            id="multi-holeshot",
        ),
    ],
)
def test_calculate_combined_metrics(
    timestamps: Sequence[int],
    holeshot: bool,
    consec_laps: int,
    expected: CombinedMetrics | None,
) -> None:
    """Verify combined metrics calculation across all boundary conditions."""
    assert (
        metrics.calculate_combined_metrics(_laps(timestamps), holeshot, consec_laps)
        == expected
    )
