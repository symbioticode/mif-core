from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TestResult:
    """Versioned machine-readable result for one atomic test."""

    test_id: str
    test_name: str
    category: str
    status: Any
    value: Any
    details: dict[str, Any]
    threshold: Any = None
    schema_version: int = 2

    def __post_init__(self) -> None:
        if not self.test_id or not self.test_name or not self.category:
            raise ValueError("test identity fields are required")
        if isinstance(self.status, bool):
            object.__setattr__(self, "status", "PASS" if self.status else "FAIL")
        if self.status not in {"PASS", "FAIL", "NOT_EVALUABLE"}:
            raise ValueError("status must be PASS, FAIL, or NOT_EVALUABLE")
        if not isinstance(self.details, dict):
            raise TypeError("details must be a dictionary")
        if isinstance(self.schema_version, bool) or not isinstance(
            self.schema_version, int
        ):
            raise TypeError("schema_version must be an integer")
        if self.schema_version != 2:
            raise ValueError("unsupported test result schema version")

    @property
    def passed(self) -> bool:
        return self.status == "PASS"

    def to_dict(self) -> dict[str, Any]:
        severity = {"PASS": "INFO", "FAIL": "ERROR", "NOT_EVALUABLE": "WARNING"}[
            self.status
        ]
        interpretation = {
            "PASS": "Test passed",
            "FAIL": "Test failed",
            "NOT_EVALUABLE": "Test not evaluable",
        }[self.status]
        result = {
            "schema_version": self.schema_version,
            "test_id": self.test_id,
            "test_name": self.test_name,
            "category": self.category,
            "status": self.status,
            "severity": severity,
            "interpretation": interpretation,
            "passed": self.passed,
            "value": self.value,
            "details": self.details,
        }
        if self.threshold is not None:
            result["threshold"] = self.threshold
        return result
