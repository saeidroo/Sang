"""Stable data contracts for the independent TechnicalBrain."""

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Direction(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"
    NEUTRAL = "NEUTRAL"
    UNAVAILABLE = "UNAVAILABLE"


class EngineStatus(str, Enum):
    VALID = "VALID"
    ABSTAIN = "ABSTAIN"
    ERROR = "ERROR"


@dataclass(frozen=True)
class Candle:
    open_time_ms: int
    close_time_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class AnalysisRequest:
    symbol: str
    timeframe: str
    as_of_ms: int
    candles: tuple[Candle, ...]


@dataclass(frozen=True)
class Evidence:
    code: str
    description: str
    direction: str
    strength: float
    group: str = "general"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EngineResult:
    engine: str
    version: str
    status: EngineStatus
    long_strength: float | None = None
    short_strength: float | None = None
    weight: float = 1.0
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class BrainResult:
    symbol: str
    timeframe: str
    as_of_ms: int
    direction: Direction
    score: float | None
    long_score: float | None
    short_score: float | None
    coverage: float
    valid_engines: tuple[str, ...]
    abstentions: dict[str, str]
    errors: dict[str, str]
    evidence: tuple[Evidence, ...]
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["direction"] = self.direction.value
        payload["evidence"] = [asdict(item) for item in self.evidence]
        return payload
