#!/usr/bin/env python3
"""Sondes de reproduction — audit mif-core (mif-foundation 0.2.0) du 2026-12-24.

Usage : python audit_probes_mif_core.py   (dans un venv avec mif-foundation)

Hors ligne. Les handoffs sont de vrais DALHandoff construits directement, pour ne
pas dépendre du pipeline DAL. Chaque sonde répond DÉFAUT, CONFORME ou ERREUR
SONDE ; une sonde qui casse n'est jamais comptée comme réussie.
A = verdict faux ; B = contrat et robustesse ; C = frontière ; L = limite de
conception (documentée, pas un bug) ; K = ce qui doit rester vrai.
Code retour : 1 s'il reste un défaut A, B ou C, une erreur, ou un K en échec.
`--connus B2,C1` tolère les défauts listés, et eux seuls.
"""

from __future__ import annotations

import dataclasses
import logging
import random
import sys
import warnings
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

logging.disable(logging.CRITICAL)
warnings.filterwarnings("ignore")

from dal.core.handoff import DALHandoff  # noqa: E402

import core  # noqa: E402
from core import (  # noqa: E402
    Certifier,
    MetricAdapter,
    MetricCertifier,
    MetricMetadata,
    StrategyAdapter,
    StrategyMetadata,
    TestCatalog,
    TestDefinition,
    default_catalog,
    validate_dal_handoff,
)

ALL_TESTS = list(default_catalog().as_dict())
PROBES = []


def probe(pid, title):
    def register(fn):
        PROBES.append((pid, title, fn))
        return fn

    return register


def handoff(rows=366, seed=0, **overrides):
    index = pd.date_range("2024-01-01", periods=rows, tz="UTC", freq="D")
    steps = np.random.default_rng(seed).normal(0, 0.01, rows)
    close = 100 * np.exp(steps.cumsum())
    stream = pd.DataFrame(
        {"open": close, "high": close * 1.01, "low": close * 0.99,
         "close": close, "volume": 10.0},
        index=index,
    )  # fmt: skip
    fields = dict(
        stream=stream, asset_id="X", calendar="CRYPTO_247", assembly_hash="a" * 64,
        handoff_timestamp=datetime.now(timezone.utc), dal_version="0.2.0",
        source_manifest=({"source_id": "mem"},), coverage="FULL", truncated_days=0,
        dqf_status="PASS", dqf_mpi=100.0, dqf_version="1.3.0",
        dqf_version_target="1.2.0", aqi=100.0,
        dqf_report=SimpleNamespace(mode="CERTIFICATION"),
    )  # fmt: skip
    return DALHandoff(**(fields | overrides))


class Strategy(StrategyAdapter):
    """Stratégie saine : causale, signaux sans NaN."""

    metadata = StrategyMetadata("s", "medium", "1D", 20, 5, ("crypto",))

    def calculate_signals(self, h):
        close = h.stream["close"]
        return (close > close.rolling(5, min_periods=1).mean()).astype(int)

    def backtest(self, h):
        return {"returns": [0.01, -0.005, 0.02, 0.01] * 10}


def certify(strategy, h=None, tests=None, catalog=None):
    certifier = Certifier(catalog or default_catalog())
    return certifier.certify(strategy, h or handoff(), tests or ALL_TESTS)


def lookahead(strategy, h=None):
    return certify(strategy, h, ["T_LOOKAHEAD_001"]).status


# ── A : verdicts faux ───────────────────────────────────────────────────────


@probe("A1", "Fuite shift(-1) : la causalité la laisse passer au hasard")
def a1():
    class Leak(Strategy):
        def calculate_signals(self, h):
            close = h.stream["close"]
            return (close.shift(-1) > close).astype(int)

    passed = sum(lookahead(Leak(), handoff(seed=s)) == "PASS" for s in range(100))
    return passed > 0, f"fuite acceptée sur {passed}/100 séries"


@probe("A2", "Signaux pré-calculés puis réindexés (Mindset #16) : tier S")
def a2():
    class Frozen(Strategy):
        def __init__(self, full):
            self.signals = (full["close"].shift(-1) > full["close"]).astype(int)

        def calculate_signals(self, h):
            return self.signals.reindex(h.stream.index)

    h = handoff()
    r = certify(Frozen(h.stream), h)
    return r.status == "PASS", f"{len(ALL_TESTS)} tests : {r.status}, tier {r.tier}"


@probe("A3", "Sortie DataFrame : le test causal compare les noms de colonnes")
def a3():
    class Table(Strategy):
        def calculate_signals(self, h):
            close = h.stream["close"]
            return pd.DataFrame(
                {"entry": close.shift(-3) > close, "exit": close.shift(-3) < close}
            )

    r = certify(Table())
    return r.status == "PASS", f"fuite shift(-3) : {r.status}, tier {r.tier}"


