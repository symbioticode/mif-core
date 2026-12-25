from dataclasses import dataclass


@dataclass(frozen=True)
class MetricMetadata:
    """Explicit description of a metric's output and intended domain."""

    name: str
    domain: str
    output_kind: str
    version: str = "0.1.0"
    warmup: int | None = None

    def __post_init__(self) -> None:
        if not all(
            isinstance(value, str)
            for value in (self.name, self.domain, self.output_kind, self.version)
        ):
            raise TypeError("metric metadata fields must be strings")
        if not all((self.name, self.domain, self.version)):
            raise ValueError("metric name, domain, and version are required")
        if self.output_kind not in {"series", "scalar", "signal"}:
            raise ValueError("output_kind must be series, scalar, or signal")
        if self.warmup is not None and (
            isinstance(self.warmup, bool)
            or not isinstance(self.warmup, int)
            or self.warmup < 0
        ):
            raise TypeError("warmup must be a non-negative integer or None")
