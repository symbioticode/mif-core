"""Minimal offline example of a caller-owned strategy."""

from types import SimpleNamespace

import pandas as pd

from core import Certifier, StrategyAdapter, StrategyMetadata, default_catalog


class ExampleStrategy(StrategyAdapter):
    metadata = StrategyMetadata(
        name="example-strategy",
        frequency="medium",
        optimal_timeframe="1D",
        min_trades_per_year=20,
        typical_holding_days=5,
        asset_classes=("synthetic",),
    )

    def calculate_signals(self, handoff):
        close = handoff.stream["close"]
        return (close.diff().fillna(0) > 0).astype(int).to_numpy()


index = pd.date_range("2024-01-01", periods=60, freq="D", tz="UTC")
close = [100.0 + i + (0.4 if i % 3 else -0.2) for i in range(60)]
stream = pd.DataFrame(
    {
        "open": close,
        "high": [x + 1 for x in close],
        "low": [x - 1 for x in close],
        "close": close,
        "volume": [10.0] * 60,
    },
    index=index,
)
handoff = SimpleNamespace(
    stream=stream,
    asset_id="DEMO",
    calendar="CRYPTO_247",
    assembly_hash="a" * 64,
    handoff_timestamp=object(),
    dal_version="0.3.0",
    source_manifest=({"source": "synthetic"},),
    coverage="FULL",
    dqf_status="PASS",
    dqf_mpi=100.0,
    dqf_version="2.1.0",
    dqf_report=SimpleNamespace(mode="CERTIFICATION"),
    aqi=100.0,
)

report = Certifier(default_catalog()).certify(
    ExampleStrategy(),
    handoff,
    [
        "T_HANDOFF_001",
        "T_SIGNAL_SHAPE_001",
        "T_RETURN_INTEGRITY_001",
        "T_STABILITY_001",
        "T_WALK_FORWARD_001",
        "T_LOOKAHEAD_001",
    ],
)
print(report.to_dict())
