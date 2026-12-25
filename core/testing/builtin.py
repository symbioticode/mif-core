from __future__ import annotations

import copy
import math
from dataclasses import is_dataclass, replace
from typing import Any, cast

import numpy as np

from .catalog import TestCatalog, TestDefinition
from .causality import as_signals, causality
from .policy import CriteriaPolicy

REQUIRED_FOR_TIER_S: frozenset[str] = frozenset(
    {
        "T_SIGNAL_SHAPE_001",
        "T_STABILITY_001",
        "T_RETURN_INTEGRITY_001",
        "T_WALK_FORWARD_001",
        "T_LOOKAHEAD_001",
    }
)


def _status_dict(
    status: str,
    value: Any,
    details: dict[str, Any],
    threshold: Any = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": status,
        "passed": status == "PASS",
        "value": value,
        "details": details,
    }
    if threshold is not None:
        result["threshold"] = threshold
    return result


def _handoff_ready(*, handoff: Any, **_: Any) -> dict[str, Any]:
    """CORE gate: check DAL provenance, DQF mode, and coverage (C-4)."""
    report = getattr(handoff, "dqf_report", None)
    mode = getattr(report, "mode", None)
    details: dict[str, Any] = {
        "asset_id": handoff.asset_id,
        "assembly_hash": handoff.assembly_hash,
        "dqf_status": handoff.dqf_status,
        "coverage": handoff.coverage,
        "mode": mode,
    }
    if mode is None:
        details["reason"] = "missing DQF mode"
        return _status_dict("FAIL", handoff.dqf_status, details)
    if mode != "CERTIFICATION" or handoff.coverage == "DEGRADED":
        details["reason"] = "DIAGNOSTIC or DEGRADED handoff"
        return _status_dict("FAIL", handoff.dqf_status, details)
    if handoff.coverage == "PARTIAL" or handoff.dqf_status == "WARNING":
        details["tier_cap"] = "A"
    return _status_dict("PASS", handoff.dqf_status, details)


