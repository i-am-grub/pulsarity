from typing import NamedTuple
from pulsarity.api.ruleset import CombinedMetrics
import pytest
from pulsarity._core.timing_interface.timer_manager import FullLapData
from pulsarity._core.race import metrics


class MockData(NamedTuple):
    lap_data: list[FullLapData]
    normal_metrics: CombinedMetrics
    holeshot_metrics: CombinedMetrics


@pytest.fixture()
def mock_data() -> MockData:
    timestamps = [50, 150, 300, 400, 600, 800, 1000]
    lap_data = [FullLapData(x, 0, "", 0) for x in timestamps]

    normal_metrics = CombinedMetrics(
        total_laps=7,
        total_time_ms=1000,
        average_lap_time_ms=1000 // 7,
        fastest_time_ms=50,
        fastest_consec_base=3,
        fastest_consec_time_ms=300,
    )
    holeshot_metrics = CombinedMetrics(
        total_laps=6,
        total_time_ms=950,
        average_lap_time_ms=950 // 6,
        fastest_time_ms=100,
        fastest_consec_base=3,
        fastest_consec_time_ms=350,
    )

    return MockData(lap_data, normal_metrics, holeshot_metrics)


def test_calculate_num_laps(mock_data: MockData):
    num_laps = metrics.calculate_num_laps(mock_data.lap_data, False)
    assert num_laps == mock_data.normal_metrics.total_laps


def test_calculate_num_laps_holeshot(mock_data: MockData):
    num_laps = metrics.calculate_num_laps(mock_data.lap_data, True)
    assert num_laps == mock_data.holeshot_metrics.total_laps


def test_calculate_total_time(mock_data: MockData):
    total_time = metrics.calculate_total_time_ms(mock_data.lap_data, False)
    assert total_time == mock_data.normal_metrics.total_time_ms


def test_calculate_total_time_holeshot(mock_data: MockData):
    metrics.calculate_total_time_ms(mock_data.lap_data, True)


def test_average_lap_time(mock_data: MockData):
    average_time = metrics.calculate_average_lap_time_ms(mock_data.lap_data, False)
    assert average_time == mock_data.normal_metrics.average_lap_time_ms


def test_average_lap_time_holeshot(mock_data: MockData):
    average_time = metrics.calculate_average_lap_time_ms(mock_data.lap_data, True)
    assert average_time == mock_data.holeshot_metrics.average_lap_time_ms


def test_fastest_time(mock_data: MockData):
    fastest = metrics.calculate_fastest_time_ms(mock_data.lap_data, False)
    assert fastest == mock_data.normal_metrics.fastest_time_ms


def test_fastest_time_holeshot(mock_data: MockData):
    fastest = metrics.calculate_fastest_time_ms(mock_data.lap_data, True)
    assert fastest == mock_data.holeshot_metrics.fastest_time_ms


def test_calculate_combined_metrics(mock_data: MockData):
    consec = metrics.calculate_combined_metrics(mock_data.lap_data, False, 3)
    assert consec == mock_data.normal_metrics


def test_calculate_combined_metrics_holeshot(mock_data: MockData):
    consec = metrics.calculate_combined_metrics(mock_data.lap_data, True, 3)
    assert consec == mock_data.holeshot_metrics
