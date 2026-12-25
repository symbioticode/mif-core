from __future__ import annotations

import json
import time
import tomllib
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pandas as pd
import pytest

from core import (
    CertificationReport,
    Certifier,
    CriteriaPolicy,
    MetricAdapter,
    MetricCertifier,
    MetricMetadata,
    MetricRegistry,
    StrategyAdapter,
    StrategyMetadata,
    StrategyRegistry,
    TestCatalog,
    TestDefinition,
    TestResult,
    __version__,
    calculate_tier,
    default_catalog,
    validate_dal_handoff,
)
from core.integrations.dal import HandoffContractError


def make_stream(rows: int = 120, seed: int = 0, drift: float = 0.006) -> pd.DataFrame:
    index = pd.date_range("2024-01-01", periods=rows, freq="D", tz="UTC")
    steps = np.random.default_rng(seed).normal(drift, 0.01, rows)
    close = 100.0 * np.exp(steps.cumsum())
    return pd.DataFrame(
        {
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": 10.0,
        },
        index=index,
    )


def make_handoff(
    rows: int = 120,
    *,
    seed: int = 0,
    drift: float = 0.006,
    mode: str | None = "CERTIFICATION",
    coverage: str = "FULL",
    dqf_status: str = "PASS",
) -> Any:
    report = SimpleNamespace(mode=mode, mif_uid="sha256:" + "b" * 64)
    return SimpleNamespace(
        stream=make_stream(rows, seed, drift),
        asset_id="X",
        calendar="CRYPTO_247",
        assembly_hash="a" * 64,
        handoff_timestamp=object(),
        dal_version="0.3.0",
        source_manifest=({"source": "mem"},),
        coverage=coverage,
        dqf_status=dqf_status,
        dqf_mpi=100.0,
        dqf_version="2.1.0",
        dqf_report=report,
        aqi=100.0,
    )


class CausalStrategy(StrategyAdapter):
    metadata = StrategyMetadata("causal", "medium", "1D", 20, 5, ("crypto",))

    def calculate_signals(self, handoff):
        close = handoff.stream["close"]
        return (close.diff().fillna(0) > 0).astype(int)


class ExampleMetric(MetricAdapter):
    metadata = MetricMetadata("mean", "performance", "scalar")

    def calculate(self, handoff):
        return float(handoff.stream["close"].mean())


class TestPackageAndBoundary:
    def test_development_extra_has_build(self):
        config = tomllib.loads(Path("pyproject.toml").read_text())
        assert any(
            dep.split(">=", 1)[0] == "build"
            for dep in config["project"]["optional-dependencies"]["dev"]
        )

    def test_version_format(self):
        assert __version__.count(".") >= 2

    def test_metadata_validation(self):
        with pytest.raises(ValueError):
            StrategyMetadata("bad", "unknown", "1D", 1, 1)
        with pytest.raises(TypeError):
            StrategyMetadata(1, "medium", "1D", 1, 1)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            StrategyMetadata("bad", "medium", "1D", True, 1)
        with pytest.raises(ValueError):
            MetricMetadata("", "performance", "scalar")
        with pytest.raises(TypeError):
            MetricMetadata("name", "performance", "scalar", 1)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            MetricMetadata("bad", "performance", "unknown")
        with pytest.raises(TypeError):
            MetricMetadata("bad", "performance", "scalar", warmup=True)
        with pytest.raises(TypeError):
            MetricMetadata("bad", "performance", "scalar", warmup=-1)

    def test_handoff_requires_dataframe_datetime_ohlc(self):
        handoff = make_handoff()
        validate_dal_handoff(handoff)
        for bad in (
            [1, 2, 3],
            pd.DataFrame({"close": [1.0, 2.0]}),
            pd.DataFrame(
                {"close": [1.0, 2.0]}, index=pd.date_range("2024", periods=2, tz="UTC")
            ),
            pd.DataFrame(
                {"open": [1.0], "high": [1.0], "low": [1.0]},
                index=pd.date_range("2024", periods=1, tz="UTC"),
            ),
        ):
            h = make_handoff()
            h.stream = bad
            with pytest.raises(HandoffContractError):
                validate_dal_handoff(h)

    def test_handoff_rejects_invalid_scores_and_status(self):
        for field, value in (("aqi", float("nan")), ("aqi", True), ("dqf_mpi", -1.0)):
            h = make_handoff()
            setattr(h, field, value)
            with pytest.raises(HandoffContractError):
                validate_dal_handoff(h)
        h = make_handoff()
        h.dqf_status = "FAIL"
        with pytest.raises(HandoffContractError):
            validate_dal_handoff(h)
        h = make_handoff()
        h.stream = make_stream(0)
        with pytest.raises(HandoffContractError):
            validate_dal_handoff(h)


