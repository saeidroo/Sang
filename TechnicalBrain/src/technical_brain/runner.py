"""Independent orchestration entry point."""

from collections.abc import Callable
from dataclasses import replace

from .contracts import AnalysisRequest, BrainResult, Direction, EngineResult, EngineStatus
from .scoring import aggregate_results
from .validation import validate_request

Engine = Callable[[AnalysisRequest], EngineResult]


def run_analysis(
    request: AnalysisRequest,
    engines: list[Engine] | None = None,
) -> BrainResult:
    # Admission is deliberately permissive: one well-formed candle is enough
    # to enter the pipeline. Individual engines own their own warm-up needs and
    # must abstain when their indicator history is insufficient.
    report = validate_request(request, min_candles=1)
    if not report.valid:
        return BrainResult(
            symbol=request.symbol,
            timeframe=request.timeframe,
            as_of_ms=request.as_of_ms,
            direction=Direction.UNAVAILABLE,
            score=None,
            long_score=None,
            short_score=None,
            coverage=0.0,
            valid_engines=(),
            abstentions={},
            errors={"input_validation": ",".join(report.errors)},
            evidence=(),
            warnings=report.warnings,
        )

    results: list[EngineResult] = []
    for engine in engines or []:
        try:
            result = engine(request)
            if not isinstance(result, EngineResult):
                raise TypeError("ENGINE_MUST_RETURN_EngineResult")
            results.append(result)
        except Exception as exc:  # errors are recorded, never converted into scores
            results.append(EngineResult(
                engine=getattr(engine, "__name__", engine.__class__.__name__),
                version="unknown",
                status=EngineStatus.ERROR,
                warnings=(f"ENGINE_EXCEPTION:{type(exc).__name__}",),
            ))
    aggregated = aggregate_results(request.symbol, request.timeframe, request.as_of_ms, results)
    return replace(
        aggregated,
        warnings=tuple(dict.fromkeys((*report.warnings, *aggregated.warnings))),
    )
