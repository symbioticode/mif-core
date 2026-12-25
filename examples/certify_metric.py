"""Minimal offline example of metric output certification."""

from types import SimpleNamespace

import pandas as pd

from core import MetricAdapter, MetricCertifier, MetricMetadata


class MeanReturn(MetricAdapter):
    metadata = MetricMetadata("mean-return", "performance", "scalar")

    def calculate(self, handoff):
        close = handoff.stream["close"]
        return float(close.pct_change().dropna().mean())


index = pd.date_range("2024-01-01", periods=60, freq="D", tz="UTC")
close = [100.0 + i * 0.1 for i in range(60)]
handoff = SimpleNamespace(
    stream=pd.DataFrame(
        {
            "open": close,
            "high": [x + 1 for x in close],
            "low": [x - 1 for x in close],
            "close": close,
            "volume": [10.0] * 60,
        },
        index=index,
    ),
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

metric = MeanReturn()
print(f"mean-return: {metric.calculate(handoff):.5f}")
print(MetricCertifier().certify(metric, handoff))
