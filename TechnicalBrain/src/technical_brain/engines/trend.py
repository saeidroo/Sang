"""Causal EMA trend engine with symmetric LONG/SHORT evidence."""

from dataclasses import dataclass
from math import isfinite

from ..contracts import AnalysisRequest, Direction, EngineResult, EngineStatus, Evidence
from ..validation import validate_request


@dataclass(frozen=True)
class TrendAnalysis:
    status: EngineStatus
    direction: Direction
    long_strength: float | None
    short_strength: float | None
    fast_ema: float | None = None
    slow_ema: float | None = None
    fast_slope: float | None = None
    slow_slope: float | None = None
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class TrendEngine:
    """Measures trend from price/EMA location and EMA slopes, never future bars."""

    VERSION = "0.1.0"

    def __init__(self, fast_period: int = 10, slow_period: int = 30, slope_lookback: int = 3):
        for name, value, minimum in (
            ("fast_period", fast_period, 2),
            ("slow_period", slow_period, 3),
            ("slope_lookback", slope_lookback, 1),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum or value > 10000:
                raise ValueError(f"{name}_out_of_range")
        if fast_period >= slow_period:
            raise ValueError("fast_period_must_be_less_than_slow_period")
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.slope_lookback = slope_lookback

    @staticmethod
    def _ema(values: list[float], period: int) -> list[float | None]:
        output: list[float | None] = [None] * len(values)
        if len(values) < period:
            return output
        current = sum(values[:period]) / period
        output[period - 1] = current
        alpha = 2.0 / (period + 1.0)
        for i in range(period, len(values)):
            current = alpha * values[i] + (1.0 - alpha) * current
            output[i] = current
        return output

    def analyze(self, request: AnalysisRequest) -> TrendAnalysis:
        validation = validate_request(request, min_candles=1)
        if not validation.valid:
            return self._error(validation.errors, validation.warnings)
        candles = request.candles
        closes = [c.close for c in candles]
        fast = self._ema(closes, self.fast_period)
        slow = self._ema(closes, self.slow_period)
        last = len(candles) - 1
        needed = max(self.slow_period, self.slope_lookback + 1)
        if last < needed - 1 or fast[last] is None or slow[last] is None:
            return self._abstain("TREND_EMA_WARMUP_INCOMPLETE", validation.warnings)
        if candles[last].close_time_ms > request.as_of_ms:
            return self._abstain("LATEST_CANDLE_AFTER_AS_OF", validation.warnings)
        prior_index = last - self.slope_lookback
        fast_prior, slow_prior = fast[prior_index], slow[prior_index]
        if fast_prior is None or slow_prior is None:
            return self._abstain("TREND_SLOPE_WARMUP_INCOMPLETE", validation.warnings)

        # Normalize distances/slopes by current price, so scores are scale invariant.
        close = closes[last]
        separation = (fast[last] - slow[last]) / close
        fast_slope = (fast[last] - fast_prior) / close
        slow_slope = (slow[last] - slow_prior) / close
        price_position = (close - slow[last]) / close
        components = (separation, fast_slope, slow_slope, price_position)
        if not all(isfinite(x) for x in components):
            return self._error(("NON_FINITE_TREND_FEATURE",), validation.warnings)

        raw = (
            0.35 * separation
            + 0.25 * fast_slope
            + 0.20 * slow_slope
            + 0.20 * price_position
        )
        # Convert normalized trend evidence into a bounded, deliberately uncalibrated score.
        directional = max(-5.0, min(5.0, raw * 1000.0))
        long_strength = max(0.0, min(10.0, 5.0 + directional))
        short_strength = max(0.0, min(10.0, 5.0 - directional))
        direction = Direction.LONG if directional > 0.05 else Direction.SHORT if directional < -0.05 else Direction.NEUTRAL
        evidence = (Evidence(
            code="EMA_TREND",
            description="EMA separation, EMA slopes and close location relative to slow EMA",
            direction=direction.value,
            strength=abs(directional) / 5.0,
            group="trend",
            metadata={
                "fast_period": self.fast_period, "slow_period": self.slow_period,
                "fast_ema": fast[last], "slow_ema": slow[last],
                "fast_slope_fraction": fast_slope, "slow_slope_fraction": slow_slope,
                "close_vs_slow_fraction": price_position,
            },
        ),)
        return TrendAnalysis(
            EngineStatus.VALID, direction, round(long_strength, 4), round(short_strength, 4),
            fast[last], slow[last], fast_slope, slow_slope, evidence,
            warnings=validation.warnings,
        )

    def __call__(self, request: AnalysisRequest) -> EngineResult:
        result = self.analyze(request)
        return EngineResult(
            engine="trend", version=self.VERSION, status=result.status,
            long_strength=result.long_strength, short_strength=result.short_strength,
            evidence=result.evidence, abstain_reason=result.abstain_reason,
            warnings=result.warnings,
        )

    @staticmethod
    def _error(errors, warnings=()):
        return TrendAnalysis(EngineStatus.ERROR, Direction.UNAVAILABLE, None, None, errors=errors, warnings=warnings)

    @staticmethod
    def _abstain(reason, warnings=()):
        return TrendAnalysis(EngineStatus.ABSTAIN, Direction.UNAVAILABLE, None, None, abstain_reason=reason, warnings=warnings)
