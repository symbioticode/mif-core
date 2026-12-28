# mif-core architecture

This implementation follows the v5 design with explicit offline contracts.

1. `StrategyMetadata` describes the strategy explicitly.
2. `StrategyAdapter` exposes only `calculate_signals`; `backtest()` is removed
   and an old method is never called.
3. `MetricAdapter` is the separate metric/indicator boundary.
4. `MetricCertifier` validates output shape/finiteness, warm-up, repeatability
   (two calls), and validity domain.
5. `StrategyRegistry` and `MetricRegistry` provide explicit name lookup.
6. `TestCatalog` stores atomic, independently selectable tests and the policy.
7. `Certifier` computes signals and returns once, executes only selected tests,
   and normalizes each result to schema 2.
8. `CertificationReport` records status, validity domain and tier.

The input boundary is one certified `DALHandoff` from `mif-dal`; its stream must
be a DataFrame with a DatetimeIndex and OHLC columns. CORE does not fetch or
repair data or replace a DQF decision.

## Shipped offline catalogue

- `T_HANDOFF_001`: DAL boundary, C-4 mode/coverage gate; excluded from tier ratio.
- `T_SIGNAL_SHAPE_001`: one-dimensional aligned finite signals (leading NaN
  warm-up allowed), max absolute exposure.
- `T_RETURN_INTEGRITY_001`: finite CORE-calculated returns.
- `T_STABILITY_001`: positive-return rate on exposed bars only; no exposed bars
  → `NOT_EVALUABLE`; details include total return, worst drawdown, exposed
  count and cost (`brut` when `cost_bps=0`).
- `T_WALK_FORWARD_001`, **Rolling consistency**: exposed-bar positive rate over
  rolling windows; linear time via prefix sums; insufficient windows counted
  separately; all insufficient → `NOT_EVALUABLE`; at most 10 worst windows plus
  total count in details.
- `T_LOOKAHEAD_001`, **Causality**: deterministic signals, stable past under
  cuts and future price perturbations, data sensitivity. Frozen, always
  invested or pure-calendar strategies are `NOT_EVALUABLE` (never `FAIL` from
  look-ahead; tier S is forbidden).

## Verdicts and tiers

`TestResult` schema 2 supports `PASS`, `FAIL`, `NOT_EVALUABLE`; `passed` is true
only for `PASS`. Report precedence: `FAIL` > `NOT_EVALUABLE` > `PASS`; CLI
returns 0 only for `PASS`.

Tier S requires every selected test `PASS`, all five non-handoff tests selected,
`coverage=FULL` and `dqf_status=PASS`. `PARTIAL`/`WARNING` caps at A;
`NOT_EVALUABLE` counts as not passed; only `T_HANDOFF_001` gives C; a failing
`T_HANDOFF_001` gives C; **`T_LOOKAHEAD_001` in `FAIL` also gives C** regardless
of the ratio. Other tiers follow the pass ratio (≥80% A, ≥50% B).

The tier never hides individual results and is not a proof of profitability:
on 300 trendless series of 730 days, the 50% positive-bar threshold was met by
36–41% of tested strategies. Thresholds are unchanged since 0.3.0.

## Isolation of untrusted code

Every strategy call, metric call and external catalogue test receives an
isolated deep copy of the handoff stream (`core.integrations.dal.isolated`).
Mutations cannot alter the caller's stream or the close series CORE uses to
compute returns. The causality helper still uses `with_stream` to feed
modified copies to its own controlled callback.

## Provenance and causality handoff copy

Reports expose CORE/DAL/DQF versions, DQF mode, MIF UID, MPI, AQI, policy,
strategy metadata, and SHA-256 fingerprints of signals and returns
(little-endian float64).

The causality test rebuilds a handoff with a modified stream and keeps the
original metadata, including `assembly_hash`. If DAL later verifies the stream
against that hash, the causality test must use a copy produced without that
verification.

## Known issues

- **Metric certification checks form only**: `MetricCertifier` verifies output
  shape, finiteness, warm-up and determinism, not what the metric computes. An
  inverted sign, a factor-100 error, an always-zero metric, noise or an
  indicator that reads tomorrow all obtain `PASS`; this `PASS` does not say
  that the metric measures what it claims. Metric calibration is not
  implemented in 0.3.2.
- A strategy mixing frozen future signals with live signals can still pass
  causality; a black box cannot reveal it. It is tracked by the named xfail test
  `test_known_issue_mixed_frozen_and_live_signals`.
- `Tier S` does not prove profitability (see statistic above).
- `assembly_hash` is computed by DAL; CORE does not recompute it. Since mif-dal
  0.4.0 it depends only on the values. With mif-dal 0.3.x it also depends on the
  pandas and pyarrow versions.

## Type-checking boundary

Mypy uses gradual mode for the pre-1.0 adapter boundary while checking function
bodies (`check_untyped_defs`); CI runs mypy, ruff, format checks and coverage on
`core`, `tests`, and `examples`.
