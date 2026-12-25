# mif-core

[![CI](https://github.com/symbioticode/mif-core/actions/workflows/ci.yml/badge.svg)](https://github.com/symbioticode/mif-core/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/mif-foundation)](https://pypi.org/project/mif-foundation/)
[![Python versions](https://img.shields.io/pypi/pyversions/mif-foundation)](https://pypi.org/project/mif-foundation/)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)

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

See [`docs/API.md`](docs/API.md), [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md),
[`docs/PUBLISHING.md`](docs/PUBLISHING.md) and
[`docs/PROVENANCE.md`](docs/PROVENANCE.md).