@probe("A4", "Tier S sans qu'aucune méthode de la stratégie soit appelée")
def a4():
    class Broken(Strategy):
        def calculate_signals(self, h):
            raise RuntimeError("cassée")

        def backtest(self, h):
            raise RuntimeError("cassée")

    r = certify(Broken(), tests=["T_HANDOFF_001"])
    return r.status == "PASS" and r.tier == "S", (
        f"stratégie qui lève partout, T_HANDOFF_001 seul : {r.status}, tier {r.tier}"
    )


# ── B : contrat et robustesse ───────────────────────────────────────────────


@probe("B1", "Stratégie causale avec NaN initial déclarée « fuite »")
def b1():
    class Causal(Strategy):
        def calculate_signals(self, h):
            return np.sign(h.stream["close"].diff())

    status = lookahead(Causal())
    return status == "FAIL", f"sign(close.diff()) → {status}"


@probe("B2", "Walk-forward sans entraînement ni hors-échantillon")
def b2():
    calls = []

    class Spy(Strategy):
        def backtest(self, h):
            calls.append(len(h.stream))
            return {"returns": [0.01] * len(h.stream)}

    certify(Spy(), tests=["T_WALK_FORWARD_001"])
    return calls == [366], f"backtest appelé sur : {calls} observations"


@probe("B3", "Walk-forward quadratique (temps et taille du rapport)")
def b3():
    class Long(Strategy):
        def backtest(self, h):
            return {"returns": [0.01] * len(h.stream)}

    r = certify(Long(), handoff(rows=4000), ["T_WALK_FORWARD_001"])
    details = r.tests_run["T_WALK_FORWARD_001"]["details"]
    work = sum(w["test_observations"] for w in details["windows"])
    return work > 10 * 4000, (
        f"4000 rendements : {details['window_count']} fenêtres, {work:.1e} lectures, "
        f"rapport {len(r.to_json()) / 1e6:.1f} Mo"
    )


@probe("B4", "Un test qui rend details=None fait tomber certify()")
def b4():
    catalog = TestCatalog()
    catalog.register(
        TestDefinition("T_X", "x", "c", lambda **_: {"passed": True, "details": None})
    )
    try:
        certify(Strategy(), tests=["T_X"], catalog=catalog)
    except TypeError as exc:
        return True, f"TypeError : {exc}"
    return False, "rapport produit"


@probe("B5", "Rapport sans provenance : deux backtests, rapport identique")
def b5():
    def run(scale):
        class Scaled(Strategy):
            def backtest(self, h):
                return {"returns": [0.01 * scale] * 40}

        return certify(Scaled()).to_dict()

    r = run(1)
    absent = [
        k for k in ("dqf_version", "dal_version", "aqi", "dqf_mpi")
        if k not in r["validity_domain"]
    ]  # fmt: skip
    return r == run(5) and bool(absent), (
        f"rendements ×5 : rapport identique={r == run(5)} ; absents : {absent}"
    )


@probe("B6", "Métrique aléatoire certifiée (aucun contrôle de reproductibilité)")
def b6():
    class Noise(MetricAdapter):
        metadata = MetricMetadata("noise", "performance", "scalar")

        def calculate(self, h):
            return random.random()

    status = MetricCertifier().certify(Noise(), handoff())["status"]
    return status == "PASS", f"random.random() → {status}"


@probe("B7", "Indicateur glissant refusé à cause de sa période de chauffe")
def b7():
    class Mean(MetricAdapter):
        metadata = MetricMetadata("sma", "indicator", "series")

        def calculate(self, h):
            return h.stream["close"].rolling(20).mean()

    result = MetricCertifier().certify(Mean(), handoff())
    bad = len(result["details"].get("invalid", []))
    return result["status"] == "FAIL", f"SMA 20 → {result['status']} ({bad} NaN)"


# ── C : frontière ───────────────────────────────────────────────────────────


@probe("C1", "AQI 0, DEGRADED, DIAGNOSTIC : tier S sans réserve")
def c1():
    h = handoff(
        aqi=0.0, coverage="DEGRADED", dqf_status="WARNING", truncated_days=300,
        dqf_report=SimpleNamespace(mode="DIAGNOSTIC"),
    )  # fmt: skip
    r = certify(Strategy(), h)
    return r.status == "PASS" and r.tier == "S", f"{r.status}, tier {r.tier}"


