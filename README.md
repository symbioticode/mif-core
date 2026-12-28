# mif-core

[![CI](https://github.com/symbioticode/mif-core/actions/workflows/ci.yml/badge.svg)](https://github.com/symbioticode/mif-core/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/mif-foundation)](https://pypi.org/project/mif-foundation/)
[![Python versions](https://img.shields.io/pypi/pyversions/mif-foundation)](https://pypi.org/project/mif-foundation/)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](https://github.com/symbioticode/mif-core/blob/main/LICENSE)

The metric and strategy qualification layer of the Metric Integrity Framework.

```text
mif-dqf  → certifies data quality
mif-dal  → assembles and hands off certified data
mif-core → qualifies metrics and strategies
```

| Layer | Repository | PyPI distribution | Python import | Responsibility |
|---|---|---|---|---|
| MIF-DQF | [`symbioticode/mif-dqf`](https://github.com/symbioticode/mif-dqf) | [`mif-dqf`](https://pypi.org/project/mif-dqf/) | `dqf` | Certify the physical and structural quality of market data. |
| MIF-DAL | [`symbioticode/mif-dal`](https://github.com/symbioticode/mif-dal) | [`mif-dal`](https://pypi.org/project/mif-dal/) | `dal` | Assemble reproducible streams and produce certified handoffs. |
| MIF Core | [`symbioticode/mif-core`](https://github.com/symbioticode/mif-core) | [`mif-foundation`](https://pypi.org/project/mif-foundation/) | `core` | Qualify metrics and strategies against explicit offline tests. |

## Install

```bash
python -m pip install mif-foundation
```

Python 3.11 or 3.12 is required.

## Quick start

```bash
mif-core demo
```

The following complete strategy example can be copied as is:

```python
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
    dal_version="0.4.0",
    source_manifest=({"source": "synthetic"},),
    coverage="FULL",
    dqf_status="PASS",
    dqf_mpi=100.0,
    dqf_version="3.0.0",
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
print(f"Strategy: {report.strategy_name}")
print(f"Status: {report.status}")
print(f"Tier: {report.tier}")
```

The following complete metric example can be copied as is:

```python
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
    dal_version="0.4.0",
    source_manifest=({"source": "synthetic"},),
    coverage="FULL",
    dqf_status="PASS",
    dqf_mpi=100.0,
    dqf_version="3.0.0",
    dqf_report=SimpleNamespace(mode="CERTIFICATION"),
    aqi=100.0,
)

metric = MeanReturn()
print(f"mean-return: {metric.calculate(handoff):.5f}")
print(f"Status: {MetricCertifier().certify(metric, handoff)['status']}")
```

The handoff used by these examples is synthetic; in real use it comes from [`mif-dal`](https://github.com/symbioticode/mif-dal).

## Contract

Introduced in 0.3.0; 0.3.1 closes state-based bypasses without changing the interface.

- **Signals**: `StrategyAdapter.calculate_signals(handoff)` returns a
  one-dimensional, finite series aligned with the handoff index; leading `NaN`
  values are the warm-up period (exposure zero). DataFrames, dicts, strings,
  misaligned indices, wrong lengths, all-NaN and non-finite values after warm-up
  are refused.
- **Returns**: `backtest()` is removed from `StrategyAdapter`; an old
  `backtest()` method on a strategy is never called. CORE computes returns once
  per certification from signals and closes (`1` invested, `0` flat, `-1` short;
  signal at close `t` gives exposure from `t` to `t+1`, with optional linear
  `CriteriaPolicy.cost_bps`, default `0.0`, reported as `brut` when zero).
- **Causality**: `T_LOOKAHEAD_001` checks determinism, past stability under
  cuts and future perturbations, and data sensitivity. A frozen/always-invested/
  pure-calendar strategy is `NOT_EVALUABLE` (tier S forbidden, not `FAIL`).
- **Verdicts**: test results carry `schema_version: 2` and status `PASS`,
  `FAIL` or `NOT_EVALUABLE`; `passed` is true only for `PASS`. Report status is
  `FAIL` if any selected test fails, otherwise `NOT_EVALUABLE` if any test is
  not evaluable, otherwise `PASS`. The CLI returns 0 only for `PASS`.
- **Tier S**: all selected tests `PASS`, all five non-handoff catalogue tests
  selected, `coverage=FULL` and `dqf_status=PASS`; `T_HANDOFF_001` does not
  count in the ratio and fails on `DIAGNOSTIC`/missing mode or `DEGRADED`;
  `PARTIAL`/`WARNING` caps at A. A failed exposed-only test, `NOT_EVALUABLE`, or
  selecting only `T_HANDOFF_001` forbids S. `T_LOOKAHEAD_001` in `FAIL` forces
  tier C regardless of the ratio.
- **Isolation**: strategies, metrics and external catalogue tests receive a
  deep copy of the handoff stream; they cannot mutate the caller stream or the
  closes CORE uses for returns.
- **Provenance**: reports include CORE/DAL/DQF versions, DQF mode, MIF UID,
  MPI, AQI, full policy, strategy metadata and SHA-256 fingerprints of signals
  and returns (little-endian float64).
- **Metrics**: the metric is called twice; different outputs are `FAIL`.
  Leading `NaN` in series/signals is allowed warm-up and counted;
  `MetricMetadata.warmup` caps it explicitly; any NaN or all-NaN fails.
- **Metric limitation**: `MetricCertifier` checks only the **form** of the
  output, not what it measures. An inverted sign, a factor-100 error, an
  always-zero metric, noise or an indicator that reads tomorrow all obtain
  `PASS`; this `PASS` does not say that the metric measures what it claims.
  Metric calibration is not implemented.

## Terms

| Term | Meaning |
|---|---|
| handoff | Immutable `DALHandoff` emitted by MIF-DAL: OHLCV stream as validated by DQF, not cleaned, `assembly_hash`, `source_manifest`, DQF report, MPI, AQI and timestamp. |
| tier | CORE summary grade S/A/B/C derived from selected test statuses, coverage and DQF status; it never hides individual results. |
| MPI | MIF Purity Index, 0–100: DQF-layer intervention cost; 100 means zero intervention. |
| AQI | Assembly Quality Index, 0–100: DAL-layer intervention cost, distinct from MPI; 100 means EXCELLENT. |
| DQF mode | `CERTIFICATION` is strict and deterministic with a declared calendar; `DIAGNOSTIC` is advisory/flexible and is not eligible for MIF certification. |
| `cost_bps` | Optional linear transaction cost in basis points per unit turnover in CORE's return calculation; default `0.0`, reported as `brut` when zero. |
| warm-up | Leading `NaN` values in a series or signal, allowed and counted; `MetricMetadata.warmup` caps them; NaN after warm-up or all-NaN fails. |

## Included catalogue

`T_HANDOFF_001`, `T_SIGNAL_SHAPE_001`, `T_STABILITY_001`,
`T_RETURN_INTEGRITY_001`, `T_WALK_FORWARD_001` (now **Rolling consistency**,
exposed bars only, linear-time, at most 10 worst windows), and
`T_LOOKAHEAD_001` (Causality).

**Tier S is not a proof of profitability or absence of chance.** On 300 series
of 730 days without trend, the current 50% positive-bar threshold was reached
by 36–41% of tested strategies. Thresholds are unchanged since 0.3.0; any revision
requires a separate human decision.

## Development

```bash
python -m pip install -e '.[dev]'
python -m pytest --cov=core --cov-report=term-missing --cov-fail-under=90
python -m ruff check core tests examples
python -m ruff format --check core tests examples
python -m mypy core tests examples
python -m build
```

The published distribution is named `mif-foundation`; import package `core` and
CLI `mif-core`. Supports Python 3.11 and 3.12 and depends on `mif-dal>=0.3.0`,
`numpy>=1.24,<2` and `pandas>=2.0,<3`.

```bash
mif-core catalog
mif-core --version
mif-core demo
mif-core metric-demo
```

See [docs/API.md](https://github.com/symbioticode/mif-core/blob/main/docs/API.md), [docs/ARCHITECTURE.md](https://github.com/symbioticode/mif-core/blob/main/docs/ARCHITECTURE.md), [docs/PUBLISHING.md](https://github.com/symbioticode/mif-core/blob/main/docs/PUBLISHING.md) and [docs/PROVENANCE.md](https://github.com/symbioticode/mif-core/blob/main/docs/PROVENANCE.md).
