from __future__ import annotations

import copy
import math
from dataclasses import is_dataclass, replace
from numbers import Real
from typing import Any, cast

import pandas as pd


class HandoffContractError(ValueError):
    """Raised when CORE receives an object outside the DALHandoff contract."""


def with_stream(handoff: Any, stream: pd.DataFrame) -> Any:
    """Return the same handoff carrying another stream."""
    if is_dataclass(handoff):
        return replace(cast(Any, handoff), stream=stream)
    result = copy.copy(handoff)
    result.stream = stream
    return result


def isolated(handoff: Any) -> Any:
    """Handoff for external code: neither its stream nor its DQF report is ours."""
    stream = handoff.stream.copy(deep=True)
    report = copy.deepcopy(handoff.dqf_report)
    if is_dataclass(handoff):
        return replace(cast(Any, handoff), stream=stream, dqf_report=report)
    result = with_stream(handoff, stream)
    result.dqf_report = report
    return result


def validate_dal_handoff(handoff: Any) -> None:
    """Validate the public DALHandoff boundary without importing DAL at runtime."""
    required = (
        "stream",
        "asset_id",
        "calendar",
        "assembly_hash",
        "handoff_timestamp",
        "dal_version",
        "source_manifest",
        "coverage",
        "dqf_status",
        "dqf_mpi",
        "dqf_version",
        "dqf_report",
        "aqi",
    )
    missing = [name for name in required if not hasattr(handoff, name)]
    if missing:
        raise HandoffContractError(f"handoff missing DAL fields: {missing}")
    for name in ("asset_id", "calendar", "assembly_hash", "dal_version", "coverage"):
        if not isinstance(getattr(handoff, name), str) or not getattr(handoff, name):
            raise HandoffContractError(f"handoff {name} must be a non-empty string")
    if not isinstance(handoff.stream, pd.DataFrame):
        raise HandoffContractError("handoff stream must be a pandas DataFrame")
    if not isinstance(handoff.stream.index, pd.DatetimeIndex):
        raise HandoffContractError("handoff stream must have a DatetimeIndex")
    if handoff.stream.empty:
        raise HandoffContractError("handoff stream must not be empty")
    missing_ohlc = [
        column
        for column in ("open", "high", "low", "close")
        if column not in handoff.stream.columns
    ]
    if missing_ohlc:
        raise HandoffContractError(
            f"handoff stream missing OHLC columns: {missing_ohlc}"
        )
    if handoff.dqf_status not in {"PASS", "WARNING"}:
        raise HandoffContractError(f"unsupported dqf_status: {handoff.dqf_status!r}")
    if not isinstance(handoff.source_manifest, tuple) or not handoff.source_manifest:
        raise HandoffContractError("handoff source_manifest must be a non-empty tuple")
    for name in ("aqi", "dqf_mpi"):
        value = getattr(handoff, name)
        if isinstance(value, bool) or not isinstance(value, Real):
            raise HandoffContractError(f"handoff {name} must be numeric")
        normalized = float(value)
        if not math.isfinite(normalized) or not 0.0 <= normalized <= 100.0:
            raise HandoffContractError(f"handoff {name} must be finite and in [0, 100]")
