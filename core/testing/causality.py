from __future__ import annotations

import numpy as np
import pandas as pd

_PRICES = ["open", "high", "low", "close"]


def as_signals(raw: object, index: pd.Index) -> np.ndarray:
    """0.3.0 signal contract: 1-D, aligned, finite; leading NaN warmup only."""
    if isinstance(raw, (pd.DataFrame, dict, str, bytes)):
        raise TypeError("signals must be one-dimensional")
    if isinstance(raw, pd.Series) and not raw.index.equals(index):
        raise ValueError("signals index must equal the stream index")
    # Private copy: the strategy may keep, and later rewrite, its own array.
    values = np.array(raw, dtype="float64")
    if values.ndim != 1 or len(values) != len(index):
        raise ValueError("signals must hold one value per bar")
    valid = ~np.isnan(values)
    if not valid.any():
        raise ValueError("signals are all NaN")
    if not np.isfinite(values[valid.argmax() :]).all():
        raise ValueError("signals must be finite after the warm-up")
    values.setflags(write=False)
    return values


def _scaled(stream: pd.DataFrame, start: int, factor: float) -> pd.DataFrame:
    """Copy with prices from `start` multiplied; OHLC stays coherent."""
    out = stream.copy()
    out.iloc[start:, out.columns.get_indexer(_PRICES)] *= factor
    return out


def _reshuffled(stream: pd.DataFrame, seed: int) -> pd.DataFrame:
    """Same index, another price and volume trajectory."""
    rng = np.random.default_rng(seed)
    out = stream.copy()
    path = np.exp(rng.normal(0.0, 0.05, len(stream)).cumsum())
    out[_PRICES] = stream[_PRICES].mul(path, axis=0)
    if "volume" in out:
        out["volume"] = rng.permutation(stream["volume"].to_numpy())
    return out


def causality(
    calculate: object,
    stream: pd.DataFrame,
    cuts: int = 12,
    reference: np.ndarray | None = None,
) -> tuple[str, str]:
    """Return (verdict, reason). `calculate` maps a DataFrame to raw signals.

    `reference` holds the signals already used for returns: a strategy that
    answers differently here was not certified on what it is judged on.
    """
    n = len(stream)
    if n < 30:
        return "NOT_EVALUABLE", "insufficient sample"

    def run(data: pd.DataFrame) -> np.ndarray:
        return as_signals(calculate(data), data.index)  # type: ignore[operator]

    def same(a: np.ndarray, b: np.ndarray) -> bool:
        return bool(np.allclose(a, b, rtol=1e-9, atol=1e-9, equal_nan=True))

    full = run(stream.copy())
    if reference is not None and not same(np.asarray(reference), full):
        return "FAIL", "non-deterministic signals: not the ones used for returns"
    if not same(full, run(stream.copy())):
        return "FAIL", "non-deterministic signals"
    early = (1, 2, 5, 10, 20)
    regular = np.linspace(n // 10, n - 1, cuts).astype(int)
    for cut in sorted({*early, *(int(c) for c in regular)}):
        if cut in regular and not same(run(stream.iloc[:cut].copy()), full[:cut]):
            return "FAIL", f"prefix signals change at bar {cut}"
        for factor in (0.5, 2.0):
            if not same(run(_scaled(stream, cut, factor))[:cut], full[:cut]):
                return "FAIL", f"future prices change past signals at bar {cut}"
    if all(same(run(_reshuffled(stream, seed)), full) for seed in range(3)):
        return "NOT_EVALUABLE", "signals do not depend on the data"
    return "PASS", "past signals are stable"