class TestResultSchema:
    def test_schema_v2_and_statuses(self):
        for status, passed in (
            ("PASS", True),
            ("FAIL", False),
            ("NOT_EVALUABLE", False),
        ):
            result = TestResult("T", "test", "strategy", status, 1, {})
            data = result.to_dict()
            assert result.schema_version == 2
            assert result.passed is passed
            assert data["status"] == status
            assert data["passed"] is passed
        assert TestResult("T", "test", "strategy", True, 1, {}).status == "PASS"
        assert TestResult("T", "test", "strategy", False, 1, {}).status == "FAIL"
        with pytest.raises(ValueError):
            TestResult("T", "test", "strategy", "HUH", 1, {})
        with pytest.raises(TypeError):
            TestResult("T", "test", "strategy", "PASS", 1, [])  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            TestResult("T", "test", "strategy", "PASS", 1, {}, schema_version=1)
        with pytest.raises(TypeError):
            TestResult("T", "test", "strategy", "PASS", 1, {}, schema_version=True)

    def test_report_statuses_and_serialisation(self):
        for status in ("PASS", "FAIL", "NOT_EVALUABLE"):
            report = CertificationReport("s", {}, status, {})
            assert report.to_dict()["status"] == status
            assert json.loads(report.to_json())["status"] == status
        with pytest.raises(ValueError):
            CertificationReport("s", {}, "UNKNOWN", {})
        with pytest.raises(ValueError):
            CertificationReport("s", {}, "PASS", {}, tier="D")
        report = CertificationReport(
            "s",
            {
                "T": {
                    "test_id": "T",
                    "status": "FAIL",
                    "test_name": "t",
                    "value": None,
                    "details": {"x": object()},
                }
            },
            "FAIL",
            {},
        )
        assert '"payload"' not in report.to_text()
        assert "<object object" in report.to_text()


