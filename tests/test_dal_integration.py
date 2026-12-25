"""Integration checks against the canonical DAL handoff produced by mif-dal."""

from __future__ import annotations

import unittest

try:
    import pandas as pd
    from dal import DAL, DALConfig
    from dal.adapters.in_memory import InMemorySource
except ImportError:  # optional locally; CI installs mif-dal and its dependencies
    pd = None
    DAL = DALConfig = InMemorySource = None  # type: ignore[assignment]

from core import (
    Certifier,
    StrategyAdapter,
    StrategyMetadata,
    default_catalog,
    validate_dal_handoff,
)


def _frame(dates, start: float = 100.0) -> pd.DataFrame:
    close = [start + i * 0.1 for i in range(len(dates))]
    return pd.DataFrame(
        {
            "open": close,
            "high": [x + 1 for x in close],
            "low": [x - 1 for x in close],
            "close": close,
            "volume": [1000.0] * len(dates),
        },
        index=dates,
    )


@unittest.skipIf(pd is None or DAL is None, "mif-dal dependencies unavailable")
class CanonicalDalIntegrationTests(unittest.TestCase):
    def _handoff(self, *, calendar: str, dates: pd.DatetimeIndex):
        source = InMemorySource("mem", {"X": _frame(dates)})
        dal = DAL(DALConfig(), sources=(source,))
        return dal.get_certified_stream(
            asset_id="X",
            source_preference=["mem"],
            start=str(dates.min().date()),
            end=str(dates.max().date()),
            calendar=calendar,
            timeframe="1D",
            dqf_version_target="2.1.0",
        )

    def test_crypto_handoff_produced_by_real_dal_call(self):
        dates = pd.date_range("2024-01-01", periods=60, freq="D", tz="UTC")
        handoff = self._handoff(calendar="CRYPTO_247", dates=dates)
        validate_dal_handoff(handoff)
        self.assertEqual(handoff.dqf_status, "PASS")
        self.assertEqual(handoff.coverage, "FULL")
        self.assertTrue(handoff.dqf_report.is_certified)

    def test_nyse_equity_handoff_real_sessions_with_dqf_2_1(self):
        from dqf.utils.sessions import WEEKDAY_CLOSURES

        days = pd.bdate_range("2024-01-01", "2024-12-31")
        closed = pd.to_datetime(WEEKDAY_CLOSURES["NYSE"].split(), format="%Y%m%d")
        dates = days.difference(closed).tz_localize("UTC")
        handoff = self._handoff(calendar="NYSE", dates=dates)
        validate_dal_handoff(handoff)
        self.assertEqual(handoff.dqf_status, "PASS")
        self.assertEqual(handoff.coverage, "FULL")
        self.assertTrue(handoff.dqf_report.is_certified)

        class Momentum(StrategyAdapter):
            metadata = StrategyMetadata("m", "medium", "1D", 20, 5, ("equity",))

            def calculate_signals(self, h):
                c = h.stream["close"]
                return (c > c.rolling(5, min_periods=1).mean()).astype(int)

        report = Certifier(default_catalog()).certify(
            Momentum(),
            handoff,
            ["T_HANDOFF_001", "T_SIGNAL_SHAPE_001", "T_RETURN_INTEGRITY_001"],
        )
        self.assertEqual(report.status, "PASS")
        self.assertEqual(report.validity_domain["dqf_mode"], "CERTIFICATION")


if __name__ == "__main__":
    unittest.main()
