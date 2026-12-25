from __future__ import annotations

import hashlib
from dataclasses import asdict, is_dataclass
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from typing import Any

import numpy as np

from ..integrations.dal import isolated, validate_dal_handoff
from ..strategy import StrategyAdapter
from ..testing import TestCatalog, TestResult
from ..testing.causality import as_signals
from ..testing.policy import CriteriaPolicy
from ..testing.returns import strategy_returns
from .report import CertificationReport
from .tiers import calculate_tier


def _core_version() -> str:
    try:
        return package_version("mif-foundation")
    except PackageNotFoundError:
        return "0+unknown"


def _fingerprint(values: np.ndarray | None) -> str | None:
    if values is None:
        return None
    return hashlib.sha256(np.asarray(values, dtype="<f8").tobytes()).hexdigest()


class Certifier:
    """Runs explicitly selected tests; it does not silently choose a protocol."""

    def __init__(self, catalog: TestCatalog) -> None:
        self.catalog = catalog
        policy = getattr(catalog, "policy", None)
        self.policy = policy if isinstance(policy, CriteriaPolicy) else CriteriaPolicy()

    def certify(
        self, strategy: StrategyAdapter, handoff: Any, test_ids: list[str]
    ) -> CertificationReport:
        if not isinstance(strategy, StrategyAdapter):
            raise TypeError("strategy must implement StrategyAdapter")
        validate_dal_handoff(handoff)
        if not isinstance(test_ids, list) or not all(
            isinstance(test_id, str) for test_id in test_ids
        ):
            raise TypeError("test_ids must be a list of strings")
        if not test_ids:
            raise ValueError("at least one test must be selected")
        if any(not test_id for test_id in test_ids):
            raise ValueError("test IDs must be non-empty")
        if len(set(test_ids)) != len(test_ids):
            raise ValueError("test IDs must be unique")

        signals = exposure = returns = None
        signal_error = returns_error = None
        try:
            signals = as_signals(
                strategy.calculate_signals(isolated(handoff)), handoff.stream.index
            )
            exposure, returns = strategy_returns(
                signals,
                handoff.stream["close"].to_numpy(),
                self.policy.cost_bps,
            )
        except Exception as exc:  # noqa: BLE001
            signal_error = f"{type(exc).__name__}: {exc}"
            returns_error = signal_error

        results: dict[str, dict[str, Any]] = {}
        for test_id in test_ids:
            definition = self.catalog.get(test_id)
            try:
                result = definition.execute(
                    strategy=strategy,
                    handoff=isolated(handoff),
                    signals=signals,
                    exposure=exposure,
                    returns=returns,
                    signal_error=signal_error,
                    returns_error=returns_error,
                    policy=self.policy,
                )
            # Extension code is untrusted; every failure becomes report evidence.
            except Exception as exc:  # noqa: BLE001
                result = {
                    "status": "FAIL",
                    "value": None,
                    "details": {"error": str(exc)},
                }
            if not isinstance(result, dict):
                result = {
                    "status": "FAIL",
                    "value": None,
                    "details": {
                        "error": (
                            f"test returned {type(result).__name__}, expected dict"
                        )
                    },
                }
            details = result.get("details")
            if not isinstance(details, dict):
                result = {
                    "status": "FAIL",
                    "value": None,
                    "details": {
                        "error": (
                            "test details must be a dictionary, got "
                            f"{type(details).__name__}"
                        )
                    },
                }
                details = result["details"]
            raw_status = result.get("status")
            if raw_status is None:
                raw_status = "PASS" if result.get("passed") is True else "FAIL"
            if raw_status not in {"PASS", "FAIL", "NOT_EVALUABLE"}:
                raw_status = "FAIL"
                details = {
                    **details,
                    "error": f"invalid test status {result.get('status')!r}",
                }
            normalized = TestResult(
                test_id=test_id,
                test_name=definition.name,
                category=definition.category,
                status=raw_status,
                value=result.get("value"),
                details=details,
                threshold=result.get("threshold"),
            )
            results[test_id] = normalized.to_dict()

        statuses = [item["status"] for item in results.values()]
        if "FAIL" in statuses:
            status = "FAIL"
        elif "NOT_EVALUABLE" in statuses:
            status = "NOT_EVALUABLE"
        else:
            status = "PASS"

        report = getattr(handoff, "dqf_report", None)
        metadata = strategy.metadata
        strategy_metadata = (
            asdict(metadata) if is_dataclass(metadata) else dict(vars(metadata))
        )
        validity_domain: dict[str, Any] = {
            "asset_scope": handoff.asset_id,
            "calendar": handoff.calendar,
            "coverage": handoff.coverage,
            "dqf_status": handoff.dqf_status,
            "assembly_hash": handoff.assembly_hash,
            "core_version": _core_version(),
            "dal_version": handoff.dal_version,
            "dqf_version": handoff.dqf_version,
            "dqf_mode": getattr(report, "mode", None),
            "mif_uid": getattr(report, "mif_uid", None),
            "dqf_mpi": handoff.dqf_mpi,
            "aqi": handoff.aqi,
            "policy": asdict(self.policy),
            "strategy_metadata": strategy_metadata,
            "signals_sha256": _fingerprint(signals),
            "returns_sha256": _fingerprint(returns),
        }
        return CertificationReport(
            strategy_name=metadata.name,
            tests_run=results,
            status=status,
            validity_domain=validity_domain,
            tier=calculate_tier(
                results,
                coverage=handoff.coverage,
                dqf_status=handoff.dqf_status,
            ),
        )