class TestTierAndVerdict:
    def test_tier_rules(self):
        assert calculate_tier({}) == "C"
        assert calculate_tier({"T_HANDOFF_001": {"status": "PASS"}}) == "C"
        assert calculate_tier({"T_HANDOFF_001": {"status": "FAIL"}}) == "C"
        assert (
            calculate_tier(
                {
                    "T_HANDOFF_001": {"status": "PASS"},
                    "a": {"passed": True},
                    "b": {"passed": False},
                }
            )
            == "B"
        )
        assert (
            calculate_tier(
                {"T_HANDOFF_001": {"status": "PASS"}, "a": {"status": "PASS"}}
            )
            == "A"
        )
        all_five = {
            tid: {"status": "PASS"}
            for tid in (
                "T_SIGNAL_SHAPE_001",
                "T_STABILITY_001",
                "T_RETURN_INTEGRITY_001",
                "T_WALK_FORWARD_001",
                "T_LOOKAHEAD_001",
            )
        }
        assert calculate_tier(all_five, coverage="FULL", dqf_status="PASS") == "S"
        assert calculate_tier(all_five, coverage="PARTIAL", dqf_status="PASS") == "A"
        assert calculate_tier(all_five, coverage="FULL", dqf_status="WARNING") == "A"
        mixed = dict(all_five)
        mixed["T_STABILITY_001"] = {"status": "NOT_EVALUABLE"}
        assert calculate_tier(mixed, coverage="FULL", dqf_status="PASS") == "A"
        low = {tid: {"status": "NOT_EVALUABLE"} for tid in all_five}
        assert calculate_tier(low, coverage="FULL", dqf_status="PASS") == "C"

    def test_handoff_c4_gate(self):
        cases: tuple[dict[str, Any], ...] = (
            {"mode": None},
            {"mode": "DIAGNOSTIC"},
            {"coverage": "DEGRADED"},
        )
        for kwargs in cases:
            report = Certifier(default_catalog()).certify(
                CausalStrategy(), make_handoff(**kwargs), ["T_HANDOFF_001"]
            )
            assert report.tests_run["T_HANDOFF_001"]["status"] == "FAIL"
            assert report.tier == "C"
        warn_cases: tuple[dict[str, Any], ...] = (
            {"coverage": "PARTIAL"},
            {"dqf_status": "WARNING"},
        )
        for warn_kwargs in warn_cases:
            report = Certifier(default_catalog()).certify(
                CausalStrategy(), make_handoff(**warn_kwargs), ["T_HANDOFF_001"]
            )
            assert report.status == "PASS"
            assert report.tests_run["T_HANDOFF_001"]["details"]["tier_cap"] == "A"

    def test_report_status_priority_and_cli(self):
        catalog = TestCatalog()
        catalog.register(
            TestDefinition(
                "T_NE",
                "n/e",
                "x",
                lambda **_: {"status": "NOT_EVALUABLE", "details": {}},
            )
        )
        report = Certifier(catalog).certify(CausalStrategy(), make_handoff(), ["T_NE"])
        assert report.status == "NOT_EVALUABLE"
        catalog.register(
            TestDefinition(
                "T_FAIL", "fail", "x", lambda **_: {"status": "FAIL", "details": {}}
            )
        )
        report = Certifier(catalog).certify(
            CausalStrategy(), make_handoff(), ["T_NE", "T_FAIL"]
        )
        assert report.status == "FAIL"

    def test_b4_invalid_details_is_traced_failure(self):
        class Strategy(StrategyAdapter):
            metadata = CausalStrategy.metadata

            def calculate_signals(self, handoff):
                return CausalStrategy().calculate_signals(handoff)

        catalog = TestCatalog()
        catalog.register(
            TestDefinition(
                "T_NONE", "none", "x", lambda **_: {"passed": True, "details": None}
            )
        )
        catalog.register(
            TestDefinition("T_MISSING", "missing", "x", lambda **_: {"passed": True})
        )
        for test_id in ("T_NONE", "T_MISSING"):
            report = Certifier(catalog).certify(Strategy(), make_handoff(), [test_id])
            assert report.status == "FAIL"
            assert "details" in report.tests_run[test_id]["details"]["error"]

    def test_non_mapping_and_raising_tests_become_failure(self):
        catalog = TestCatalog()
        catalog.register(TestDefinition("T_BAD", "bad", "x", cast(Any, lambda **_: 42)))
        catalog.register(
            TestDefinition("T_RAISE", "raise", "x", cast(Any, lambda **_: 1 / 0))
        )
        for test_id in ("T_BAD", "T_RAISE"):
            report = Certifier(catalog).certify(
                CausalStrategy(), make_handoff(), [test_id]
            )
            assert report.status == "FAIL"
            assert report.tests_run[test_id]["details"]["error"]


