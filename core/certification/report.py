import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CertificationReport:
    strategy_name: str
    tests_run: dict[str, dict[str, Any]]
    status: str
    validity_domain: dict[str, Any]
    tier: str = "C"

    def __post_init__(self) -> None:
        if not isinstance(self.strategy_name, str) or not self.strategy_name:
            raise ValueError("strategy_name must be a non-empty string")
        if self.status not in {"PASS", "FAIL", "NOT_EVALUABLE"}:
            raise ValueError("status must be PASS, FAIL, or NOT_EVALUABLE")
        if self.tier not in {"S", "A", "B", "C"}:
            raise ValueError("tier must be S, A, B, or C")
        if not isinstance(self.tests_run, dict) or not isinstance(
            self.validity_domain, dict
        ):
            raise TypeError("tests_run and validity_domain must be dictionaries")

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_name": self.strategy_name,
            "status": self.status,
            "tests_run": self.tests_run,
            "validity_domain": self.validity_domain,
            "tier": self.tier,
        }

    def to_json(self) -> str:
        """Serialize the report using the stable dictionary representation."""
        return json.dumps(self.to_dict(), default=repr, sort_keys=True)

    def to_text(self) -> str:
        """Render a compact human-readable report without losing test detail."""
        lines = [
            f"Strategy: {self.strategy_name}",
            f"Status: {self.status}  Tier: {self.tier}",
            "Validity: "
            + ", ".join(
                f"{key}={value}" for key, value in self.validity_domain.items()
            ),
            "Tests:",
        ]
        for result in self.tests_run.values():
            line = (
                f"- {result['test_id']} [{result['status']}] {result['test_name']}"
                f" value={result['value']}"
            )
            if result.get("threshold") is not None:
                line += f" threshold={result['threshold']}"
            if result.get("details"):
                line += " details=" + json.dumps(
                    result["details"], default=repr, sort_keys=True
                )
            lines.append(line)
        return "\n".join(lines)
