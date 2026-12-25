"""Cold-start check for the built mif-foundation wheel. Usage: python coldstart_smoke.py <version>."""
from __future__ import annotations

import sys
from types import SimpleNamespace

import pandas as pd

import core
from core import (
    Certifier,
    StrategyAdapter,
    StrategyMetadata,
    default_catalog,
)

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


class SmokeStrategy(StrategyAdapter):
    metadata = StrategyMetadata("smoke", "medium", "1D", 20, 5, ("synthetic",))

    def calculate_signals(self, h):
        c = h.stream["close"]
        return (c.diff().fillna(0) > 0).astype(int).to_numpy()


# Contract check first: on 0.2.0 this fails on the abstract backtest contract,
# not on the version number.
report = Certifier(default_catalog()).certify(
    SmokeStrategy(), handoff, list(default_catalog().as_dict())
)
assert report.status == "PASS", report.status
assert report.tier == "S", report.tier
assert core.__version__ == sys.argv[1], (core.__version__, sys.argv[1])
print("COLDSTART OK", core.__version__, report.status, report.tier)