class TestCertifierCore:
    def test_all_six_tests_pass_on_causal_strategy(self):
        report = Certifier(default_catalog()).certify(
            CausalStrategy(), make_handoff(), list(default_catalog().as_dict())
        )
        assert report.status == "PASS"
        assert report.tier == "S"
        assert report.tests_run["T_HANDOFF_001"]["status"] == "PASS"

    def test_certifier_validation_errors(self):
        with pytest.raises(TypeError):
            Certifier(default_catalog()).certify(
                cast(Any, object()), make_handoff(), ["T_HANDOFF_001"]
            )
        with pytest.raises(TypeError):
            Certifier(default_catalog()).certify(
                CausalStrategy(), make_handoff(), cast(Any, "T_HANDOFF_001")
            )
        with pytest.raises(ValueError):
            Certifier(default_catalog()).certify(CausalStrategy(), make_handoff(), [])
        with pytest.raises(ValueError):
            Certifier(default_catalog()).certify(CausalStrategy(), make_handoff(), [""])
        with pytest.raises(ValueError):
            Certifier(default_catalog()).certify(
                CausalStrategy(), make_handoff(), ["T_HANDOFF_001", "T_HANDOFF_001"]
            )
        with pytest.raises(KeyError):
            Certifier(default_catalog()).certify(
                CausalStrategy(), make_handoff(), ["NOPE"]
            )

    def test_policy_validates_cost_and_exposure(self):
        with pytest.raises(ValueError):
            CriteriaPolicy(default_positive_rate=1.1)
        with pytest.raises(TypeError):
            CriteriaPolicy(default_positive_rate=True)
        with pytest.raises(TypeError):
            CriteriaPolicy(walk_forward_step=True)
        with pytest.raises(ValueError):
            CriteriaPolicy(walk_forward_train_observations=0)
        with pytest.raises(ValueError):
            CriteriaPolicy(cost_bps=-1)
        with pytest.raises(ValueError):
            CriteriaPolicy(max_abs_exposure=-1)
        with pytest.raises(TypeError):
            CriteriaPolicy(cost_bps=True)
        with pytest.raises(ValueError):
            CriteriaPolicy(max_abs_exposure=float("nan"))

    def test_policy_is_injected_and_reported(self):
        policy = CriteriaPolicy(
            cost_bps=10.0, max_abs_exposure=2.0, default_positive_rate=0.80
        )
        report = Certifier(default_catalog(policy)).certify(
            CausalStrategy(), make_handoff(), ["T_STABILITY_001"]
        )
        assert report.validity_domain["policy"]["cost_bps"] == 10.0
        assert report.tests_run["T_STABILITY_001"]["threshold"] == 0.80

    def test_stability_uses_exposed_bars_only_and_details(self):
        class Sparse(StrategyAdapter):
            metadata = StrategyMetadata("sparse", "medium", "1D", 20, 5, ("crypto",))

            def calculate_signals(self, handoff):
                values = np.zeros(len(handoff.stream), dtype=int)
                values[:11] = 1
                return values

        h = make_handoff(rows=40)
        report = Certifier(default_catalog()).certify(Sparse(), h, ["T_STABILITY_001"])
        result = report.tests_run["T_STABILITY_001"]
        assert result["details"]["exposed_observations"] == 11
        assert result["details"]["cost_label"] == "brut"
        assert "total_return" in result["details"]
        assert "worst_drawdown" in result["details"]

    def test_stability_no_exposed_is_not_evaluable(self):
        class Idle(StrategyAdapter):
            metadata = StrategyMetadata("idle", "medium", "1D", 20, 5, ("crypto",))

            def calculate_signals(self, handoff):
                return np.zeros(len(handoff.stream))

        report = Certifier(default_catalog()).certify(
            Idle(), make_handoff(), ["T_STABILITY_001"]
        )
        assert report.status == "NOT_EVALUABLE"
        assert report.tests_run["T_STABILITY_001"]["status"] == "NOT_EVALUABLE"

    def test_return_integrity_uses_core_calculated_returns(self):
        report = Certifier(default_catalog()).certify(
            CausalStrategy(), make_handoff(), ["T_RETURN_INTEGRITY_001"]
        )
        assert report.status == "PASS"

    def test_rolling_consistency_linear_and_compact(self):
        class Always(StrategyAdapter):
            metadata = StrategyMetadata("always", "medium", "1D", 20, 5, ("crypto",))

            def calculate_signals(self, handoff):
                return np.ones(len(handoff.stream))

        h = make_handoff(rows=40000)
        start = time.perf_counter()
        report = Certifier(default_catalog()).certify(
            Always(), h, ["T_WALK_FORWARD_001"]
        )
        elapsed = time.perf_counter() - start
        assert elapsed < 2.0
        assert len(report.to_json()) < 100_000
        details = report.tests_run["T_WALK_FORWARD_001"]["details"]
        assert details["window_count"] > 1000
        assert len(details["windows"]) <= 10

    def test_rolling_consistency_insufficient_is_not_evaluable(self):
        policy = CriteriaPolicy(
            walk_forward_test_fraction=0.5, walk_forward_min_test_observations=999
        )
        report = Certifier(default_catalog(policy)).certify(
            CausalStrategy(), make_handoff(), ["T_WALK_FORWARD_001"]
        )
        assert report.tests_run["T_WALK_FORWARD_001"]["status"] == "NOT_EVALUABLE"

    def test_provenance_and_fingerprints(self):
        a = Certifier(default_catalog()).certify(
            CausalStrategy(),
            make_handoff(seed=0),
            ["T_STABILITY_001", "T_LOOKAHEAD_001"],
        )
        b = Certifier(default_catalog()).certify(
            CausalStrategy(),
            make_handoff(seed=0),
            ["T_STABILITY_001", "T_LOOKAHEAD_001"],
        )
        assert a.to_dict() == b.to_dict()
        domain = a.validity_domain
        for key in (
            "core_version",
            "dal_version",
            "dqf_version",
            "dqf_mode",
            "mif_uid",
            "dqf_mpi",
            "aqi",
            "policy",
            "strategy_metadata",
            "signals_sha256",
            "returns_sha256",
        ):
            assert key in domain
        assert len(domain["signals_sha256"]) == 64
        assert len(domain["returns_sha256"]) == 64
        c = Certifier(default_catalog()).certify(
            CausalStrategy(),
            make_handoff(seed=1),
            ["T_STABILITY_001", "T_LOOKAHEAD_001"],
        )
        assert a.to_dict() != c.to_dict()

    def test_old_backtest_method_is_never_called(self):
        class Old(StrategyAdapter):
            metadata = CausalStrategy.metadata

            def calculate_signals(self, handoff):
                return CausalStrategy().calculate_signals(handoff)

            def backtest(self, handoff):
                raise AssertionError("old backtest must not be called")

        report = Certifier(default_catalog()).certify(
            Old(), make_handoff(), ["T_RETURN_INTEGRITY_001"]
        )
        assert report.status == "PASS"


