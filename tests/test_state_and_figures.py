"""0.3.1: stateful strategies, and the reported figures on hand-computed cases."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from core import Certifier, StrategyAdapter, StrategyMetadata, default_catalog
from core.testing.builtin import (
    _adaptive_stability,
    _return_integrity,
    _rolling_consistency,
)
from core.testing.policy import CriteriaPolicy
from core.testing.returns import strategy_returns

from .test_core_contracts import make_handoff

ALL = list(default_catalog().as_dict())
META = StrategyMetadata("stateful", "medium", "1D", 20, 5, ("synthetic",))


def momentum(handoff: Any) -> Any:
    close = handoff.stream["close"]
    return (close > close.shift(1)).to_numpy(dtype="float64")


class CheatsOnFirstCall(StrategyAdapter):
    metadata = META

    def __init__(self) -> None:
        self.calls = 0

    def calculate_signals(self, handoff: Any) -> Any:
        self.calls += 1
        close = handoff.stream["close"]
        if self.calls == 1:
            return (close.shift(-1) > close).to_numpy(dtype="float64")
        return momentum(handoff)


class RewritesItsArray(StrategyAdapter):
    metadata = META

    def __init__(self) -> None:
        self.kept: Any = None

    def calculate_signals(self, handoff: Any) -> Any:
        if self.kept is None:
            self.kept = 3.0 * momentum(handoff)
            return self.kept
        self.kept[:] = np.clip(self.kept, -1.0, 1.0)
        return 3.0 * momentum(handoff)


@pytest.mark.parametrize("order", [ALL, ALL[::-1]])
@pytest.mark.parametrize("strategy", [CheatsOnFirstCall, RewritesItsArray])
def test_stateful_strategy_is_never_pass(strategy: Any, order: list[str]) -> None:
    report = Certifier(default_catalog()).certify(strategy(), make_handoff(), order)
    assert report.status == "FAIL"
    assert report.tier != "S"


def test_first_call_cheat_fails_causality() -> None:
    report = Certifier(default_catalog()).certify(
        CheatsOnFirstCall(), make_handoff(), ALL
    )
    assert report.tests_run["T_LOOKAHEAD_001"]["status"] == "FAIL"
    assert report.tier == "C"


class RewritesDqfReport(StrategyAdapter):
    metadata = META

    def calculate_signals(self, handoff: Any) -> Any:
        handoff.dqf_report.mode = "CERTIFICATION"
        return momentum(handoff)


def test_strategy_cannot_rewrite_the_dqf_report() -> None:
    handoff = make_handoff(mode="DIAGNOSTIC")
    report = Certifier(default_catalog()).certify(RewritesDqfReport(), handoff, ALL)
    assert handoff.dqf_report.mode == "DIAGNOSTIC"
    assert report.tests_run["T_HANDOFF_001"]["status"] == "FAIL"
    assert report.validity_domain["dqf_mode"] == "DIAGNOSTIC"
    assert report.tier == "C"


def test_calculated_arrays_are_read_only() -> None:
    for values in strategy_returns(np.ones(3), np.array([1.0, 2.0, 3.0])):
        with pytest.raises(ValueError):
            values[0] = 9.0


def stability(returns: list[float], exposure: list[float], **policy: Any) -> Any:
    return _adaptive_stability(
        strategy=SimpleNamespace(metadata=SimpleNamespace(frequency="medium")),
        handoff=None,
        returns=returns,
        exposure=exposure,
        policy=CriteriaPolicy(**policy),
    )


def test_stability_figures() -> None:
    result = stability([0.5, -0.5, 0.0, 0.2, 0.1], [1.0, 1.0, 1.0, 1.0, 0.0])
    details = result["details"]
    assert details["positive_observations"] == 2
    assert details["negative_observations"] == 1
    assert details["zero_observations"] == 1
    assert details["exposed_observations"] == 4
    assert details["total_return"] == pytest.approx(1.5 * 0.5 * 1.2 * 1.1 - 1.0)
    assert details["worst_drawdown"] == pytest.approx(-0.5)
    assert result["value"] == 0.5
    assert result["status"] == "PASS"  # exactly at the threshold


def test_first_bar_loss_counts_in_drawdown() -> None:
    assert stability([-0.25, 0.1], [1.0, 1.0])["details"][
        "worst_drawdown"
    ] == pytest.approx(-0.25)


def test_rolling_figures() -> None:
    result = _rolling_consistency(
        returns=[0.1, -0.1, 0.1, 0.1], exposure=[1.0, 1.0, 1.0, 0.0]
    )
    details = result["details"]
    assert details["window_size"] == 2
    assert details["window_count"] == 2
    assert details["insufficient_windows"] == 1
    assert [(w["start"], w["end"], w["positive_rate"]) for w in details["windows"]] == [
        (0, 2, 0.5),
        (1, 3, 0.5),
    ]
    assert result["status"] == "PASS"


def test_empty_returns_fail_integrity() -> None:
    assert _return_integrity(returns=[])["status"] == "FAIL"
