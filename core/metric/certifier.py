from __future__ import annotations

import math
from dataclasses import asdict, is_dataclass
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from numbers import Real
from typing import Any

import numpy as np

from ..integrations.dal import isolated, validate_dal_handoff
from .adapter import MetricAdapter


def _core_version() -> str:
    try:
        return package_version("mif-foundation")
    except PackageNotFoundError:
        return "0+unknown"


def _outputs_equal(first: Any, second: Any, kind: str) -> bool:
    if kind in {"series", "signal"}:
        try:
            a = np.asarray(list(first), dtype="float64")
            b = np.asarray(list(second), dtype="float64")
            return a.shape == b.shape and bool(np.array_equal(a, b, equal_nan=True))
        except (TypeError, ValueError):
            return False
    try:
        if isinstance(first, bool) or isinstance(second, bool):
            return False
        return bool(first == second)
    except Exception:  # noqa: BLE001
        return False


def _validate_series(output: Any, expected: int, warmup: int | None) -> dict[str, Any]:
    try:
        values = list(output)
    except TypeError:
        return {
            "passed": False,
            "actual_length": -1,
            "invalid": [],
            "warmup_observations": 0,
            "reason": "not iterable",
        }
    invalid: list[dict[str, object]] = []
    leading_nan = 0
    seen_finite = False
    for index, value in enumerate(values):
        if isinstance(value, bool) or not isinstance(value, Real):
            invalid.append(
                {"index": index, "value": repr(value), "reason": "not numeric"}
            )
            continue
        number = float(value)
        if math.isnan(number):
            if not seen_finite:
                leading_nan += 1
                continue
            invalid.append(
                {"index": index, "value": repr(value), "reason": "not finite"}
            )
        elif not math.isfinite(number):
            invalid.append(
                {"index": index, "value": repr(value), "reason": "not finite"}
            )
        else:
            seen_finite = True
    reason = None
    if not seen_finite:
        reason = "all NaN"
    elif warmup is not None and leading_nan > warmup:
        reason = f"warm-up {leading_nan} exceeds declared {warmup}"
    passed = len(values) == expected and not invalid and reason is None
    details = {
        "expected_length": expected,
        "actual_length": len(values),
        "invalid": invalid,
        "warmup_observations": leading_nan,
        "declared_warmup": warmup,
    }
    if reason:
        details["reason"] = reason
    return {"passed": passed, **details}


class MetricCertifier:
    """Validate a metric's declared output contract against one DAL handoff."""

    def certify(self, metric: MetricAdapter, handoff: Any) -> dict[str, Any]:
        if not isinstance(metric, MetricAdapter):
            raise TypeError("metric must implement MetricAdapter")
        validate_dal_handoff(handoff)
        report = getattr(handoff, "dqf_report", None)
        metadata = metric.metadata
        metric_metadata = (
            asdict(metadata) if is_dataclass(metadata) else dict(vars(metadata))
        )
        validity_domain: dict[str, Any] = {
            "asset_scope": handoff.asset_id,
            "calendar": handoff.calendar,
            "coverage": handoff.coverage,
            "assembly_hash": handoff.assembly_hash,
            "dqf_status": handoff.dqf_status,
            "core_version": _core_version(),
            "dal_version": handoff.dal_version,
            "dqf_version": handoff.dqf_version,
            "dqf_mode": getattr(report, "mode", None),
            "mif_uid": getattr(report, "mif_uid", None),
            "dqf_mpi": handoff.dqf_mpi,
            "aqi": handoff.aqi,
            "metric_metadata": metric_metadata,
        }
        try:
            first = metric.calculate(isolated(handoff))
        except Exception as exc:  # noqa: BLE001
            return {
                "schema_version": 1,
                "metric_name": metadata.name,
                "metric_version": metadata.version,
                "status": "FAIL",
                "validity_domain": validity_domain,
                "details": {"error": str(exc)},
            }
        try:
            second = metric.calculate(isolated(handoff))
        except Exception as exc:  # noqa: BLE001
            return {
                "schema_version": 1,
                "metric_name": metadata.name,
                "metric_version": metadata.version,
                "status": "FAIL",
                "validity_domain": validity_domain,
                "details": {"error": str(exc)},
            }
        kind = metadata.output_kind
        deterministic = _outputs_equal(first, second, kind)
        if not deterministic:
            return {
                "schema_version": 1,
                "metric_name": metadata.name,
                "metric_version": metadata.version,
                "status": "FAIL",
                "validity_domain": validity_domain,
                "details": {"reason": "non-deterministic output", "output_kind": kind},
            }
        if kind in {"series", "signal"}:
            checked = _validate_series(first, len(handoff.stream), metadata.warmup)
            details = {"output_kind": kind, **checked}
            if details.get("warmup_observations") is not None:
                details["warmup_observations"] = int(details["warmup_observations"])
            passed = bool(checked.get("passed"))
        else:
            passed = (
                isinstance(first, Real)
                and not isinstance(first, bool)
                and math.isfinite(float(first))
            )
            details = {"output_kind": kind, "finite_numeric": passed}
        return {
            "schema_version": 1,
            "metric_name": metadata.name,
            "metric_version": metadata.version,
            "status": "PASS" if passed else "FAIL",
            "validity_domain": validity_domain,
            "details": details,
        }
