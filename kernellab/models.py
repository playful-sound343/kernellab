from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# Metrics where a larger value is better. Every other metric ranks lowest-first.
HIGHER_IS_BETTER = frozenset({
    "utilization", "hit_ratio", "throughput", "safe", "safe_processes", "total_meals", "final_count",
})


def better_direction(metric: str) -> str:
    return "higher" if metric in HIGHER_IS_BETTER else "lower"


@dataclass(frozen=True)
class Process:
    pid: str
    arrival: int
    burst: int
    priority: int = 0  # lower number = higher priority

    def __post_init__(self) -> None:
        if self.arrival < 0 or self.burst <= 0:
            raise ValueError("arrival must be non-negative and burst must be positive")


@dataclass
class Event:
    tick: int
    event_type: str
    payload: dict[str, Any]


class EventLog:
    """Ordered trace of what a simulation did."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    def emit(self, tick: int, event_type: str, **payload: Any) -> None:
        self.events.append(Event(tick, event_type, payload))


@dataclass
class SimulationResult:
    module: str
    algorithm: str
    metrics: dict[str, float]
    events: list[Event] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def serializable(self) -> dict[str, Any]:
        return {
            "module": self.module,
            "algorithm": self.algorithm,
            "metrics": self.metrics,
            "events": [asdict(event) for event in self.events],
            "details": self.details,
        }
