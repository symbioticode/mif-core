import pytest

from core import StrategyMetadata


def test_invalid_frequency_names_value_and_allowed_set():
    with pytest.raises(ValueError, match=r"high, medium, low \(got 'intraday'\)"):
        StrategyMetadata(
            name="s",
            frequency="intraday",
            optimal_timeframe="1h",
            min_trades_per_year=10,
            typical_holding_days=1,
        )
