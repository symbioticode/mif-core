from __future__ import annotations

import numpy as np


def strategy_returns(
    signals: np.ndarray, close: np.ndarray, cost_bps: float = 0.0
) -> tuple[np.ndarray, np.ndarray]:
    """Signal decided at close t is exposed from t to t+1; returns on closes."""
    exposure = np.nan_to_num(np.asarray(signals, dtype="float64"), nan=0.0)[:-1]
    close = np.asarray(close, dtype="float64")
    turnover = np.abs(np.diff(exposure, prepend=0.0))
    returns = (
        exposure * (close[1:] / close[:-1] - 1.0) - turnover * float(cost_bps) / 1e4
    )
    exposure.setflags(write=False)
    returns.setflags(write=False)
    return exposure, returns