class TestMetricCertifier:
    def test_metric_success_and_provenance(self):
        result = MetricCertifier().certify(ExampleMetric(), make_handoff())
        assert result["status"] == "PASS"
        for key in (
            "core_version",
            "dal_version",
            "dqf_version",
            "dqf_mode",
            "mif_uid",
            "dqf_mpi",
            "aqi",
            "metric_metadata",
        ):
            assert key in result["validity_domain"]
        with pytest.raises(TypeError):
            MetricCertifier().certify(object(), make_handoff())  # type: ignore[arg-type]

    def test_metric_non_deterministic_fails(self):
        class Noise(MetricAdapter):
            metadata = MetricMetadata("noise", "performance", "scalar")

            def __init__(self):
                self.n = 0

            def calculate(self, handoff):
                self.n += 1
                return float(self.n)

        result = MetricCertifier().certify(Noise(), make_handoff())
        assert result["status"] == "FAIL"
        assert result["details"]["reason"] == "non-deterministic output"

    def test_metric_leading_nan_and_warmup(self):
        class Mean(MetricAdapter):
            metadata = MetricMetadata("sma", "indicator", "series")

            def calculate(self, handoff):
                return handoff.stream["close"].rolling(20).mean()

        result = MetricCertifier().certify(Mean(), make_handoff())
        assert result["status"] == "PASS"
        assert result["details"]["warmup_observations"] == 19

        class Declared(MetricAdapter):
            metadata = MetricMetadata("sma", "indicator", "series", warmup=10)

            def calculate(self, handoff):
                return handoff.stream["close"].rolling(20).mean()

        result = MetricCertifier().certify(Declared(), make_handoff())
        assert result["status"] == "FAIL"
        assert "exceeds declared" in result["details"]["reason"]

    def test_metric_all_nan_and_mid_series_nan_fail(self):
        class AllNan(MetricAdapter):
            metadata = MetricMetadata("nan", "indicator", "series")

            def calculate(self, handoff):
                return pd.Series([float("nan")] * len(handoff.stream))

        class MidNan(MetricAdapter):
            metadata = MetricMetadata("midnan", "indicator", "series")

            def calculate(self, handoff):
                return pd.Series(
                    [1.0, float("nan")] + [1.0] * (len(handoff.stream) - 2)
                )

        for metric in (AllNan(), MidNan()):
            result = MetricCertifier().certify(metric, make_handoff())
            assert result["status"] == "FAIL"

    def test_metric_exception_and_scalar_validation(self):
        class Raise(MetricAdapter):
            metadata = MetricMetadata("raise", "performance", "scalar")

            def calculate(self, handoff):
                raise RuntimeError("metric failed")

        class BadScalar(MetricAdapter):
            metadata = MetricMetadata("bad", "performance", "scalar")

            def calculate(self, handoff):
                return float("nan")

        for metric in (Raise(), BadScalar()):
            result = MetricCertifier().certify(metric, make_handoff())
            assert result["status"] == "FAIL"
            assert result["validity_domain"]["asset_scope"] == "X"

    def test_metric_accepts_fraction_and_registry(self):
        class FractionMetric(MetricAdapter):
            metadata = MetricMetadata("fraction", "performance", "scalar")

            def calculate(self, handoff):
                return Fraction(1, 2)

        assert (
            MetricCertifier().certify(FractionMetric(), make_handoff())["status"]
            == "PASS"
        )
        registry = MetricRegistry()
        registry.register(ExampleMetric())
        assert registry.names() == ("mean",)
        with pytest.raises(ValueError):
            registry.register(ExampleMetric())
        with pytest.raises(TypeError):
            registry.register(object())  # type: ignore[arg-type]

    def test_metric_bad_series_length_and_type(self):
        class Short(MetricAdapter):
            metadata = MetricMetadata("short", "indicator", "signal")

            def calculate(self, handoff):
                return [1.0]

        class NonNumeric(MetricAdapter):
            metadata = MetricMetadata("nn", "indicator", "signal")

            def calculate(self, handoff):
                return ["x"] * len(handoff.stream)

        for metric in (Short(), NonNumeric()):
            assert MetricCertifier().certify(metric, make_handoff())["status"] == "FAIL"


