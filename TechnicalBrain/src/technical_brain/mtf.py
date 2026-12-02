"""Multi-timeframe orchestration with strict closed-candle alignment."""

import re
from dataclasses import dataclass, replace

from .contracts import (
    AnalysisRequest, BrainResult, Direction, EngineResult, EngineStatus, Evidence,
)
from .runner import run_analysis


def _timeframe_ms(value: str) -> int | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"([1-9][0-9]*)(s|m|h|d|w)", value)
    if not match:
        return None
    count = int(match.group(1))
    unit = {"s": 1000, "m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}
    return count * unit[match.group(2)]


@dataclass(frozen=True)
class TimeframeSnapshot:
    timeframe: str
    request: AnalysisRequest
    result: BrainResult


@dataclass(frozen=True)
class MultiTimeframeAnalysis:
    status: EngineStatus
    direction: Direction
    long_strength: float | None
    short_strength: float | None
    coverage: float
    snapshots: tuple[TimeframeSnapshot, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    def to_engine_result(self) -> EngineResult:
        return EngineResult(
            engine="multi_timeframe",
            version="0.1.0",
            status=self.status,
            long_strength=self.long_strength,
            short_strength=self.short_strength,
            evidence=self.evidence,
            abstain_reason=self.abstain_reason,
            warnings=self.warnings,
        )


class MultiTimeframeEngine:
    """Analyze base + higher timeframes using only candles closed by base as_of."""

    VERSION = "0.1.0"

    def __init__(self, min_valid_timeframes: int = 2, min_coverage: float = 0.50):
        if isinstance(min_valid_timeframes, bool) or not isinstance(min_valid_timeframes, int) or min_valid_timeframes < 2:
            raise ValueError("min_valid_timeframes_must_be_at_least_2")
        if isinstance(min_coverage, bool) or not isinstance(min_coverage, (int, float)) or not 0.0 < min_coverage <= 1.0:
            raise ValueError("min_coverage_must_be_between_0_and_1")
        self.min_valid_timeframes = min_valid_timeframes
        self.min_coverage = float(min_coverage)

    def analyze(
        self,
        base_request: AnalysisRequest,
        higher_timeframes: tuple[AnalysisRequest, ...] | list[AnalysisRequest],
    ) -> MultiTimeframeAnalysis:
        if isinstance(base_request.as_of_ms, bool) or not isinstance(base_request.as_of_ms, int) or base_request.as_of_ms <= 0:
            return self._error(("BASE_AS_OF_INVALID",))
        base_duration = _timeframe_ms(base_request.timeframe)
        if base_duration is None:
            return self._error(("BASE_TIMEFRAME_UNSUPPORTED",))
        warnings: list[str] = []
        snapshots: list[TimeframeSnapshot] = []
        seen_timeframes = {base_request.timeframe}

        base_result = run_analysis(base_request)
        snapshots.append(TimeframeSnapshot(base_request.timeframe, base_request, base_result))
        for higher in higher_timeframes:
            if higher.symbol != base_request.symbol:
                warnings.append(f"MTF_SYMBOL_MISMATCH_SKIPPED:{higher.timeframe}")
                continue
            duration = _timeframe_ms(higher.timeframe)
            if duration is None:
                warnings.append(f"MTF_TIMEFRAME_UNSUPPORTED_SKIPPED:{higher.timeframe}")
                continue
            if duration <= base_duration:
                warnings.append(f"MTF_NOT_HIGHER_TIMEFRAME_SKIPPED:{higher.timeframe}")
                continue
            if higher.timeframe in seen_timeframes:
                warnings.append(f"MTF_DUPLICATE_TIMEFRAME_SKIPPED:{higher.timeframe}")
                continue
            seen_timeframes.add(higher.timeframe)

            if isinstance(higher.as_of_ms, bool) or not isinstance(higher.as_of_ms, int) or higher.as_of_ms <= 0:
                warnings.append(f"MTF_INVALID_AS_OF_SKIPPED:{higher.timeframe}")
                continue
            cutoff = min(base_request.as_of_ms, higher.as_of_ms)
            try:
                source_candles = tuple(higher.candles)
            except (TypeError, AttributeError):
                warnings.append(f"MTF_INVALID_CANDLE_COLLECTION_SKIPPED:{higher.timeframe}")
                continue
            closed = tuple(
                candle for candle in source_candles
                if not isinstance(getattr(candle, "close_time_ms", None), bool)
                and isinstance(getattr(candle, "close_time_ms", None), int)
                and candle.close_time_ms <= cutoff
            )
            excluded = len(source_candles) - len(closed)
            if excluded:
                warnings.append(f"MTF_FUTURE_OR_OPEN_CANDLES_EXCLUDED:{higher.timeframe}:{excluded}")
            if not closed:
                warnings.append(f"MTF_NO_CLOSED_CANDLES_SKIPPED:{higher.timeframe}")
                continue
            aligned = replace(higher, as_of_ms=cutoff, candles=closed)
            result = run_analysis(aligned)
            snapshots.append(TimeframeSnapshot(higher.timeframe, aligned, result))

        valid = [
            item for item in snapshots
            if item.result.long_score is not None and item.result.short_score is not None
            and item.result.direction != Direction.UNAVAILABLE
        ]
        coverage = len(valid) / len(snapshots) if snapshots else 0.0
        if len(valid) < self.min_valid_timeframes or coverage < self.min_coverage:
            return MultiTimeframeAnalysis(
                EngineStatus.ABSTAIN, Direction.UNAVAILABLE, None, None,
                round(coverage, 4), tuple(snapshots),
                abstain_reason="INSUFFICIENT_VALID_TIMEFRAME_VOTES",
                warnings=tuple(dict.fromkeys(warnings)),
            )

        long_score = sum(item.result.long_score for item in valid) / len(valid)
        short_score = sum(item.result.short_score for item in valid) / len(valid)
        difference = long_score - short_score
        direction = (
            Direction.LONG if difference >= 0.5
            else Direction.SHORT if difference <= -0.5
            else Direction.NEUTRAL
        )
        evidence = tuple(Evidence(
            code="TIMEFRAME_DIRECTION",
            description=f"Independent {item.timeframe} snapshot direction",
            direction=item.result.direction.value,
            strength=abs(item.result.long_score - item.result.short_score) / 10.0,
            group="multi_timeframe",
            metadata={
                "timeframe": item.timeframe,
                "score": item.result.score,
                "coverage": item.result.coverage,
                "as_of_ms": item.request.as_of_ms,
                "valid_engines": list(item.result.valid_engines),
            },
        ) for item in valid)
        return MultiTimeframeAnalysis(
            EngineStatus.VALID, direction, round(long_score, 4), round(short_score, 4),
            round(coverage, 4), tuple(snapshots), evidence,
            warnings=tuple(dict.fromkeys(warnings)),
        )

    @staticmethod
    def _error(errors, warnings=()):
        return MultiTimeframeAnalysis(
            EngineStatus.ERROR, Direction.UNAVAILABLE, None, None, 0.0,
            errors=errors, warnings=warnings,
        )
