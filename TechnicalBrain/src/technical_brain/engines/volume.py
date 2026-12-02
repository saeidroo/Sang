"""Directional volume-flow engine with optional relative-volume context."""

from dataclasses import dataclass
from math import isfinite
import re

from ..contracts import AnalysisRequest, Direction, EngineResult, EngineStatus, Evidence
from ..validation import validate_request
from .context import build_feature_context


@dataclass(frozen=True)
class VolumeAnalysis:
    status: EngineStatus
    direction: Direction
    long_strength: float | None
    short_strength: float | None
    signed_volume_imbalance: float | None = None
    relative_volume: float | None = None
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class VolumeEngine:
    """Signs each candle's volume by close-to-close direction over a rolling window."""

    VERSION = "0.1.0"

    def __init__(self, lookback: int = 10, relative_volume_period: int = 10):
        for name, value in (("lookback", lookback), ("relative_volume_period", relative_volume_period)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > 10000:
                raise ValueError(f"{name}_out_of_range")
        self.lookback = lookback
        self.relative_volume_period = relative_volume_period

    def analyze(self, request: AnalysisRequest) -> VolumeAnalysis:
        validation = validate_request(request, min_candles=1)
        if not validation.valid:
            return self._error(validation.errors, validation.warnings)
        candles = request.candles
        last = len(candles) - 1
        if candles[last].close_time_ms > request.as_of_ms:
            return self._abstain("LATEST_CANDLE_AFTER_AS_OF", validation.warnings)
        if last < self.lookback:
            return self._abstain("VOLUME_FLOW_WARMUP_INCOMPLETE", validation.warnings)

        signed = 0.0
        total = 0.0
        valid_transitions = 0
        skipped_gap_transitions = 0
        interval_match = re.fullmatch(r"([1-9][0-9]*)(s|m|h|d|w)", request.timeframe)
        interval_ms = None
        if interval_match:
            unit_ms = {"s": 1_000, "m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}
            interval_ms = int(interval_match.group(1)) * unit_ms[interval_match.group(2)]

        for index in range(last - self.lookback + 1, last + 1):
            candle = candles[index]
            previous = candles[index - 1]
            if interval_ms is not None and candle.open_time_ms - previous.open_time_ms != interval_ms:
                skipped_gap_transitions += 1
                continue
            previous_close = previous.close
            if candle.close > previous_close:
                signed += candle.volume
            elif candle.close < previous_close:
                signed -= candle.volume
            total += candle.volume
            valid_transitions += 1

        if skipped_gap_transitions:
            warnings = tuple(dict.fromkeys((
                *validation.warnings,
                f"VOLUME_FLOW_GAP_TRANSITIONS_SKIPPED:{skipped_gap_transitions}",
            )))
        else:
            warnings = validation.warnings
        if valid_transitions == 0:
            return self._abstain("VOLUME_FLOW_NO_CONTIGUOUS_TRANSITIONS", warnings)
        if total <= 0:
            return self._abstain("VOLUME_WINDOW_TOTAL_ZERO", warnings)
        imbalance = signed / total
        if not isfinite(imbalance):
            return self._error(("NON_FINITE_VOLUME_IMBALANCE",), validation.warnings)

        context = build_feature_context(
            request,
            return_volatility_period=2,
            relative_volume_period=self.relative_volume_period,
            atr_period=1,
        )
        relative = context.relative_volume[last] if last < len(context.relative_volume) else None
        warnings = list(warnings)
        warnings.extend(context.warnings)
        if relative is None:
            warnings.append("RELATIVE_VOLUME_UNAVAILABLE_FLOW_ONLY")
        directional = max(-5.0, min(5.0, 5.0 * imbalance))
        long_strength = max(0.0, min(10.0, 5.0 + directional))
        short_strength = max(0.0, min(10.0, 5.0 - directional))
        direction = Direction.LONG if directional > 0.05 else Direction.SHORT if directional < -0.05 else Direction.NEUTRAL
        evidence = (Evidence(
            code="SIGNED_VOLUME_FLOW",
            description="Rolling volume signed by close-to-close price direction",
            direction=direction.value,
            strength=abs(imbalance),
            group="volume",
            metadata={
                "signed_volume_imbalance": imbalance,
                "relative_volume": relative,
                "lookback": self.lookback,
                "valid_transitions": valid_transitions,
                "skipped_gap_transitions": skipped_gap_transitions,
            },
        ),)
        return VolumeAnalysis(
            EngineStatus.VALID, direction, round(long_strength, 4), round(short_strength, 4),
            imbalance, relative, evidence, warnings=tuple(dict.fromkeys(warnings)),
        )

    def __call__(self, request: AnalysisRequest) -> EngineResult:
        result = self.analyze(request)
        return EngineResult(
            engine="volume", version=self.VERSION, status=result.status,
            long_strength=result.long_strength, short_strength=result.short_strength,
            evidence=result.evidence, abstain_reason=result.abstain_reason,
            warnings=result.warnings,
        )

    @staticmethod
    def _error(errors, warnings=()):
        return VolumeAnalysis(EngineStatus.ERROR, Direction.UNAVAILABLE, None, None, errors=errors, warnings=warnings)

    @staticmethod
    def _abstain(reason, warnings=()):
        return VolumeAnalysis(EngineStatus.ABSTAIN, Direction.UNAVAILABLE, None, None, abstain_reason=reason, warnings=warnings)