class TestMiscAndCLI:
    def test_registries_and_catalog_contracts(self):
        sr = StrategyRegistry()
        sr.register(CausalStrategy())
        assert sr.names() == ("causal",)
        with pytest.raises(ValueError):
            sr.register(CausalStrategy())
        with pytest.raises(TypeError):
            sr.register(object())  # type: ignore[arg-type]
        with pytest.raises(KeyError):
            sr.get("missing")
        with pytest.raises(ValueError):
            TestDefinition("", "n", "c", lambda **_: {})
        with pytest.raises(TypeError):
            TestDefinition("id", "n", "c", object())  # type: ignore[arg-type]
        with pytest.raises(KeyError):
            TestCatalog().get("missing")
        with pytest.raises(TypeError):
            TestCatalog().register(object())  # type: ignore[arg-type]

    def test_catalog_names(self):
        catalog = default_catalog()
        assert catalog.get("T_WALK_FORWARD_001").name == "Rolling consistency"
        assert catalog.get("T_LOOKAHEAD_001").name == "Causality"

    def test_cli_catalog_version_and_demos(self, capsys):
        from core.cli import main as cli_main

        assert cli_main(["catalog"]) == 0
        with pytest.raises(SystemExit) as exc:
            cli_main(["--version"])
        assert exc.value.code == 0
        assert cli_main(["demo"]) == 0
        assert cli_main(["metric-demo"]) == 0
        capsys.readouterr()
        assert cli_main(["demo", "--format", "text"]) == 0
        out = capsys.readouterr().out
        assert "Strategy: demo" in out
        assert "T_HANDOFF_001 [PASS]" in out
        assert cli_main(["metric-demo", "--format", "text"]) == 0
        assert "Metric: demo-mean-price" in capsys.readouterr().out

    def test_cli_failed_or_not_evaluable_report_returns_nonzero(self):
        from core import cli as cli

        class Failing(StrategyAdapter):
            metadata = CausalStrategy.metadata

            def calculate_signals(self, handoff):
                raise RuntimeError("boom")

        original = cli._DemoStrategy
        setattr(cli, "_DemoStrategy", Failing)
        try:
            assert cli.main(["demo", "--tests", "T_SIGNAL_SHAPE_001"]) == 1
        finally:
            setattr(cli, "_DemoStrategy", original)


