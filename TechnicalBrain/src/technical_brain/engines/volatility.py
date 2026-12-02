"""ATR-regime engine: volatility state plus direction only when price agrees."""

from dataclasses import dataclass
from math import isfinite

from ..contracts import AnalysisRequest, Direction, EngineResult, EngineStatus, Evidence
from ..validation import validate_request
from .normalization import analyze_normalization


@dataclass(frozen=True)
class VolatilityAnalysis:
    status: EngineStatus
    direction: Direction
    long_strength: float | None
    short_strength: float | None
    current_atr_fraction: float | None = None
    baseline_atr_fraction: float | None = None
    expansion_ratio: float | None = None
    return_fraction: float | None = None
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class VolatilityEngine:
    """Compare current ATR fraction with prior ATR observations, then use return sign."""

    VERSION = "0.1.0"

    def __init__(self, atr_period: int = 14, baseline_period: int = 20, return_lookback: int = 5):
        for name, value in (("atr_period", atr_period), ("baseline_period", baseline_period), ("return_lookback", return_lookback)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > 10000:
                raise ValueError(f"{name}_out_of_range")
        self.atr_period = atr_period
        self.baseline_period = baseline_period
        self.return_lookback = return_lookback

    def analyze(self, request: AnalysisRequest) -> VolatilityAnalysis:
        validation = validate_request(request, min_candles=1)
        if not validation.valid:
            return self._error(validation.errors, validation.warnings)
        candles = request.candles
        last = len(candles) - 1
        if candles[last].close_time_ms > request.as_of_ms:
            return self._abstain("LATEST_CANDLE_AFTER_AS_OF", validation.warnings)

        atr = analyze_normalization(request, atr_period=self.atr_period)
        if atr.status == EngineStatus.ERROR:
            return self._error(atr.errors, atr.warnings)
        current = atr.atr_fraction[last] if last < len(atr.atr_fraction) else None
        prior = [
            value for value in atr.atr_fraction[max(0, last - self.baseline_period):last]
            if value is not None and isfinite(value) and value > 0
        ]
        if current is None or not isfinite(current) or current <= 0:
            return self._abstain("VOLATILITY_ATR_WARMUP_INCOMPLETE", atr.warnings)
        if len(prior) < self.baseline_period:
            return self._abstain("VOLATILITY_BASELINE_WARMUP_INCOMPLETE", atr.warnings)
        baseline = sum(prior) / len(prior)
        if baseline <= 0 or not isfinite(baseline):
            return self._abstain("VOLATILITY_BASELINE_INVALID", atr.warnings)
        if last < self.return_lookback:
            return self._abstain("VOLATILITY_RETURN_WARMUP_INCOMPLETE", atr.warnings)

        expansion = current / baseline
        return_fraction = candles[last].close / candles[last - self.return_lookback].close - 1.0
        if not all(isfinite(value) for value in (expansion, return_fraction)):
            return self._error(("NON_FINITE_VOLATILITY_FEATURE",), atr.warnings)

        # Expansion alone is not directional. It must agree with price movement.
        if expansion < 1.10 or abs(return_fraction) < 0.001:
            directional = 0.0
        else:
            magnitude = min(1.0, (expansion - 1.10) / 1.40) * min(1.0, abs(return_fraction) / 0.02)
            directional = 5.0 * magnitude * (1.0 if return_fraction > 0 else -1.0)
        long_strength = max(0.0, min(10.0, 5.0 + directional))
        short_strength = max(0.0, min(10.0, 5.0 - directional))
        direction = Direction.LONG if directional > 0.05 else Direction.SHORT if directional < -0.05 else Direction.NEUTRAL
        evidence = (Evidence(
            code="ATR_VOLATILITY_REGIME",
            description="ATR/close expansion relative to prior baseline, direction confirmed by close return",
            direction=direction.value,
            strength=abs(directional) / 5.0,
            group="volatility",
            metadata={
                "atr_fraction": current, "baseline_atr_fraction": baseline,
                "expansion_ratio": expansion, "return_fraction": return_fraction,
                "atr_period": self.atr_period, "baseline_period": self.baseline_period,
            },
        ),)
        return VolatilityAnalysis(
            EngineStatus.VALID, direction, round(long_strength, 4), round(short_strength, 4),
            current, baseline, expansion, return_fraction, evidence, warnings=atr.warnings,
        )

    def __call__(self, request: AnalysisRequest) -> EngineResult:
        result = self.analyze(request)
        return EngineResult(
            engine="volatility", version=self.VERSION, status=result.status,
            long_strength=result.long_strength, short_strength=result.short_strength,
            evidence=result.evidence, abstain_reason=result.abstain_reason,
            warnings=result.warnings,
        )

    @staticmethod
    def _error(errors, warnings=()):
        return VolatilityAnalysis(EngineStatus.ERROR, Direction.UNAVAILABLE, None, None, errors=errors, warnings=warnings)

    @staticmethod
    def _abstain(reason, warnings=()):
        return VolatilityAnalysis(EngineStatus.ABSTAIN, Direction.UNAVAILABLE, None, None, abstain_reason=reason, warnings=warnings)
