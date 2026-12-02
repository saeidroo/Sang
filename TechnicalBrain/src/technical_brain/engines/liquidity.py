"""Close-confirmed liquidity sweeps beyond confirmed swing liquidity."""

from dataclasses import dataclass
from math import isfinite

from ..contracts import AnalysisRequest, Direction, EngineResult, EngineStatus, Evidence
from ..validation import validate_request
from .normalization import analyze_normalization
from .swing import SwingEngine


@dataclass(frozen=True)
class LiquiditySweep:
    direction: Direction
    liquidity_kind: str
    level_price: float
    extreme_price: float
    sweep_fraction: float
    swing_index: int
    swing_confirmed_at_ms: int
    sweep_index: int
    sweep_at_ms: int


@dataclass(frozen=True)
class LiquidityAnalysis:
    status: EngineStatus
    direction: Direction
    long_strength: float | None
    short_strength: float | None
    sweeps: tuple[LiquiditySweep, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class LiquiditySweepEngine:
    """A sweep requires wick beyond a confirmed level and close back inside."""

    VERSION = "0.1.0"

    def __init__(self, left_bars: int = 3, right_bars: int = 3, atr_period: int = 14, buffer_atr: float = 0.05):
        if isinstance(atr_period, bool) or not isinstance(atr_period, int) or atr_period < 1 or atr_period > 10000:
            raise ValueError("atr_period_out_of_range")
        if isinstance(buffer_atr, bool) or not isinstance(buffer_atr, (int, float)) or not isfinite(buffer_atr) or buffer_atr < 0:
            raise ValueError("buffer_atr_must_be_finite_non_negative")
        self.swing_engine = SwingEngine(left_bars, right_bars)
        self.atr_period = atr_period
        self.buffer_atr = float(buffer_atr)

    def analyze(self, request: AnalysisRequest) -> LiquidityAnalysis:
        validation = validate_request(request, min_candles=1)
        if not validation.valid:
            return self._error(validation.errors, validation.warnings)
        detection = self.swing_engine.analyze(request)
        if detection.status == EngineStatus.ERROR:
            return self._error(detection.errors, detection.warnings)
        if detection.status == EngineStatus.ABSTAIN:
            return self._abstain(detection.abstain_reason or "SWING_WARMUP_INCOMPLETE", detection.warnings)
        atr = analyze_normalization(request, atr_period=self.atr_period)
        if atr.status == EngineStatus.ERROR:
            return self._error(atr.errors, atr.warnings)

        candles = request.candles
        warnings = list(validation.warnings) + list(detection.warnings) + list(atr.warnings)
        events = []
        for swing in detection.swings:
            if (
                swing.confirmed_at_index >= len(candles)
                or swing.index < 0
                or swing.index >= len(candles)
                or swing.formed_at_ms != candles[swing.index].close_time_ms
                or swing.confirmed_at_ms != candles[swing.confirmed_at_index].close_time_ms
                or swing.confirmed_at_ms > request.as_of_ms
            ):
                warnings.append("MISALIGNED_OR_FUTURE_SWING_IGNORED")
                continue
            for index in range(swing.confirmed_at_index + 1, len(candles)):
                candle = candles[index]
                atr_fraction = atr.atr_fraction[index] if index < len(atr.atr_fraction) else None
                if atr_fraction is not None and isfinite(atr_fraction) and atr_fraction > 0:
                    buffer = atr_fraction * candle.close * self.buffer_atr
                else:
                    buffer = 0.0
                    warnings.append("LIQUIDITY_SWEEP_ATR_UNAVAILABLE_EXACT_FALLBACK")
                if swing.kind == "HIGH":
                    # The candle must approach the level from below; a gap-open
                    # already above it is not evidence of a wick sweep through it.
                    swept = candle.open <= swing.price and candle.high > swing.price + buffer and candle.close < swing.price
                    direction = Direction.SHORT
                    extreme = candle.high
                elif swing.kind == "LOW":
                    # The candle must approach the level from above; a gap-open
                    # already below it is not evidence of a wick sweep through it.
                    swept = candle.open >= swing.price and candle.low < swing.price - buffer and candle.close > swing.price
                    direction = Direction.LONG
                    extreme = candle.low
                else:
                    continue
                if swept:
                    events.append(LiquiditySweep(
                        direction, swing.kind, swing.price, extreme,
                        abs(extreme - swing.price) / candle.close,
                        swing.index, swing.confirmed_at_ms, index, candle.close_time_ms,
                    ))
                    break

        # One candle cannot multiply-count several same-direction levels.
        unique = {}
        for event in events:
            key = (event.sweep_index, event.direction)
            previous = unique.get(key)
            if previous is None:
                unique[key] = event
            elif event.direction == Direction.LONG and event.level_price > previous.level_price:
                unique[key] = event
            elif event.direction == Direction.SHORT and event.level_price < previous.level_price:
                unique[key] = event
        events = sorted(unique.values(), key=lambda item: (item.sweep_at_ms, item.direction.value))
        if not events:
            return self._abstain("NO_CONFIRMED_LIQUIDITY_SWEEP", tuple(dict.fromkeys(warnings)))

        last_index = len(candles) - 1
        long_votes = []
        short_votes = []
        evidence_items = []
        for event in events:
            age = max(0, last_index - event.sweep_index)
            freshness = 1.0 / (1.0 + age / 50.0)
            sweep_strength = min(1.0, event.sweep_fraction / 0.01)
            weighted_strength = freshness * sweep_strength
            (long_votes if event.direction == Direction.LONG else short_votes).append(weighted_strength)
            evidence_items.append(Evidence(
                code="LOW_LIQUIDITY_SWEEP" if event.direction == Direction.LONG else "HIGH_LIQUIDITY_SWEEP",
                description="Wick swept a confirmed swing level and candle close returned inside",
                direction=event.direction.value,
                strength=weighted_strength,
                group="liquidity",
                metadata={
                    "level_price": event.level_price,
                    "extreme_price": event.extreme_price,
                    "swing_index": event.swing_index,
                    "swing_confirmed_at_ms": event.swing_confirmed_at_ms,
                    "sweep_index": event.sweep_index,
                    "sweep_at_ms": event.sweep_at_ms,
                    "age_candles": age,
                    "freshness": round(freshness, 6),
                },
            ))
        directional = max(-5.0, min(5.0, sum(long_votes) - sum(short_votes)))
        long_score, short_score = 5.0 + directional, 5.0 - directional
        direction = Direction.LONG if directional > 0.05 else Direction.SHORT if directional < -0.05 else Direction.NEUTRAL
        evidence = tuple(evidence_items)
        return LiquidityAnalysis(
            EngineStatus.VALID, direction, round(long_score, 4), round(short_score, 4),
            tuple(events), evidence, warnings=tuple(dict.fromkeys(warnings)),
        )

    def __call__(self, request: AnalysisRequest) -> EngineResult:
        result = self.analyze(request)
        return EngineResult(
            engine="liquidity_sweep", version=self.VERSION, status=result.status,
            long_strength=result.long_strength, short_strength=result.short_strength,
            evidence=result.evidence, abstain_reason=result.abstain_reason,
            warnings=result.warnings,
        )

    @staticmethod
    def _error(errors, warnings=()):
        return LiquidityAnalysis(EngineStatus.ERROR, Direction.UNAVAILABLE, None, None, errors=errors, warnings=warnings)

    @staticmethod
    def _abstain(reason, warnings=()):
        return LiquidityAnalysis(EngineStatus.ABSTAIN, Direction.UNAVAILABLE, None, None, abstain_reason=reason, warnings=warnings)