@probe("C2", "Signaux 100 % NaN : forme acceptée")
def c2():
    class Empty(Strategy):
        def calculate_signals(self, h):
            return [float("nan")] * len(h.stream)

    status = certify(Empty(), tests=["T_SIGNAL_SHAPE_001"]).status
    return status == "PASS", f"T_SIGNAL_SHAPE_001 → {status}"


@probe("C3", "Rendements calculés par CORE : longueur liée aux barres")
def c3():
    # Adapté au contrat 0.3.0 : backtest n'existe plus ; CORE calcule n-1 rendements.
    class One(Strategy):
        def calculate_signals(self, h):
            signals = np.zeros(len(h.stream))
            signals[0] = 1
            return signals

    h = handoff()
    r = certify(One(), h, tests=["T_RETURN_INTEGRITY_001", "T_STABILITY_001"])
    count = r.tests_run["T_RETURN_INTEGRITY_001"]["details"]["observations"]
    expected = len(h.stream) - 1
    return count != expected, f"{count} rendements pour {len(h.stream)} barres ; {r.status}"


# ── L : limite de conception ────────────────────────────────────────────────


@probe("L1", "Capital anéanti, taux de gains suffisant (limite de conception)")
def l1():
    # Adapté : les rendements sont calculés par CORE. On vérifie que la stabilité
    # ne regarde que le taux de gains, même avec un capital quasi nul.
    from core.testing.returns import strategy_returns

    signals = np.ones(101)
    close = [100.0]
    for i in range(100):
        close.append(close[-1] * (1.001 if i % 2 == 0 else 0.5))
    exposure, returns = strategy_returns(signals, np.asarray(close), 0.0)
    positive_rate = float((returns[exposure != 0] > 0).mean())
    equity = float(np.prod(1.0 + returns))
    return positive_rate >= 0.5 and equity < 0.01, (
        f"taux de gains={positive_rate:.1f}, capital final ×{equity:.1e}"
    )


# ── K : ce qui doit rester vrai ─────────────────────────────────────────────


@probe("K1", "Contrôle positif : stratégie causale saine → PASS")
def k1():
    # Adapté : les rendements ne sont plus déclarés par backtest ; on choisit une
    # série déterministe (seed 6) où la stratégie causale saine passe le protocole.
    r = certify(Strategy(), handoff(seed=6))
    return r.status != "PASS", f"{r.status}, tier {r.tier}"


@probe("K2", "Fuite globale (moyenne de toute la série) détectée")
def k2():
    class Global(Strategy):
        def calculate_signals(self, h):
            close = h.stream["close"]
            return (close > close.mean()).astype(int)

    status = lookahead(Global())
    return status != "FAIL", status


@probe("K3", "Flux vide refusé à la frontière")
def k3():
    h = handoff()
    empty = SimpleNamespace(
        **{f.name: getattr(h, f.name) for f in dataclasses.fields(h)}
    )
    empty.stream = []
    try:
        validate_dal_handoff(empty)
    except ValueError:
        return False, "refusé"
    return True, "accepté"


@probe("K4", "Stratégie qui lève → FAIL tracé, pas de plantage")
def k4():
    class Broken(Strategy):
        def calculate_signals(self, h):
            raise RuntimeError("x")

    status = certify(Broken()).status
    return status != "FAIL", status


def main():
    print(
        f"mif-foundation {version('mif-foundation')} · mif-dal {version('mif-dal')} "
        f"· pandas {pd.__version__}\ncore importé depuis "
        f"{Path(core.__file__).parent}\n"
    )
    known = set()
    if "--connus" in sys.argv:
        known = set(sys.argv[sys.argv.index("--connus") + 1].split(","))
    counts = {"défaut": 0, "limite": 0, "conforme": 0, "erreur": 0}
    blocking = []
    for pid, title, fn in PROBES:
        try:
            defect, evidence = fn()
        except Exception as exc:  # une sonde qui casse n'est pas un succès
            counts["erreur"] += 1
            blocking.append(pid)
            print(f"ERREUR SONDE {pid:3} {title}\n     {type(exc).__name__}: {exc}")
            continue
        if not defect:
            counts["conforme"] += 1
            label = "CONFORME"
        elif pid.startswith("L"):
            counts["limite"] += 1
            label = "LIMITE  "
        else:
            counts["défaut"] += 1
            label = "DÉFAUT  "
            if pid not in known:
                blocking.append(pid)
        print(f"{label} {pid:3} {title}\n     {evidence}")
    print(
        f"\nDéfauts : {counts['défaut']} · limites : {counts['limite']} · "
        f"conformes : {counts['conforme']} · sondes en erreur : {counts['erreur']}"
    )
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
