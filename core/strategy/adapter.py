from abc import ABC, abstractmethod
from typing import Any

from .metadata import StrategyMetadata


class StrategyAdapter(ABC):
    """Minimal strategy boundary consumed by the certification engine."""

    metadata: StrategyMetadata

    @abstractmethod
    def calculate_signals(self, handoff: Any) -> Any:
        """Calculate one-dimensional signals aligned with the handoff stream index."""
