# Public API

Exported from `core`:

```python
from core import (
    Certifier,
    CriteriaPolicy,
    MetricAdapter,
    MetricMetadata,
    MetricRegistry,
    StrategyAdapter,
    StrategyMetadata,
    StrategyRegistry,
    TestResult,
    default_catalog,
    validate_dal_handoff,
)
```

`core.__version__` is the installed package version.

## Strategy boundary (0.3.0)

`StrategyAdapter` requires `calculate_signals(handoff)` only. `backtest()` was
removed; an old method with that name is never called. CORE computes returns
once per certification with `core.testing.returns.strategy_returns` from the
validated signals and the handoff close series.

Signals must be one-dimensional, aligned with the stream index, finite after
leading NaN warm-up (exposure zero during warm-up). DataFrames, dicts, strings,
bytes, misaligned Series, wrong lengths, all-NaN and non-finite post-warm-up
values are refused by `T_SIGNAL_SHAPE_001` (`core.testing.causality.as_signals`).
The same test rejects `max_abs_exposure > CriteriaPolicy.max_abs_exposure`.

`handoff.stream` must be a `pandas.DataFrame` with a `DatetimeIndex` and OHLC
columns (`open`, `high`, `low`, `close`); `validate_dal_handoff` refuses
anything else.

## CriteriaPolicy

Fields: existing stability and rolling thresholds plus `cost_bps` (default
`0.0`, reported as `brut` when zero) and `max_abs_exposure` (default `1.0`).
`Certifier` reads the policy attached to `default_catalog(policy)`.

## Tests and verdicts

`default_catalog()` returns:

| ID | Name | Behaviour |
|---|---|---|
| `T_HANDOFF_001` | DAL handoff readiness | C-4: missing mode, `DIAGNOSTIC` or `DEGRADED` → `FAIL`; `PARTIAL`/`WARNING` caps tier at A; excluded from tier ratio. |
| `T_SIGNAL_SHAPE_001` | Signal shape | Contract + max exposure. |
| `T_RETURN_INTEGRITY_001` | Return integrity | CORE-calculated returns finite and non-empty. |
| `T_STABILITY_001` | Adaptive positive-return stability | Positive rate on exposed bars only; no exposed bar → `NOT_EVALUABLE`; details include total return, worst drawdown, exposed count, cost. |
| `T_WALK_FORWARD_001` | Rolling consistency | Positive rate on exposed bars per rolling window; insufficient windows counted separately; all insufficient → `NOT_EVALUABLE`; linear time, top 10 worst windows plus total count. |
| `T_LOOKAHEAD_001` | Causality | Determinism, prefix stability under cuts/future perturbations, data sensitivity; frozen/always-invested/calendar → `NOT_EVALUABLE`. |

`TestResult` has `schema_version=2` and `status` in `PASS`, `FAIL`,
`NOT_EVALUABLE`; `passed` is true only for `PASS`. `CertificationReport.status`
is `FAIL` if any selected test fails, else `NOT_EVALUABLE` if any is not
evaluable, else `PASS`. `to_dict()`, `to_json()` and `to_text()` are stable
exports; CLI returns 0 only for `PASS`.

Tier: S requires all selected tests `PASS`, all five non-handoff catalogue tests
selected, `coverage=FULL` and `dqf_status=PASS`; `T_HANDOFF_001` is excluded
from the ratio. `PARTIAL`/`WARNING` caps at A; `NOT_EVALUABLE` counts as not
passed; only `T_HANDOFF_001` or a failed handoff gives C; **`T_LOOKAHEAD_001`
in `FAIL` also forces tier C** regardless of the ratio. A/B/C otherwise follow
the pass ratio (≥80% A, ≥50% B).

External code (strategy, metric, catalogue test) receives an isolated deep copy
of the handoff stream (`core.integrations.dal.isolated`); mutating it cannot
change the caller stream or CORE's return calculation.

## Provenance

`CertificationReport.validity_domain` includes `asset_scope`, `calendar`,
`coverage`, `dqf_status`, `assembly_hash`, `core_version`, `dal_version`,
`dqf_version`, `dqf_mode`, `mif_uid`, `dqf_mpi`, `aqi`, full `policy`,
`strategy_metadata`, and `signals_sha256` / `returns_sha256` fingerprints of
little-endian float64 arrays. Metric results include the same handoff fields,
`metric_metadata`, and are checked for reproducibility (metric called twice;
different outputs → `FAIL`). Leading NaN in series/signals is warm-up and
counted; `MetricMetadata.warmup` caps it; all-NaN or post-warm-up NaN/inf fails.

**Limitation**: `MetricCertifier` verifies only the form of the output (shape,
finiteness, warm-up, repeatability), not its meaning. An inverted sign, a
factor-100 error, an always-zero metric, noise or an indicator that reads
tomorrow all obtain `PASS`; this `PASS` does not say that the metric measures
what it claims. Metric calibration is not implemented.

## Errors and selection

`Certifier.certify()` requires at least one unique test ID; unknown IDs raise
`KeyError`. Invalid adapter objects raise `TypeError`. A test returning a
non-dict, raising, or returning absent/invalid `details` becomes a traced
`FAIL`, never an exception from `certify()`.
