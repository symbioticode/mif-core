# Changelog

## 0.3.3 — 2026-12-28

Documents and examples only.

### Changed
- The handoff stream is validated by DQF, not cleaned.
- Since mif-dal 0.4.0, `assembly_hash` depends only on the values.
- Examples cite mif-dal 0.4.0 and mif-dqf 3.0.0.

## 0.3.2 — 2026-12-25

Documentation and examples only; no test or certification criterion changes.

### Changed
- README: installation and quick-start strategy/metric examples, a Terms table,
  absolute documentation links, and version wording without a fixed contract
  version in headings.
- `examples/certify_metric.py`: `mean-return` now computes the mean simple
  return instead of the mean close.
- CLI metric demo renamed `demo-mean` to `demo-mean-price` to say what it
  computes.
- CI executes the fenced Python blocks extracted from the README and both
  files in `examples/`.

## 0.3.1 — 2026-12-25

### Fixed
- **DQF report isolation**: strategies, metrics and external catalogue tests
  receive a deep copy of the DQF report; rewriting it (including `mode` through
  its underlying `manifest`) can no longer change CORE's handoff decision.
- **First-call cheating**: causality now compares the signals used by CORE to
  compute returns with the signals returned by the strategy during the test;
  different signals fail causality. A strategy that reads the future only on
  the first call can no longer obtain `PASS`.
- **Retained signal arrays**: signals are copied into a private read-only array
  and read-only exposures/returns are returned by `strategy_returns`; a
  strategy that keeps and later rewrites the array it returned can no longer
  change the figures CORE evaluates.
- Added `tests/test_state_and_figures.py` (stateful strategies and hand-computed
  figure checks); 5 of its tests failed on 0.3.0.

### Known issues
- **Metric certification checks form only**: `MetricCertifier` verifies output
  shape, finiteness, warm-up and determinism, not what the metric computes. An
  inverted sign, a factor-100 error, an always-zero metric, noise or an
  indicator that reads tomorrow all obtain `PASS`. A metric `PASS` does not
  say the metric measures what it claims to measure. Metric calibration is not
  implemented in 0.3.1.

## 0.3.0 — 2026-12-24

### Breaking changes
- `StrategyAdapter.backtest()` removed. CORE computes returns once per
  certification from `calculate_signals()` and handoff closes via
  `core.testing.returns.strategy_returns` (signal at close `t` gives exposure
  from `t` to `t+1`; `1` long, `0` flat, `-1` short; optional linear
  `cost_bps`, default `0.0`, reported as `brut`).
- Signals are strictly one-dimensional, aligned with the handoff index and
  finite after leading-NaN warm-up; DataFrames, dicts, strings, length/index
  mismatches, all-NaN and post-warm-up NaN/inf are refused.
- `T_WALK_FORWARD_001` renamed **Rolling consistency**: exposed-bar rates, linear
  time, top 10 worst windows, total window count and separately counted
  insufficient windows; all insufficient → `NOT_EVALUABLE`.
- `T_LOOKAHEAD_001` uses causality controls (determinism, prefix stability,
  future perturbation, data sensitivity); frozen/always-invested/calendar
  strategies are `NOT_EVALUABLE`, not `FAIL`.
- `TestResult` schema version 2: `PASS`, `FAIL` or `NOT_EVALUABLE`; `passed`
  true only for `PASS`. Report status precedence `FAIL` > `NOT_EVALUABLE` >
  `PASS`; CLI returns 0 only for `PASS`.
- Tier S requires all selected tests `PASS`, all five non-handoff catalogue tests
  selected, `coverage=FULL` and `dqf_status=PASS`; `T_HANDOFF_001` is excluded
  from the ratio and fails on missing mode, `DIAGNOSTIC` or `DEGRADED`;
  `PARTIAL`/`WARNING` caps at A; only `T_HANDOFF_001` gives C.
- DAL handoff stream must be a pandas DataFrame with DatetimeIndex and OHLC
  columns; other inputs are refused.
- `MetricMetadata.warmup` optional; leading NaN allowed for series/signals and
  counted; declared warm-up exceeded, all-NaN or post-warm-up NaN/inf fails;
  metrics are called twice and non-deterministic output fails.
- **Isolation**: every call to a strategy, metric or external catalogue test
  receives a deep copy of the handoff stream; mutations cannot change the
  caller stream or the closes used by CORE for returns.
- **Tier C**: `T_LOOKAHEAD_001` in `FAIL` forces tier C regardless of the
  pass ratio (same rule slot as `T_HANDOFF_001`); `NOT_EVALUABLE` remains tier A
  at best.
- Provenance: validity_domain includes `core_version`, `dal_version`,
  `dqf_version`, `dqf_mode`, `mif_uid`, `dqf_mpi`, `aqi`, policy, metadata and
  SHA-256 fingerprints of signals and returns (little-endian float64).
- Dependency `mif-dal>=0.3.0,<1.0.0`; explicit `numpy>=1.24,<2` and
  `pandas>=2.0,<3` bounds; version `0.3.0`.

### Migration from 0.2.0
1. Remove `backtest()` from strategies; return only `calculate_signals`.
2. Return a 1-D Series/array aligned with `handoff.stream.index`; keep only
   leading NaN as warm-up and make the rest finite.
3. Update report/test consumers: a test is `passed` only when `status == "PASS"`;
   handle `NOT_EVALUABLE` (tier A at best / S forbidden).
4. Pass a real `DALHandoff` with a DataFrame DatetimeIndex stream from
   `mif-dal` 0.3.0 / DQF 2.1.0; do not rely on strategy-declared returns.
5. For metrics, output must be deterministic and match `output_kind`; declare
   `MetricMetadata.warmup` when relying on leading NaN.

### Included
- PR #5 already in base: clearer `StrategyMetadata.frequency` error message
  (kept intact).
- `scripts/coldstart_smoke.py`, wheel-only cold-start gate in the Release
  workflow, and CI version read from `pyproject.toml`.
- `scripts/adversarial_core_check.py` (only C3, L1 and K1 adapted to 0.3.0;
  justification comments in the file).

### Known issues
- A strategy mixing frozen future signals and live signals can still pass
  causality; black-box limitation, tracked by
  `test_known_issue_mixed_frozen_and_live_signals`.
- Tier S is not proof of profitability: 36–41% of 300 trendless 730-day
  strategies met the current 50% positive-bar threshold; thresholds unchanged in
  0.3.0.
- `assembly_hash` remains Parquet/pyarrow-dependent in DAL.

## 0.2.0 — 2026-08-26
- Standardized public validation errors: invalid field types raise `TypeError`,
  invalid values `ValueError`.
- Added positive/zero/negative observation counts to stability diagnostics.
- Confirmed naming: repository/CLI `mif-core`, PyPI `mif-foundation`, import
  `core`.

## 0.1.0
- Initial contracts, registries, offline tests, DAL boundary, metric
  certification, JSON reports and CLI demos.
