from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from core import (
    Certifier,
    StrategyAdapter,
    StrategyMetadata,
    default_catalog,
)
from core.testing.causality import as_signals, causality
from core.testing.returns import strategy_returns


def causal_frame(rows: int = 300, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    index = pd.date_range("2024-01-01", periods=rows, freq="D", tz="UTC")
    close = 100.0 * np.exp(rng.normal(0.0005, 0.01, rows).cumsum())
    return pd.DataFrame(
        {
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": rng.uniform(10, 100, rows),
        },
        index=index,
    )


def handoff(seed: int = 0, rows: int = 300):
    return SimpleNamespace(
        stream=causal_frame(rows, seed),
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


class Strategy(StrategyAdapter):
    metadata = StrategyMetadata("s", "medium", "1D", 20, 5, ("crypto",))

    def calculate_signals(self, h):
        c = h.stream["close"]
        return (c > c.rolling(5, min_periods=1).mean()).astype(int)


def lookahead(strategy: StrategyAdapter, seed: int = 0):
    return Certifier(default_catalog()).certify(
        strategy, handoff(seed), ["T_LOOKAHEAD_001"]
    )


def test_returns_reference_values():
    exp, ret = strategy_returns(
        np.array([1, 1, 1, 1]), np.array([100, 110, 99, 99]), 0.0
    )
    assert exp.tolist() == [1.0, 1.0, 1.0]
    assert np.allclose(ret, [0.1, -0.1, 0.0])

    exp, ret = strategy_returns(
        np.array([np.nan, 1, -1, 0]), np.array([100, 110, 99, 99]), 10.0
    )
    assert exp.tolist() == [0.0, 1.0, -1.0]
    assert np.allclose(ret, [0.0, -0.101, -0.002])


def test_as_signals_contract():
    index = pd.date_range("2024", periods=4, tz="UTC")
    assert as_signals([np.nan, 1, 2, 3], index).tolist()[1:] == [1, 2, 3]
    for raw in (np.zeros((4, 1)), np.zeros(3)):
        with pytest.raises(ValueError):
            as_signals(raw, index)
    for bad in (pd.DataFrame({"a": [1, 2, 3, 4]}), {"a": 1}, "abcd", b"abcd"):
        with pytest.raises(TypeError):
            as_signals(bad, index)
    series_bad = pd.Series(
        [1, 2, 3, 4], index=pd.date_range("2020", periods=4, tz="UTC")
    )
    with pytest.raises(ValueError):
        as_signals(series_bad, index)
    with pytest.raises(ValueError):
        as_signals([np.nan] * 4, index)
    with pytest.raises(ValueError):
        as_signals([1, np.inf, 2, 3], index)
    with pytest.raises(ValueError):
        as_signals([1, 2, np.nan, 3], index)


def test_signal_shape_checks_max_exposure_and_warmup():
    class HighExposure(Strategy):
        def calculate_signals(self, h):
            return np.ones(len(h.stream)) * 2

    report = Certifier(default_catalog()).certify(
        HighExposure(), handoff(), ["T_SIGNAL_SHAPE_001"]
    )
    assert report.status == "FAIL"
    assert report.tests_run["T_SIGNAL_SHAPE_001"]["details"]["max_abs_exposure"] == 2

    class Warmup(Strategy):
        def calculate_signals(self, h):
            out = np.ones(len(h.stream))
            out[:5] = np.nan
            return out

    report = Certifier(default_catalog()).certify(
        Warmup(), handoff(), ["T_SIGNAL_SHAPE_001"]
    )
    assert report.status == "PASS"
    assert report.tests_run["T_SIGNAL_SHAPE_001"]["details"]["warmup_observations"] == 5
    assert report.tests_run["T_SIGNAL_SHAPE_001"]["details"]["observation_count"] == 300


def test_signal_shape_rejects_outputs():
    class Bad(Strategy):
        def __init__(self, output):
            self.output = output

        def calculate_signals(self, h):
            if callable(self.output):
                return self.output(len(h.stream))
            return self.output

    for output in (
        lambda n: pd.DataFrame({"x": np.zeros(n)}),
        lambda n: {"x": 1},
        lambda n: [0] * (n - 1),
        lambda n: np.full(n, np.nan),
        lambda n: [1] * (n - 1) + [np.inf],
    ):
        report = Certifier(default_catalog()).certify(
            Bad(output), handoff(), ["T_SIGNAL_SHAPE_001"]
        )
        assert report.status == "FAIL"


LEAKS = [
    lambda h: (h.stream["close"].shift(-1) > h.stream["close"]).astype(int),
    lambda h: (h.stream["close"].shift(-5) > h.stream["close"]).astype(int),
    lambda h: (
        h.stream["close"]
        > h.stream["close"].rolling(5, center=True, min_periods=1).mean()
    ).astype(int),
    lambda h: (h.stream["close"] > h.stream["close"].mean()).astype(int),
    lambda h: (
        (h.stream["close"] - h.stream["close"].mean()) / h.stream["close"].std() > 0
    ).astype(int),
    lambda h: h.stream["close"].pct_change().bfill().fillna(0).gt(0).astype(int),
    lambda h: (
        h.stream["close"]
        >= h.stream["close"]
        .rolling(5, min_periods=1)
        .max()
        .shift(-5)
        .fillna(h.stream["close"])
    ).astype(int),
    lambda h: (
        h.stream["volume"].shift(-1).fillna(h.stream["volume"]) > h.stream["volume"]
    ).astype(int),
]


@pytest.mark.parametrize("leak_index", range(len(LEAKS)))
def test_leaks_are_rejected_on_ten_series(leak_index: int):
    class Leak(Strategy):
        def calculate_signals(self, h):
            return LEAKS[leak_index](h)

    for seed in range(10):
        report = lookahead(Leak(), seed)
        assert report.status == "FAIL", (leak_index, seed, report.to_dict())


HEALTHY = [
    lambda h: (
        h.stream["close"] > h.stream["close"].rolling(2, min_periods=1).mean()
    ).astype(int),
    lambda h: (
        h.stream["close"] > h.stream["close"].rolling(20, min_periods=1).mean()
    ).astype(int),
    lambda h: np.sign(h.stream["close"].diff()),
    lambda h: (
        h.stream["close"] > h.stream["close"].ewm(span=5, adjust=False).mean()
    ).astype(int),
    lambda h: (h.stream["close"].diff().rolling(5, min_periods=1).mean() > 0).astype(
        int
    ),
    lambda h: (
        (
            (h.stream["close"] - h.stream["close"].rolling(10, min_periods=2).mean())
            / h.stream["close"].rolling(10, min_periods=2).std()
            > 0
        )
        .fillna(0)
        .astype(int)
    ),
    lambda h: (
        h.stream["close"] >= h.stream["close"].rolling(5, min_periods=1).max()
    ).astype(int),
    lambda h: (
        h.stream["volume"] > h.stream["volume"].rolling(5, min_periods=1).mean()
    ).astype(int),
]


@pytest.mark.parametrize("healthy_index", range(len(HEALTHY)))
def test_healthy_strategies_pass_on_ten_series(healthy_index: int):
    class Healthy(Strategy):
        def calculate_signals(self, h):
            return HEALTHY[healthy_index](h)

    for seed in range(10):
        report = lookahead(Healthy(), seed)
        assert report.status == "PASS", (healthy_index, seed, report.to_dict())


def test_frozen_always_and_calendar_are_not_evaluable():
    class Frozen(Strategy):
        def __init__(self, full):
            self.values = (full["close"].shift(-1) > full["close"]).astype(int)

        def calculate_signals(self, h):
            return self.values.reindex(h.stream.index)

    class Always(Strategy):
        def calculate_signals(self, h):
            return np.ones(len(h.stream))

    class Calendar(Strategy):
        def calculate_signals(self, h):
            return (h.stream.index.day_of_week < 5).astype(int)

    h = handoff()
    for strategy in (Frozen(h.stream), Always(), Calendar()):
        report = Certifier(default_catalog()).certify(strategy, h, ["T_LOOKAHEAD_001"])
        assert report.tests_run["T_LOOKAHEAD_001"]["status"] == "NOT_EVALUABLE"


def test_random_signals_are_non_deterministic():
    class Random(Strategy):
        def calculate_signals(self, h):
            return np.random.default_rng().normal(size=len(h.stream))

    report = lookahead(Random())
    assert report.status == "FAIL"
    assert (
        "non-deterministic" in report.tests_run["T_LOOKAHEAD_001"]["details"]["reason"]
    )


@pytest.mark.xfail(
    strict=True, reason="known limitation: mixed frozen and live signals pass"
)
def test_known_issue_mixed_frozen_and_live_signals():
    class Mixed(Strategy):
        def __init__(self, full):
            self.frozen = (full["close"].shift(-1) > full["close"]).astype(int)

        def calculate_signals(self, h):
            live = (
                h.stream["close"] > h.stream["close"].rolling(5, min_periods=1).mean()
            ).astype(int)
            mixed = live.copy()
            frozen = self.frozen.reindex(h.stream.index)
            mixed.iloc[:100] = frozen.iloc[:100]
            return mixed

    h = handoff()
    report = Certifier(default_catalog()).certify(
        Mixed(h.stream), h, ["T_LOOKAHEAD_001"]
    )
    assert report.status == "FAIL"


def test_causality_insufficient_sample():
    assert causality(lambda d: np.zeros(len(d)), causal_frame(10))[0] == "NOT_EVALUABLE"
