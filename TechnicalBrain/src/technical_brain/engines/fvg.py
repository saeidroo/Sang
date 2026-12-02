"""Causal Fair Value Gap detection and lifecycle tracking."""

from dataclasses import dataclass
from math import isfinite
import re

from ..contracts import AnalysisRequest, Direction, EngineResult, EngineStatus, Evidence
from ..validation import validate_request


def _timeframe_interval_ms(timeframe: str) -> int | None:
    match = re.fullmatch(r"([1-9][0-9]*)(s|m|h|d|w)", timeframe)
    if not match:
        return None
    amount = int(match.group(1))
    unit_ms = {"s": 1_000, "m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}
    return amount * unit_ms[match.group(2)]


@dataclass(frozen=True)
class FVGZone:
    direction: Direction
    lower: float
    upper: float
    gap_fraction: float
    formed_at_index: int
    formed_at_ms: int
    confirmed_at_index: int
    confirmed_at_ms: int
    touched_at_index: int | None = None
    filled_at_index: int | None = None
    invalidated_at_index: int | None = None


@dataclass(frozen=True)
class FVGAnalysis:
    status: EngineStatus
    direction: Direction
    long_strength: float | None
    short_strength: float | None
    zones: tuple[FVGZone, ...] = ()
    active_zones: tuple[FVGZone, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class FVGEngine:
    """Detect three-candle gaps; lifecycle scans strictly after confirmation."""

    VERSION = "0.1.0"

    def __init__(self, min_gap_fraction: float = 0.0005):
        if isinstance(min_gap_fraction, bool) or not isinstance(min_gap_fraction, (int, float)) or not isfinite(min_gap_fraction) or min_gap_fraction < 0:
            raise ValueError("min_gap_fraction_must_be_finite_non_negative")
        self.min_gap_fraction = float(min_gap_fraction)

    def analyze(self, request: AnalysisRequest) -> FVGAnalysis:
        validation = validate_request(request, min_candles=1)
        if not validation.valid:
            return self._error(validation.errors, validation.warnings)
        candles = request.candles
        if candles[-1].close_time_ms > request.as_of_ms:
            return self._abstain("LATEST_CANDLE_AFTER_AS_OF", validation.warnings)

        zones: list[FVGZone] = []
        interval_ms = _timeframe_interval_ms(request.timeframe)
        if interval_ms is None:
            gap_warning = ("FVG_TIMEFRAME_CONTINUITY_UNVERIFIED",)
        else:
            gap_warning = ()
        for index in range(2, len(candles)):
            first, confirming = candles[index - 2], candles[index]
            if interval_ms is not None and any(
                candles[position].open_time_ms - candles[position - 1].open_time_ms != interval_ms
                for position in (index - 1, index)
            ):
                continue
            bullish_gap = confirming.low - first.high
            bearish_gap = first.low - confirming.high
            if bullish_gap > 0:
                gap_fraction = bullish_gap / confirming.close
                if gap_fraction >= self.min_gap_fraction:
                    zones.append(FVGZone(
                        Direction.LONG, first.high, confirming.low, gap_fraction,
                        index, confirming.close_time_ms, index, confirming.close_time_ms,
                    ))
            if bearish_gap > 0:
                gap_fraction = bearish_gap / confirming.close
                if gap_fraction >= self.min_gap_fraction:
                    zones.append(FVGZone(
                        Direction.SHORT, confirming.high, first.low, gap_fraction,
                        index, confirming.close_time_ms, index, confirming.close_time_ms,
                    ))

        tracked: list[FVGZone] = []
        for zone in zones:
            touched = filled = invalidated = None
            # Never inspect the two formation candles or any earlier history.
            for index in range(zone.confirmed_at_index + 1, len(candles)):
                candle = candles[index]
                if zone.direction == Direction.LONG:
                    intersects = candle.low <= zone.upper and candle.high >= zone.lower
                    if intersects and touched is None:
                        touched = index
                    if candle.close < zone.lower and invalidated is None:
                        invalidated = index
                    elif candle.low <= zone.lower and filled is None:
                        filled = index
                else:
                    intersects = candle.high >= zone.lower and candle.low <= zone.upper
                    if intersects and touched is None:
                        touched = index
                    if candle.close > zone.upper and invalidated is None:
                        invalidated = index
                    elif candle.high >= zone.upper and filled is None:
                        filled = index
                # The first terminal event owns the zone lifecycle. A later
                # close-through cannot retroactively invalidate an already
                # completed fill (and vice versa).
                if filled is not None or invalidated is not None:
                    break
            tracked.append(FVGZone(
                zone.direction, zone.lower, zone.upper, zone.gap_fraction,
                zone.formed_at_index, zone.formed_at_ms,
                zone.confirmed_at_index, zone.confirmed_at_ms,
                touched, filled, invalidated,
            ))

        active = [zone for zone in tracked if zone.filled_at_index is None and zone.invalidated_at_index is None]
        if not active:
            return self._abstain(
                "NO_ACTIVE_FVG_ZONES",
                tuple(dict.fromkeys((*validation.warnings, *gap_warning, "FVG_HISTORY_HAS_NO_UNFILLED_ZONE"))),
                zones=tuple(tracked),
            )

        last = len(candles) - 1
        long_strengths = []
        short_strengths = []
        evidence = []
        for zone in active:
            age = max(0, last - zone.confirmed_at_index)
            freshness = 1.0 / (1.0 + age / 50.0)
            gap_strength = min(1.0, zone.gap_fraction / 0.01)
            strength = max(0.0, min(1.0, freshness * gap_strength))
            (long_strengths if zone.direction == Direction.LONG else short_strengths).append(strength)
            evidence.append(Evidence(
                code="ACTIVE_BULLISH_FVG" if zone.direction == Direction.LONG else "ACTIVE_BEARISH_FVG",
                description="Unfilled fair value gap confirmed at formation candle close",
                direction=zone.direction.value,
                strength=strength,
                group="fvg",
                metadata={
                    "lower": zone.lower, "upper": zone.upper,
                    "gap_fraction": zone.gap_fraction,
                    "formed_at_index": zone.formed_at_index,
                    "confirmed_at_ms": zone.confirmed_at_ms,
                    "touched_at_index": zone.touched_at_index,
                    "age_candles": age,
                },
            ))

        long_vote = max(long_strengths, default=0.0)
        short_vote = max(short_strengths, default=0.0)
        directional = 5.0 * (long_vote - short_vote)
        long_score = max(0.0, min(10.0, 5.0 + directional))
        short_score = max(0.0, min(10.0, 5.0 - directional))
        direction = Direction.LONG if directional > 0.05 else Direction.SHORT if directional < -0.05 else Direction.NEUTRAL
        return FVGAnalysis(
            EngineStatus.VALID, direction, round(long_score, 4), round(short_score, 4),
            tuple(tracked), tuple(active), tuple(evidence), warnings=tuple(dict.fromkeys((*validation.warnings, *gap_warning))),
        )

    def __call__(self, request: AnalysisRequest) -> EngineResult:
        result = self.analyze(request)
        return EngineResult(
            engine="fvg", version=self.VERSION, status=result.status,
            long_strength=result.long_strength, short_strength=result.short_strength,
            evidence=result.evidence, abstain_reason=result.abstain_reason,
            warnings=result.warnings,
        )

    @staticmethod
    def _error(errors, warnings=()):
        return FVGAnalysis(EngineStatus.ERROR, Direction.UNAVAILABLE, None, None, errors=errors, warnings=warnings)

    @staticmethod
    def _abstain(reason, warnings=(), zones=()):
        return FVGAnalysis(EngineStatus.ABSTAIN, Direction.UNAVAILABLE, None, None, zones=zones, abstain_reason=reason, warnings=warnings)