def rising_handoff(rows: int = 120) -> Any:
    index = pd.date_range("2024-01-01", periods=rows, freq="D", tz="UTC")
    close = [100.0 * (1.005**i) for i in range(rows)]
    stream = pd.DataFrame(
        {
            "open": close,
            "high": [x * 1.005 for x in close],
            "low": [x * 0.995 for x in close],
            "close": close,
            "volume": [10.0] * rows,
        },
        index=index,
    )
    return SimpleNamespace(
        stream=stream,
        asset_id="X",
        calendar="CRYPTO_247",
        assembly_hash="a" * 64,
        handoff_timestamp=object(),
        dal_version="0.3.0",
        source_manifest=({"source": "mem"},),
        coverage="FULL",
        dqf_status="PASS",
        dqf_mpi=100.0,
        dqf_version="2.1.0",
        dqf_report=SimpleNamespace(mode="CERTIFICATION", mif_uid="sha256:" + "b" * 64),
        aqi=100.0,
    )


class TestIsolationAndTierC:
    def test_strategy_cannot_rewrite_prices_used_for_returns(self):
        class Rewriting(CausalStrategy):
            def calculate_signals(self, handoff):
                close = handoff.stream["close"]
                signals = (close.diff().fillna(0) > 0).astype(int)
                handoff.stream["close"] = pd.Series(
                    np.linspace(100.0, 500.0, len(handoff.stream)),
                    index=handoff.stream.index,
                )
                return signals

        handoff = make_handoff(drift=-0.005)
        original = handoff.stream["close"].copy()
        report = Certifier(default_catalog()).certify(
            Rewriting(), handoff, list(default_catalog().as_dict())
        )
        assert handoff.stream["close"].equals(original)
        assert report.status == "FAIL"
        assert report.tier == "B"

    def test_metric_cannot_rewrite_stream(self):
        class RewritingMetric(MetricAdapter):
            metadata = MetricMetadata("rewrite", "performance", "scalar")

            def calculate(self, handoff):
                handoff.stream["close"] = 1.0
                return 1.0

        handoff = make_handoff()
        original = handoff.stream["close"].copy()
        result = MetricCertifier().certify(RewritingMetric(), handoff)
        assert result["status"] == "PASS"
        assert handoff.stream["close"].equals(original)

    def test_external_test_cannot_rewrite_stream(self):
        def mutating_test(*, handoff, **kwargs):
            handoff.stream["close"] = 1.0
            return {"status": "PASS", "details": {}}

        catalog = TestCatalog()
        catalog.register(TestDefinition("T_EXT", "external", "x", mutating_test))
        handoff = make_handoff()
        original = handoff.stream["close"].copy()
        Certifier(catalog).certify(CausalStrategy(), handoff, ["T_EXT"])
        assert handoff.stream["close"].equals(original)

    def test_lookahead_fail_forces_tier_c(self):
        class Leak(StrategyAdapter):
            metadata = CausalStrategy.metadata

            def calculate_signals(self, handoff):
                close = handoff.stream["close"]
                return (close.shift(-1) > close).astype(int)

        report = Certifier(default_catalog()).certify(
            Leak(), rising_handoff(), list(default_catalog().as_dict())
        )
        assert report.status == "FAIL"
        assert report.tests_run["T_LOOKAHEAD_001"]["status"] == "FAIL"
        assert report.tier == "C"

    def test_always_invested_is_not_evaluable_tier_a(self):
        class Always(StrategyAdapter):
            metadata = CausalStrategy.metadata

            def calculate_signals(self, handoff):
                return np.ones(len(handoff.stream))

        report = Certifier(default_catalog()).certify(
            Always(), rising_handoff(), list(default_catalog().as_dict())
        )
        assert report.status == "NOT_EVALUABLE"
        assert report.tests_run["T_LOOKAHEAD_001"]["status"] == "NOT_EVALUABLE"
        assert report.tier == "A"
