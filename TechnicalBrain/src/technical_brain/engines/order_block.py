"""Causal Order Block detection with post-confirmation mitigation lifecycle."""

from dataclasses import dataclass
from math import isfinite
import re

from ..contracts import AnalysisRequest, Direction, EngineResult, EngineStatus, Evidence
from ..validation import validate_request
from .normalization import analyze_normalization


def _timeframe_interval_ms(timeframe: str) -> int | None:
    match = re.fullmatch(r"([1-9][0-9]*)(s|m|h|d|w)", timeframe)
    if not match:
        return None
    amount = int(match.group(1))
    unit_ms = {"s": 1_000, "m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}
    return amount * unit_ms[match.group(2)]


@dataclass(frozen=True)
class OrderBlockZone:
    direction: Direction
    lower: float
    upper: float
    source_index: int
    source_at_ms: int
    confirmed_at_index: int
    confirmed_at_ms: int
    displacement_fraction: float
    touched_at_index: int | None = None
    mitigated_at_index: int | None = None
    invalidated_at_index: int | None = None


@dataclass(frozen=True)
class OrderBlockAnalysis:
    status: EngineStatus
    direction: Direction
    long_strength: float | None
    short_strength: float | None
    zones: tuple[OrderBlockZone, ...] = ()
    active_zones: tuple[OrderBlockZone, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class OrderBlockEngine:
    """Find the last opposite candle before a confirmed displacement."""

    VERSION = "0.1.0"

    def __init__(
        self,
        confirmation_window: int = 3,
        atr_period: int = 14,
        displacement_atr: float = 0.5,
        fallback_displacement_fraction: float = 0.003,
    ):
        if isinstance(confirmation_window, bool) or not isinstance(confirmation_window, int) or confirmation_window < 1 or confirmation_window > 1000:
            raise ValueError("confirmation_window_out_of_range")
        if isinstance(atr_period, bool) or not isinstance(atr_period, int) or atr_period < 1 or atr_period > 10000:
            raise ValueError("atr_period_out_of_range")
        for name, value in (
            ("displacement_atr", displacement_atr),
            ("fallback_displacement_fraction", fallback_displacement_fraction),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value <= 0:
                raise ValueError(f"{name}_must_be_finite_positive")
        self.confirmation_window = confirmation_window
        self.atr_period = atr_period
        self.displacement_atr = float(displacement_atr)
        self.fallback_displacement_fraction = float(fallback_displacement_fraction)

    def analyze(self, request: AnalysisRequest) -> OrderBlockAnalysis:
        validation = validate_request(request, min_candles=1)
        if not validation.valid:
            return self._error(validation.errors, validation.warnings)
        candles = request.candles
        if candles[-1].close_time_ms > request.as_of_ms:
            return self._abstain("LATEST_CANDLE_AFTER_AS_OF", validation.warnings)

        atr = analyze_normalization(request, atr_period=self.atr_period)
        if atr.status == EngineStatus.ERROR:
            return self._error(atr.errors, atr.warnings)
        warnings = list(validation.warnings)
        warnings.extend(atr.warnings)
        zones: list[OrderBlockZone] = []
        used_sources: set[int] = set()
        interval_ms = _timeframe_interval_ms(request.timeframe)
        if interval_ms is None:
            warnings.append("ORDER_BLOCK_TIMEFRAME_CONTINUITY_UNVERIFIED")

        # Each displacement candle selects only the nearest qualifying opposite candle.
        for confirm_index in range(1, len(candles)):
            confirming = candles[confirm_index]
            atr_fraction = atr.atr_fraction[confirm_index] if confirm_index < len(atr.atr_fraction) else None
            if atr_fraction is not None and isfinite(atr_fraction) and atr_fraction > 0:
                buffer = atr_fraction * confirming.close * self.displacement_atr
            else:
                buffer = confirming.close * self.fallback_displacement_fraction
                warnings.append("ORDER_BLOCK_ATR_UNAVAILABLE_RELATIVE_FALLBACK")

            start = max(0, confirm_index - self.confirmation_window)
            candidates = []
            for source_index in range(start, confirm_index):
                if source_index in used_sources:
                    continue
                source = candles[source_index]
                if interval_ms is not None and any(
                    candles[position].open_time_ms - candles[position - 1].open_time_ms != interval_ms
                    for position in range(source_index + 1, confirm_index + 1)
                ):
                    continue
                if source.close > source.open and confirming.close < source.low - buffer:
                    candidates.append((source_index, Direction.SHORT))
                elif source.close < source.open and confirming.close > source.high + buffer:
                    candidates.append((source_index, Direction.LONG))
            if not candidates:
                continue

            source_index, direction = max(candidates, key=lambda item: item[0])
            source = candles[source_index]
            displacement = (
                (confirming.close - source.high) / confirming.close
                if direction == Direction.LONG
                else (source.low - confirming.close) / confirming.close
            )
            zones.append(OrderBlockZone(
                direction, source.low, source.high,
                source_index, source.close_time_ms,
                confirm_index, confirming.close_time_ms,
                displacement,
            ))
            used_sources.add(source_index)

        tracked: list[OrderBlockZone] = []
        for zone in zones:
            touched = mitigated = invalidated = None
            for index in range(zone.confirmed_at_index + 1, len(candles)):
                candle = candles[index]
                if zone.direction == Direction.LONG:
                    intersects = candle.low <= zone.upper and candle.high >= zone.lower
                    if intersects and touched is None:
                        touched = index
                    if candle.close < zone.lower and invalidated is None:
                        invalidated = index
                    elif candle.low <= zone.lower and mitigated is None:
                        mitigated = index
                else:
                    intersects = candle.high >= zone.lower and candle.low <= zone.upper
                    if intersects and touched is None:
                        touched = index
                    if candle.close > zone.upper and invalidated is None:
                        invalidated = index
                    elif candle.high >= zone.upper and mitigated is None:
                        mitigated = index
                # Preserve the first terminal outcome. Later price action
                # cannot rewrite a zone that was already fully mitigated.
                if mitigated is not None or invalidated is not None:
                    break
            tracked.append(OrderBlockZone(
                zone.direction, zone.lower, zone.upper,
                zone.source_index, zone.source_at_ms,
                zone.confirmed_at_index, zone.confirmed_at_ms,
                zone.displacement_fraction, touched, mitigated, invalidated,
            ))

        active = [
            zone for zone in tracked
            if zone.mitigated_at_index is None and zone.invalidated_at_index is None
        ]
        if not active:
            return self._abstain(
                "NO_ACTIVE_ORDER_BLOCK",
                tuple(dict.fromkeys((*warnings, "ORDER_BLOCK_HISTORY_HAS_NO_ACTIVE_ZONE"))),
                zones=tuple(tracked),
            )

        last = len(candles) - 1
        long_votes, short_votes, evidence = [], [], []
        for zone in active:
            age = max(0, last - zone.confirmed_at_index)
            freshness = 1.0 / (1.0 + age / 50.0)
            displacement_strength = min(1.0, abs(zone.displacement_fraction) / 0.02)
            strength = max(0.0, min(1.0, freshness * displacement_strength))
            (long_votes if zone.direction == Direction.LONG else short_votes).append(strength)
            evidence.append(Evidence(
                code="ACTIVE_BULLISH_ORDER_BLOCK" if zone.direction == Direction.LONG else "ACTIVE_BEARISH_ORDER_BLOCK",
                description="Opposite candle followed by confirmed directional displacement",
                direction=zone.direction.value,
                strength=strength,
                group="order_block",
                metadata={
                    "lower": zone.lower, "upper": zone.upper,
                    "source_index": zone.source_index,
                    "confirmed_at_index": zone.confirmed_at_index,
                    "confirmed_at_ms": zone.confirmed_at_ms,
                    "touched_at_index": zone.touched_at_index,
                    "age_candles": age,
                },
            ))

        directional = 5.0 * (max(long_votes, default=0.0) - max(short_votes, default=0.0))
        long_score = max(0.0, min(10.0, 5.0 + directional))
        short_score = max(0.0, min(10.0, 5.0 - directional))
        direction = Direction.LONG if directional > 0.05 else Direction.SHORT if directional < -0.05 else Direction.NEUTRAL
        return OrderBlockAnalysis(
            EngineStatus.VALID, direction, round(long_score, 4), round(short_score, 4),
            tuple(tracked), tuple(active), tuple(evidence),
            warnings=tuple(dict.fromkeys(warnings)),
        )

    def __call__(self, request: AnalysisRequest) -> EngineResult:
        result = self.analyze(request)
        return EngineResult(
            engine="order_block", version=self.VERSION, status=result.status,
            long_strength=result.long_strength, short_strength=result.short_strength,
            evidence=result.evidence, abstain_reason=result.abstain_reason,
            warnings=result.warnings,
        )

    @staticmethod
    def _error(errors, warnings=()):
        return OrderBlockAnalysis(EngineStatus.ERROR, Direction.UNAVAILABLE, None, None, errors=errors, warnings=warnings)

    @staticmethod
    def _abstain(reason, warnings=(), zones=()):
        return OrderBlockAnalysis(EngineStatus.ABSTAIN, Direction.UNAVAILABLE, None, None, zones=zones, abstain_reason=reason, warnings=warnings)
