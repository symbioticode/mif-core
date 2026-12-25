from __future__ import annotations

from collections.abc import Mapping

REQUIRED_FOR_TIER_S: frozenset[str] = frozenset(
    {
        "T_SIGNAL_SHAPE_001",
        "T_STABILITY_001",
        "T_RETURN_INTEGRITY_001",
        "T_WALK_FORWARD_001",
        "T_LOOKAHEAD_001",
    }
)


def _item_passed(item: Mapping[str, object]) -> bool:
    status = item.get("status")
    if isinstance(status, str):
        return status == "PASS"
    return item.get("passed", False) is True


def _item_status(item: Mapping[str, object]) -> str:
    status = item.get("status")
    if isinstance(status, str):
        return status
    return "PASS" if item.get("passed", False) is True else "FAIL"


def calculate_tier(
    results: Mapping[str, Mapping[str, object]],
    *,
    coverage: str | None = None,
    dqf_status: str | None = None,
) -> str:
    """Transparent summary tier; T_HANDOFF_001 does not count in the ratio."""
    if not results:
        return "C"
    handoff_result = results.get("T_HANDOFF_001")
    if handoff_result is not None and _item_status(handoff_result) != "PASS":
        return "C"
    lookahead_result = results.get("T_LOOKAHEAD_001")
    if lookahead_result is not None and _item_status(lookahead_result) == "FAIL":
        return "C"
    other = {key: value for key, value in results.items() if key != "T_HANDOFF_001"}
    if not other:
        return "C"
    passed_count = sum(_item_status(item) == "PASS" for item in other.values())
    ratio = passed_count / len(other)
    if (
        ratio == 1.0
        and REQUIRED_FOR_TIER_S.issubset(other)
        and coverage == "FULL"
        and dqf_status == "PASS"
    ):
        return "S"
    if ratio >= 0.80:
        return "A"
    if ratio >= 0.50:
        return "B"
    return "C"
