"""Causal market-structure labels built from confirmed swing points."""

from dataclasses import dataclass
from math import isfinite

from ..contracts import (
    AnalysisRequest, Direction, EngineResult, EngineStatus, Evidence,
)
from ..validation import validate_request
from .context import FeatureContext, build_feature_context
from .swing import SwingDetection, SwingEngine, SwingPoint


@dataclass(frozen=True)
class StructureLabel:
    kind: str
    label: str
    price: float
    previous_price: float
    pivot_index: int
    confirmed_at_index: int
    confirmed_at_ms: int
    normalized_delta_atr: float | None


@dataclass(frozen=True)
class MarketStructureAnalysis:
    status: EngineStatus
    labels: tuple[StructureLabel, ...]
    direction: Direction
    long_strength: float | None
    short_strength: float | None
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class MarketStructureEngine:
    """Classify HH/HL/LH/LL and provide a transparent directional vote.

    ATR is used only to identify near-equal highs/lows. If ATR warm-up is not
    ready at a pivot, exact price comparison is used with an explicit warning.
    """

    VERSION = "0.1.0"

    def __init__(
        self,
        *,
        left_bars: int = 3,
        right_bars: int = 3,
        atr_period: int = 14,
        equal_tolerance_atr: float = 0.10,
    ):
        if isinstance(atr_period, bool) or not isinstance(atr_period, int):
            raise TypeError("atr_period_must_be_integer")
        if atr_period < 1 or atr_period > 10000:
            raise ValueError("atr_period_out_of_range")
        if (
            isinstance(equal_tolerance_atr, bool)
            or not isinstance(equal_tolerance_atr, (int, float))
            or not isfinite(equal_tolerance_atr)
            or equal_tolerance_atr < 0
        ):
            raise ValueError("equal_tolerance_atr_must_be_non_negative")
        self.swing_engine = SwingEngine(left_bars, right_bars)
        self.atr_period = atr_period
        self.equal_tolerance_atr = float(equal_tolerance_atr)

    def analyze(
        self,
        request: AnalysisRequest,
        *,
        swings: SwingDetection | None = None,
        context: FeatureContext | None = None,
    ) -> MarketStructureAnalysis:
        validation = validate_request(request, min_candles=1)
        if not validation.valid:
            return self._error(validation.errors, validation.warnings)

        detection = swings or self.swing_engine.analyze(request)
        if detection.status == EngineStatus.ERROR:
            return self._error(detection.errors, detection.warnings)
        if detection.status == EngineStatus.ABSTAIN:
            return self._abstain(
                detection.abstain_reason or "SWING_ENGINE_ABSTAINED",
                detection.warnings,
            )

        features = context or build_feature_context(
            request,
            atr_period=self.atr_period,
        )
        if features.status == EngineStatus.ERROR:
            return self._error(features.errors, features.warnings)
        expected_timestamps = tuple(candle.close_time_ms for candle in request.candles)
        if len(features.atr_fraction) != len(request.candles):
            return self._error(
                ("FEATURE_CONTEXT_LENGTH_MISMATCH",),
                features.warnings,
            )
        if features.timestamps_ms != expected_timestamps:
            return self._error(
                ("FEATURE_CONTEXT_TIMESTAMP_MISMATCH",),
                features.warnings,
            )

        warnings = list(validation.warnings)
        warnings.extend(detection.warnings)
        warnings.extend(features.warnings)

        confirmed = [
            point for point in detection.swings
            if 0 <= point.index < len(request.candles)
            and point.index <= point.confirmed_at_index < len(request.candles)
            and point.formed_at_ms == request.candles[point.index].close_time_ms
            and point.confirmed_at_ms == request.candles[point.confirmed_at_index].close_time_ms
            and point.confirmed_at_ms <= request.as_of_ms
            and request.candles[point.confirmed_at_index].close_time_ms <= request.as_of_ms
        ]
        confirmed.sort(key=lambda point: (
            point.confirmed_at_ms, point.confirmed_at_index, point.index, point.kind
        ))

        labels: list[StructureLabel] = []
        previous_by_kind: dict[str, SwingPoint] = {}
        for point in confirmed:
            if point.kind not in ("HIGH", "LOW"):
                warnings.append("UNKNOWN_SWING_KIND_IGNORED")
                continue

            previous = previous_by_kind.get(point.kind)
            previous_by_kind[point.kind] = point
            if previous is None:
                continue

            atr_fraction = features.atr_fraction[point.index]
            atr_value = (
                atr_fraction * request.candles[point.index].close
                if atr_fraction is not None else None
            )
            if atr_value is None or not isfinite(atr_value) or atr_value <= 0:
                tolerance = 0.0
                warnings.append("ATR_UNAVAILABLE_EXACT_STRUCTURE_COMPARISON")
                normalized_delta = None
            else:
                tolerance = atr_value * self.equal_tolerance_atr
                normalized_delta = (point.price - previous.price) / atr_value

            delta = point.price - previous.price
            if point.kind == "HIGH":
                label = "HH" if delta > tolerance else "LH" if delta < -tolerance else "EQH"
            else:
                label = "HL" if delta > tolerance else "LL" if delta < -tolerance else "EQL"

            labels.append(StructureLabel(
                kind=point.kind,
                label=label,
                price=point.price,
                previous_price=previous.price,
                pivot_index=point.index,
                confirmed_at_index=point.confirmed_at_index,
                confirmed_at_ms=point.confirmed_at_ms,
                normalized_delta_atr=normalized_delta,
            ))

        if not labels:
            return self._abstain(
                "INSUFFICIENT_CONFIRMED_SWING_COMPARISONS",
                tuple(dict.fromkeys(warnings)),
            )

        bullish = sum(1 for item in labels if item.label in ("HH", "HL"))
        bearish = sum(1 for item in labels if item.label in ("LH", "LL"))
        balance = bullish - bearish
        long_strength = float(max(0, min(10, 5 + balance)))
        short_strength = float(max(0, min(10, 5 - balance)))
        if balance > 0:
            direction = Direction.LONG
        elif balance < 0:
            direction = Direction.SHORT
        else:
            direction = Direction.NEUTRAL

        evidence = tuple(
            Evidence(
                code=item.label,
                description=f"{item.label} confirmed market-structure comparison",
                direction=(
                    "LONG" if item.label in ("HH", "HL")
                    else "SHORT" if item.label in ("LH", "LL")
                    else "NEUTRAL"
                ),
                strength=1.0,
                group="market_structure",
                metadata={
                    "kind": item.kind,
                    "pivot_index": item.pivot_index,
                    "confirmed_at_index": item.confirmed_at_index,
                    "confirmed_at_ms": item.confirmed_at_ms,
                    "price": item.price,
                    "previous_price": item.previous_price,
                    "normalized_delta_atr": item.normalized_delta_atr,
                },
            )
            for item in labels
        )
        return MarketStructureAnalysis(
            status=EngineStatus.VALID,
            labels=tuple(labels),
            direction=direction,
            long_strength=long_strength,
            short_strength=short_strength,
            evidence=evidence,
            warnings=tuple(dict.fromkeys(warnings)),
        )

    def __call__(self, request: AnalysisRequest) -> EngineResult:
        result = self.analyze(request)
        return EngineResult(
            engine="market_structure",
            version=self.VERSION,
            status=result.status,
            long_strength=result.long_strength,
            short_strength=result.short_strength,
            evidence=result.evidence,
            abstain_reason=result.abstain_reason,
            warnings=result.warnings,
        )

    @staticmethod
    def _error(errors: tuple[str, ...], warnings: tuple[str, ...] = ()) -> MarketStructureAnalysis:
        return MarketStructureAnalysis(
            status=EngineStatus.ERROR,
            labels=(),
            direction=Direction.UNAVAILABLE,
            long_strength=None,
            short_strength=None,
            errors=errors,
            warnings=warnings,
        )

    @staticmethod
    def _abstain(reason: str, warnings: tuple[str, ...] = ()) -> MarketStructureAnalysis:
        return MarketStructureAnalysis(
            status=EngineStatus.ABSTAIN,
            labels=(),
            direction=Direction.UNAVAILABLE,
            long_strength=None,
            short_strength=None,
            abstain_reason=reason,
            warnings=warnings,
        )
