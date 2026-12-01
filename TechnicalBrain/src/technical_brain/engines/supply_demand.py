"""Supply/demand zones derived from confirmed swing candle ranges."""

from dataclasses import dataclass

from ..contracts import AnalysisRequest, Direction, EngineResult, EngineStatus, Evidence
from ..validation import validate_request
from .swing import SwingEngine


@dataclass(frozen=True)
class SupplyDemandZone:
    direction: Direction
    lower: float
    upper: float
    pivot_index: int
    formed_at_ms: int
    confirmed_at_index: int
    confirmed_at_ms: int
    touched_at_index: int | None = None
    mitigated_at_index: int | None = None
    invalidated_at_index: int | None = None


@dataclass(frozen=True)
class SupplyDemandAnalysis:
    status: EngineStatus
    direction: Direction
    long_strength: float | None
    short_strength: float | None
    zones: tuple[SupplyDemandZone, ...] = ()
    active_zones: tuple[SupplyDemandZone, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class SupplyDemandEngine:
    """Build demand from confirmed swing-low candles and supply from swing highs."""

    VERSION = "0.1.0"

    def __init__(self, left_bars: int = 3, right_bars: int = 3):
        self.swing_engine = SwingEngine(left_bars, right_bars)

    def analyze(self, request: AnalysisRequest) -> SupplyDemandAnalysis:
        validation = validate_request(request, min_candles=1)
        if not validation.valid:
            return self._error(validation.errors, validation.warnings)
        detection = self.swing_engine.analyze(request)
        if detection.status == EngineStatus.ERROR:
            return self._error(detection.errors, detection.warnings)
        if detection.status == EngineStatus.ABSTAIN:
            return self._abstain(detection.abstain_reason or "SWING_WARMUP_INCOMPLETE", detection.warnings)

        candles = request.candles
        warnings = list(validation.warnings) + list(detection.warnings)
        zones = []
        for swing in detection.swings:
            if (
                swing.confirmed_at_index >= len(candles)
                or swing.confirmed_at_ms != candles[swing.confirmed_at_index].close_time_ms
                or swing.confirmed_at_ms > request.as_of_ms
            ):
                warnings.append("MISALIGNED_OR_FUTURE_SWING_IGNORED")
                continue
            candle = candles[swing.index]
            if swing.kind == "LOW":
                lower, upper, direction = candle.low, min(candle.open, candle.close), Direction.LONG
            elif swing.kind == "HIGH":
                lower, upper, direction = max(candle.open, candle.close), candle.high, Direction.SHORT
            else:
                continue
            if upper <= lower:
                warnings.append("ZERO_WIDTH_SUPPLY_DEMAND_ZONE_IGNORED")
                continue
            touched = mitigated = invalidated = None
            for index in range(swing.confirmed_at_index + 1, len(candles)):
                current = candles[index]
                if direction == Direction.LONG:
                    intersects = current.low <= upper and current.high >= lower
                    if intersects and touched is None:
                        touched = index
                    if current.close < lower and invalidated is None:
                        invalidated = index
                    elif intersects and mitigated is None:
                        mitigated = index
                else:
                    intersects = current.high >= lower and current.low <= upper
                    if intersects and touched is None:
                        touched = index
                    if current.close > upper and invalidated is None:
                        invalidated = index
                    elif intersects and mitigated is None:
                        mitigated = index
                # Keep tracking after first touch so a later close-through is recorded.
            zones.append(SupplyDemandZone(
                direction, lower, upper, swing.index, swing.formed_at_ms,
                swing.confirmed_at_index, swing.confirmed_at_ms,
                touched, mitigated, invalidated,
            ))

        active = [
            zone for zone in zones
            if zone.mitigated_at_index is None and zone.invalidated_at_index is None
        ]
        if not active:
            return self._abstain(
                "NO_UNMITIGATED_SUPPLY_DEMAND_ZONE",
                tuple(dict.fromkeys((*warnings, "SUPPLY_DEMAND_HISTORY_HAS_NO_ACTIVE_ZONE"))),
                tuple(zones),
            )

        last = len(candles) - 1
        long_votes, short_votes, evidence = [], [], []
        for zone in active:
            age = max(0, last - zone.confirmed_at_index)
            freshness = 1.0 / (1.0 + age / 50.0)
            width_fraction = (zone.upper - zone.lower) / candles[zone.pivot_index].close
            width_quality = min(1.0, width_fraction / 0.02)
            strength = max(0.0, min(1.0, freshness * width_quality))
            (long_votes if zone.direction == Direction.LONG else short_votes).append(strength)
            evidence.append(Evidence(
                code="ACTIVE_DEMAND_ZONE" if zone.direction == Direction.LONG else "ACTIVE_SUPPLY_ZONE",
                description="Unmitigated zone from a confirmed swing candle range",
                direction=zone.direction.value,
                strength=strength,
                group="supply_demand",
                metadata={
                    "lower": zone.lower, "upper": zone.upper,
                    "pivot_index": zone.pivot_index,
                    "confirmed_at_index": zone.confirmed_at_index,
                    "confirmed_at_ms": zone.confirmed_at_ms,
                    "age_candles": age,
                },
            ))

        directional = 5.0 * (max(long_votes, default=0.0) - max(short_votes, default=0.0))
        long_score, short_score = 5.0 + directional, 5.0 - directional
        direction = Direction.LONG if directional > 0.05 else Direction.SHORT if directional < -0.05 else Direction.NEUTRAL
        return SupplyDemandAnalysis(
            EngineStatus.VALID, direction, round(long_score, 4), round(short_score, 4),
            tuple(zones), tuple(active), tuple(evidence),
            warnings=tuple(dict.fromkeys(warnings)),
        )

    def __call__(self, request: AnalysisRequest) -> EngineResult:
        result = self.analyze(request)
        return EngineResult(
            engine="supply_demand", version=self.VERSION, status=result.status,
            long_strength=result.long_strength, short_strength=result.short_strength,
            evidence=result.evidence, abstain_reason=result.abstain_reason,
            warnings=result.warnings,
        )

    @staticmethod
    def _error(errors, warnings=()):
        return SupplyDemandAnalysis(EngineStatus.ERROR, Direction.UNAVAILABLE, None, None, errors=errors, warnings=warnings)

    @staticmethod
    def _abstain(reason, warnings=(), zones=()):
        return SupplyDemandAnalysis(EngineStatus.ABSTAIN, Direction.UNAVAILABLE, None, None, zones=zones, abstain_reason=reason, warnings=warnings)
