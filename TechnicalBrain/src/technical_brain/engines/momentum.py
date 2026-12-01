"""Causal RSI + rate-of-change momentum engine."""

from dataclasses import dataclass
from math import isfinite

from ..contracts import AnalysisRequest, Direction, EngineResult, EngineStatus, Evidence
from ..validation import validate_request


@dataclass(frozen=True)
class MomentumAnalysis:
    status: EngineStatus
    direction: Direction
    long_strength: float | None
    short_strength: float | None
    rsi: float | None = None
    roc: float | None = None
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class MomentumEngine:
    """Uses Wilder RSI and percentage ROC; no candle after as_of is considered."""

    VERSION = "0.1.0"

    def __init__(self, rsi_period: int = 14, roc_period: int = 5):
        for name, value in (("rsi_period", rsi_period), ("roc_period", roc_period)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > 10000:
                raise ValueError(f"{name}_out_of_range")
        self.rsi_period = rsi_period
        self.roc_period = roc_period

    def analyze(self, request: AnalysisRequest) -> MomentumAnalysis:
        validation = validate_request(request, min_candles=1)
        if not validation.valid:
            return self._error(validation.errors, validation.warnings)
        candles = request.candles
        closes = [c.close for c in candles]
        last = len(closes) - 1
        if last < max(self.rsi_period, self.roc_period):
            return self._abstain("MOMENTUM_WARMUP_INCOMPLETE", validation.warnings)
        if candles[last].close_time_ms > request.as_of_ms:
            return self._abstain("LATEST_CANDLE_AFTER_AS_OF", validation.warnings)

        gains = []
        losses = []
        for i in range(1, self.rsi_period + 1):
            change = closes[i] - closes[i - 1]
            gains.append(max(change, 0.0))
            losses.append(max(-change, 0.0))
        avg_gain = sum(gains) / self.rsi_period
        avg_loss = sum(losses) / self.rsi_period
        for i in range(self.rsi_period + 1, last + 1):
            change = closes[i] - closes[i - 1]
            avg_gain = (avg_gain * (self.rsi_period - 1) + max(change, 0.0)) / self.rsi_period
            avg_loss = (avg_loss * (self.rsi_period - 1) + max(-change, 0.0)) / self.rsi_period

        if avg_gain == 0 and avg_loss == 0:
            rsi = 50.0
        elif avg_loss == 0:
            rsi = 100.0
        elif avg_gain == 0:
            rsi = 0.0
        else:
            rs = avg_gain / avg_loss
            rsi = 100.0 - (100.0 / (1.0 + rs))
        roc = (closes[last] / closes[last - self.roc_period] - 1.0) * 100.0
        if not isfinite(rsi) or not isfinite(roc):
            return self._error(("NON_FINITE_MOMENTUM_FEATURE",), validation.warnings)

        # RSI contributes relative to its neutral midpoint; ROC confirms direction.
        raw = (rsi - 50.0) / 50.0 * 0.65 + max(-1.0, min(1.0, roc / 5.0)) * 0.35
        directional = max(-5.0, min(5.0, raw * 5.0))
        long_strength = max(0.0, min(10.0, 5.0 + directional))
        short_strength = max(0.0, min(10.0, 5.0 - directional))
        direction = Direction.LONG if directional > 0.05 else Direction.SHORT if directional < -0.05 else Direction.NEUTRAL
        evidence = (Evidence(
            code="RSI_ROC_MOMENTUM",
            description="Wilder RSI centered at 50 and percentage rate of change",
            direction=direction.value,
            strength=abs(directional) / 5.0,
            group="momentum",
            metadata={"rsi": rsi, "roc_percent": roc, "rsi_period": self.rsi_period, "roc_period": self.roc_period},
        ),)
        return MomentumAnalysis(
            EngineStatus.VALID, direction, round(long_strength, 4), round(short_strength, 4),
            rsi, roc, evidence, warnings=validation.warnings,
        )

    def __call__(self, request: AnalysisRequest) -> EngineResult:
        result = self.analyze(request)
        return EngineResult(
            engine="momentum", version=self.VERSION, status=result.status,
            long_strength=result.long_strength, short_strength=result.short_strength,
            evidence=result.evidence, abstain_reason=result.abstain_reason,
            warnings=result.warnings,
        )

    @staticmethod
    def _error(errors, warnings=()):
        return MomentumAnalysis(EngineStatus.ERROR, Direction.UNAVAILABLE, None, None, errors=errors, warnings=warnings)

    @staticmethod
    def _abstain(reason, warnings=()):
        return MomentumAnalysis(EngineStatus.ABSTAIN, Direction.UNAVAILABLE, None, None, abstain_reason=reason, warnings=warnings)