def _signals_shape(
    *,
    strategy: Any,
    handoff: Any,
    signals: Any = None,
    signal_error: str | None = None,
    policy: CriteriaPolicy | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Validate signals contract (1-D, aligned, finite after warmup, exposure)."""
    policy = policy or CriteriaPolicy()
    if signal_error is not None:
        return _status_dict("FAIL", None, {"error": signal_error})
    try:
        if signals is None:
            signals = as_signals(
                strategy.calculate_signals(handoff), handoff.stream.index
            )
        values = np.asarray(signals, dtype="float64")
        max_abs = (
            float(np.max(np.abs(np.nan_to_num(values, nan=0.0))))
            if len(values)
            else 0.0
        )
        warmup = int(np.argmax(~np.isnan(values))) if len(values) else 0
        passed = max_abs <= policy.max_abs_exposure
    except Exception as exc:  # noqa: BLE001
        return _status_dict("FAIL", None, {"error": str(exc)})
    details = {
        "signal_count": len(values),
        "observation_count": len(handoff.stream),
        "warmup_observations": warmup,
        "max_abs_exposure": max_abs,
        "allowed_max_abs_exposure": policy.max_abs_exposure,
        "reason": "valid signal contract" if passed else "max_abs_exposure exceeded",
    }
    return _status_dict("PASS" if passed else "FAIL", len(values), details)


def _adaptive_stability(
    *,
    strategy: Any,
    handoff: Any,
    returns: Any = None,
    exposure: Any = None,
    returns_error: str | None = None,
    policy: CriteriaPolicy | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Positive-return rate on exposed bars with frequency-aware threshold."""
    policy = policy or CriteriaPolicy()
    if returns_error is not None:
        return _status_dict("FAIL", None, {"error": returns_error})
    try:
        ret = np.asarray(returns, dtype="float64")
        exp = np.asarray(exposure, dtype="float64")
    except Exception as exc:  # noqa: BLE001
        return _status_dict("FAIL", None, {"error": str(exc)})
    if ret.ndim != 1 or len(ret) != len(exp) or not np.isfinite(ret).all():
        return _status_dict(
            "FAIL", None, {"reason": "invalid returns", "observations": len(ret)}
        )
    exposed = exp != 0.0
    exposed_count = int(exposed.sum())
    threshold = policy.positive_rate_for(strategy.metadata.frequency)
    if len(ret):
        equity = np.cumprod(1.0 + ret)
        curve = np.concatenate(([1.0], equity))
        peaks = np.maximum.accumulate(curve)
        drawdowns = curve / peaks - 1.0
        total_return = float(equity[-1] - 1.0)
        worst_drawdown = float(drawdowns.min())
    else:
        total_return, worst_drawdown = 0.0, 0.0
    cost_bps = float(policy.cost_bps)
    details: dict[str, Any] = {
        "positive_observations": int((ret[exposed] > 0).sum()) if exposed_count else 0,
        "zero_observations": int((ret[exposed] == 0).sum()) if exposed_count else 0,
        "negative_observations": int((ret[exposed] < 0).sum()) if exposed_count else 0,
        "exposed_observations": exposed_count,
        "observations": len(ret),
        "frequency": strategy.metadata.frequency,
        "total_return": total_return,
        "worst_drawdown": worst_drawdown,
        "cost_bps": cost_bps,
        "cost_label": "brut" if cost_bps == 0 else "net",
    }
    if exposed_count == 0:
        details["reason"] = "no exposed bars"
        return _status_dict("NOT_EVALUABLE", 0.0, details, threshold)
    positive_rate = float((ret[exposed] > 0).sum()) / exposed_count
    status = "PASS" if positive_rate >= threshold else "FAIL"
    return _status_dict(status, positive_rate, details, threshold)


def _return_integrity(
    *,
    returns: Any = None,
    returns_error: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Reject empty, non-numeric, NaN, or infinite calculated returns."""
    if returns_error is not None:
        return _status_dict("FAIL", None, {"error": returns_error})
    try:
        values = np.asarray(returns, dtype="float64")
    except Exception as exc:  # noqa: BLE001
        return _status_dict("FAIL", None, {"error": str(exc)})
    invalid: list[dict[str, object]] = []
    if values.ndim != 1:
        invalid.append({"index": 0, "value": repr(returns), "reason": "not 1-D"})
    else:
        for index, value in enumerate(values):
            if not math.isfinite(float(value)):
                invalid.append(
                    {"index": index, "value": repr(value), "reason": "not finite"}
                )
    passed = values.ndim == 1 and len(values) > 0 and not invalid
    details = {
        "observations": len(values) if values.ndim == 1 else 0,
        "invalid": invalid,
    }
    return _status_dict("PASS" if passed else "FAIL", len(values), details)


def _rolling_consistency(
    *,
    returns: Any = None,
    exposure: Any = None,
    returns_error: str | None = None,
    policy: CriteriaPolicy | None = None,
    **_: Any,
) -> dict[str, Any]:
    """Rolling positive-return rates on exposed bars (linear time)."""
    policy = policy or CriteriaPolicy()
    if returns_error is not None:
        return _status_dict("FAIL", None, {"error": returns_error})
    try:
        ret = np.asarray(returns, dtype="float64")
        exp = np.asarray(exposure, dtype="float64")
    except Exception as exc:  # noqa: BLE001
        return _status_dict("FAIL", None, {"error": str(exc)})
    if ret.ndim != 1 or len(ret) != len(exp) or not np.isfinite(ret).all():
        return _status_dict(
            "FAIL", None, {"reason": "invalid returns", "observations": len(ret)}
        )
    n = len(ret)
    test_size = max(1, round(n * policy.walk_forward_test_fraction))
    minimum = policy.walk_forward_min_test_observations
    exposed = exp != 0.0
    prefix_exposed = np.concatenate(([0], np.cumsum(exposed)))
    prefix_positive = np.concatenate(([0], np.cumsum(exposed & (ret > 0))))
    threshold = policy.out_of_sample_positive_rate
    windows: list[dict[str, Any]] = []
    insufficient = 0
    for start in range(0, max(0, n - test_size + 1), policy.walk_forward_step):
        end = start + test_size
        count = int(prefix_exposed[end] - prefix_exposed[start])
        if count < minimum:
            insufficient += 1
            continue
        positive = int(prefix_positive[end] - prefix_positive[start])
        rate = positive / count
        windows.append(
            {
                "start": start,
                "end": end,
                "test_observations": end - start,
                "exposed_observations": count,
                "positive_rate": float(rate),
                "passed": bool(rate >= threshold),
            }
        )
    if not windows:
        return _status_dict(
            "NOT_EVALUABLE",
            0.0,
            {
                "reason": "insufficient exposed observations in all windows",
                "window_count": 0,
                "insufficient_windows": insufficient,
                "windows": [],
                "minimum_exposed_observations": minimum,
            },
            threshold,
        )
    worst = sorted(windows, key=lambda w: (w["positive_rate"], w["start"]))[:10]
    average = sum(w["positive_rate"] for w in windows) / len(windows)
    passed = all(w["passed"] for w in windows)
    status = "PASS" if passed else "FAIL"
    details = {
        "window_count": len(windows),
        "insufficient_windows": insufficient,
        "windows": worst,
        "window_size": test_size,
        "minimum_exposed_observations": minimum,
    }
    return _status_dict(status, average, details, threshold)


def _with_stream(handoff: Any, stream: Any) -> Any:
    if is_dataclass(handoff):
        return replace(cast(Any, handoff), stream=stream)
    result = copy.copy(handoff)
    result.stream = stream
    return result


def _no_lookahead(*, strategy: Any, handoff: Any, **_: Any) -> dict[str, Any]:
    """Causality: deterministic, stable past under cuts/perturbations, data-sensitive."""

    def calculate(stream: Any) -> Any:
        return strategy.calculate_signals(_with_stream(handoff, stream))

    try:
        verdict, reason = causality(calculate, handoff.stream)
    except Exception as exc:  # noqa: BLE001
        return _status_dict("FAIL", None, {"error": str(exc)})
    status = {"PASS": "PASS", "FAIL": "FAIL", "NOT_EVALUABLE": "NOT_EVALUABLE"}[verdict]
    return _status_dict(
        status,
        verdict,
        {"reason": reason, "observations": len(handoff.stream)},
    )


def default_catalog(policy: CriteriaPolicy | None = None) -> TestCatalog:
    """Return the small, offline catalogue shipped with the package."""
    policy = policy or CriteriaPolicy()
    catalog = TestCatalog()
    catalog.policy = policy
    catalog.register(
        TestDefinition(
            "T_HANDOFF_001", "DAL handoff readiness", "integration", _handoff_ready
        )
    )
    catalog.register(
        TestDefinition("T_SIGNAL_SHAPE_001", "Signal shape", "strategy", _signals_shape)
    )

    def adaptive_stability(**kwargs: Any) -> dict[str, Any]:
        kwargs.setdefault("policy", policy)
        return _adaptive_stability(**kwargs)

    def rolling_consistency(**kwargs: Any) -> dict[str, Any]:
        kwargs.setdefault("policy", policy)
        return _rolling_consistency(**kwargs)

    catalog.register(
        TestDefinition(
            "T_STABILITY_001",
            "Adaptive positive-return stability",
            "stability",
            adaptive_stability,
        )
    )
    catalog.register(
        TestDefinition(
            "T_RETURN_INTEGRITY_001",
            "Return integrity",
            "data_quality",
            _return_integrity,
        )
    )
    catalog.register(
        TestDefinition(
            "T_WALK_FORWARD_001",
            "Rolling consistency",
            "stability",
            rolling_consistency,
        )
    )
    catalog.register(
        TestDefinition("T_LOOKAHEAD_001", "Causality", "indicator", _no_lookahead)
    )
    return catalog
