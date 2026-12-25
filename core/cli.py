from __future__ import annotations

import argparse
import json
from types import SimpleNamespace

import pandas as pd

from . import (
    Certifier,
    MetricAdapter,
    MetricCertifier,
    MetricMetadata,
    StrategyAdapter,
    StrategyMetadata,
    __version__,
    default_catalog,
)


class _DemoStrategy(StrategyAdapter):
    metadata = StrategyMetadata("demo", "medium", "1D", 20, 5, ("synthetic",))

    def calculate_signals(self, handoff):
        close = handoff.stream["close"]
        return (close.diff().fillna(0) > 0).astype(int).to_numpy()


class _DemoMetric(MetricAdapter):
    metadata = MetricMetadata("demo-mean-price", "performance", "scalar")

    def calculate(self, handoff):
        return float(handoff.stream["close"].mean())


def _demo_handoff():
    index = pd.date_range("2024-01-01", periods=60, freq="D", tz="UTC")
    close = [100.0 + i + (0.4 if i % 3 else -0.2) for i in range(60)]
    stream = pd.DataFrame(
        {
            "open": close,
            "high": [x + 1 for x in close],
            "low": [x - 1 for x in close],
            "close": close,
            "volume": [10.0] * 60,
        },
        index=index,
    )
    return SimpleNamespace(
        stream=stream,
        asset_id="DEMO",
        calendar="CRYPTO_247",
        assembly_hash="a" * 64,
        handoff_timestamp=object(),
        dal_version="0.3.0",
        source_manifest=({"source": "synthetic"},),
        coverage="FULL",
        dqf_status="PASS",
        dqf_mpi=100.0,
        dqf_version="2.1.0",
        dqf_report=SimpleNamespace(mode="CERTIFICATION"),
        aqi=100.0,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mif-core")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("command", choices=("catalog", "demo", "metric-demo"))
    parser.add_argument("--format", choices=("json", "text"), default="json")
    parser.add_argument(
        "--tests",
        help="comma-separated test IDs for the strategy demo (default: all)",
    )
    args = parser.parse_args(argv)
    catalog = default_catalog()
    if args.command == "catalog":
        for definition in catalog.as_dict().values():
            print(f"{definition.id}\t{definition.category}\t{definition.name}")
        return 0
    if args.command == "metric-demo":
        result = MetricCertifier().certify(_DemoMetric(), _demo_handoff())
        if args.format == "text":
            print(f"Metric: {result['metric_name']} v{result['metric_version']}")
            print(f"Status: {result['status']}")
            print(
                "Validity: "
                + ", ".join(
                    f"{key}={value}" for key, value in result["validity_domain"].items()
                )
            )
        else:
            print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    test_ids = (
        [test_id.strip() for test_id in args.tests.split(",") if test_id.strip()]
        if args.tests
        else list(catalog.as_dict())
    )
    try:
        report = Certifier(catalog).certify(_DemoStrategy(), _demo_handoff(), test_ids)
    except KeyError as exc:
        parser.error(f"unknown test ID: {exc.args[0]}")
    if args.format == "text":
        print(report.to_text())
    else:
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    return 0 if report.status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
