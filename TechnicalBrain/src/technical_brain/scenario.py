"""Causal directional scenarios with explicit structural invalidation."""

from dataclasses import dataclass
from math import isfinite

from .contracts import AnalysisRequest, Direction, EngineStatus
from .engines.normalization import analyze_normalization
from .engines.swing import SwingEngine
from .mtf import MultiTimeframeAnalysis
from .validation import prepare_request


@dataclass(frozen=True)
class TechnicalScenario:
    symbol: str
    timeframe: str
    direction: Direction
    created_at_ms: int
    entry_reference: float
    invalidation_price: float
    target_reference: float | None
    risk_distance: float
    reward_distance: float | None
    reward_risk_ratio: float | None
    invalidation_swing_confirmed_at_ms: int
    target_swing_confirmed_at_ms: int | None
    supporting_timeframes: tuple[str, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ScenarioAnalysis:
    status: EngineStatus
    scenario: TechnicalScenario | None
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class ScenarioEngine:
    """Turn an already-valid MTF direction into a conditional scenario.

    The latest closed price is only a reference, not an order instruction.
    Invalidation comes from the latest confirmed opposing swing. A target is
    optional: absence of a visible target does not fabricate one.
    """

    VERSION = "0.1.0"

    def __init__(
        self,
        *,
        left_bars: int = 3,
        right_bars: int = 3,
        atr_period: int = 14,
        invalidation_buffer_atr: float = 0.10,
    ):
        if isinstance(atr_period, bool) or not isinstance(atr_period, int):
            raise TypeError("atr_period_must_be_integer")
        if not 1 <= atr_period <= 10000:
            raise ValueError("atr_period_out_of_range")
        if (
            isinstance(invalidation_buffer_atr, bool)
            or not isinstance(invalidation_buffer_atr, (int, float))
            or not isfinite(invalidation_buffer_atr)
            or invalidation_buffer_atr < 0
        ):
            raise ValueError("invalidation_buffer_atr_must_be_non_negative")
        self.swing_engine = SwingEngine(left_bars, right_bars)
        self.atr_period = atr_period
        self.invalidation_buffer_atr = float(invalidation_buffer_atr)

    def analyze(
        self,
        request: AnalysisRequest,
        mtf: MultiTimeframeAnalysis,
    ) -> ScenarioAnalysis:
        prepared, report = prepare_request(request)
        if prepared is None or not report.valid:
            return ScenarioAnalysis(
                EngineStatus.ERROR, None, errors=report.errors,
                warnings=report.warnings,
            )

        if mtf.status != EngineStatus.VALID:
            return self._abstain("MTF_RESULT_NOT_VALID", report.warnings)
        if mtf.direction not in (Direction.LONG, Direction.SHORT):
            return self._abstain("MTF_DIRECTION_NOT_ACTIONABLE", report.warnings)

        matching_base = [
            item for item in mtf.snapshots
            if item.timeframe == prepared.timeframe
            and item.request.symbol == request.symbol
            and item.request.as_of_ms == request.as_of_ms
            and tuple(item.request.candles) == tuple(request.candles)
        ]
        if not matching_base:
            return self._abstain("MTF_BASE_SNAPSHOT_MISMATCH", report.warnings)

        valid_timeframes = tuple(
            item.timeframe for item in mtf.snapshots
            if item.request.symbol == prepared.symbol
            and item.request.as_of_ms <= prepared.as_of_ms
            and item.result.as_of_ms == item.request.as_of_ms
            and item.result.direction != Direction.UNAVAILABLE
            and item.result.long_score is not None
            and item.result.short_score is not None
        )
        if len(valid_timeframes) < 2:
            return self._abstain("INSUFFICIENT_VALID_TIMEFRAME_SUPPORT", report.warnings)

        swings = self.swing_engine.analyze(prepared)
        if swings.status == EngineStatus.ERROR:
            return ScenarioAnalysis(
                EngineStatus.ERROR, None, errors=swings.errors,
                warnings=tuple(dict.fromkeys((*report.warnings, *swings.warnings))),
            )
        if swings.status != EngineStatus.VALID:
            return self._abstain(
                swings.abstain_reason or "SWING_CONTEXT_UNAVAILABLE",
                tuple(dict.fromkeys((*report.warnings, *swings.warnings))),
            )

        confirmed = [
            point for point in swings.swings
            if point.confirmed_at_index < len(prepared.candles)
            and point.confirmed_at_ms <= prepared.as_of_ms
            and prepared.candles[point.confirmed_at_index].close_time_ms == point.confirmed_at_ms
        ]
        if not confirmed:
            return self._abstain(
                "NO_CONFIRMED_STRUCTURAL_SWING",
                tuple(dict.fromkeys((*report.warnings, *swings.warnings))),
            )

        entry = prepared.candles[-1].close
        norm = analyze_normalization(prepared, atr_period=self.atr_period)
        warnings = list((*report.warnings, *swings.warnings, *norm.warnings))
        atr = norm.atr[-1] if norm.status == EngineStatus.VALID and norm.atr else None
        buffer = atr * self.invalidation_buffer_atr if atr is not None and isfinite(atr) and atr > 0 else 0.0
        if buffer == 0:
            warnings.append("ATR_UNAVAILABLE_OR_ZERO_EXACT_INVALIDATION")

        if mtf.direction == Direction.LONG:
            stops = [point for point in confirmed if point.kind == "LOW" and point.price < entry]
            targets = [point for point in confirmed if point.kind == "HIGH" and point.price > entry]
            if not stops:
                return self._abstain("NO_CONFIRMED_SWING_LOW_BELOW_ENTRY", tuple(dict.fromkeys(warnings)))
            stop = max(stops, key=lambda point: (point.confirmed_at_ms, point.index))
            invalidation = stop.price - buffer
            target = min(targets, key=lambda point: (point.price, -point.confirmed_at_ms)) if targets else None
            risk = entry - invalidation
            reward = target.price - entry if target else None
        else:
            stops = [point for point in confirmed if point.kind == "HIGH" and point.price > entry]
            targets = [point for point in confirmed if point.kind == "LOW" and point.price < entry]
            if not stops:
                return self._abstain("NO_CONFIRMED_SWING_HIGH_ABOVE_ENTRY", tuple(dict.fromkeys(warnings)))
            stop = max(stops, key=lambda point: (point.confirmed_at_ms, point.index))
            invalidation = stop.price + buffer
            target = max(targets, key=lambda point: (point.price, point.confirmed_at_ms)) if targets else None
            risk = invalidation - entry
            reward = entry - target.price if target else None

        if not isfinite(invalidation) or risk <= 0:
            return self._abstain("INVALID_STRUCTURAL_RISK_DISTANCE", tuple(dict.fromkeys(warnings)))
        ratio = reward / risk if reward is not None and reward > 0 else None
        if target is None:
            warnings.append("NO_CONFIRMED_TARGET_LEVEL_AVAILABLE")

        scenario = TechnicalScenario(
            symbol=prepared.symbol,
            timeframe=prepared.timeframe,
            direction=mtf.direction,
            created_at_ms=prepared.candles[-1].close_time_ms,
            entry_reference=entry,
            invalidation_price=invalidation,
            target_reference=target.price if target else None,
            risk_distance=risk,
            reward_distance=reward if reward is not None and reward > 0 else None,
            reward_risk_ratio=ratio,
            invalidation_swing_confirmed_at_ms=stop.confirmed_at_ms,
            target_swing_confirmed_at_ms=target.confirmed_at_ms if target else None,
            supporting_timeframes=valid_timeframes,
            warnings=tuple(dict.fromkeys(warnings)),
        )
        return ScenarioAnalysis(
            EngineStatus.VALID, scenario, warnings=scenario.warnings,
        )

    @staticmethod
    def _abstain(reason: str, warnings=()):
        return ScenarioAnalysis(
            EngineStatus.ABSTAIN, None, abstain_reason=reason,
            warnings=tuple(dict.fromkeys(warnings)),
        )
