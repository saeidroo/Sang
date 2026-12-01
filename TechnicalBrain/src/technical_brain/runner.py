"""Independent orchestration entry point."""

from collections.abc import Callable

from .contracts import AnalysisRequest, BrainResult, EngineResult, EngineStatus
from .scoring import aggregate_results
from .validation import validate_request

Engine = Callable[[AnalysisRequest], EngineResult]


def run_analysis(
    request: AnalysisRequest,
    engines: list[Engine] | None = None,
) -> BrainResult:
    report = validate_request(request)
    if not report.valid:
        return aggregate_results(
            request.symbol, request.timeframe, request.as_of_ms, [],
            min_coverage=1.0, min_valid_engines=1,
        ).__class__(
            symbol=request.symbol,
            timeframe=request.timeframe,
            as_of_ms=request.as_of_ms,
            direction=__import__("technical_brain.contracts", fromlist=["Direction"]).Direction.UNAVAILABLE,
            score=None, long_score=None, short_score=None, coverage=0.0,
            valid_engines=(), abstentions={},
            errors={"input_validation": ",".join(report.errors)},
            evidence=(), warnings=report.warnings,
        )

    results: list[EngineResult] = []
    for engine in engines or []:
        try:
            results.append(engine(request))
        except Exception as exc:  # surfaced as an engine error, not a fabricated score
            results.append(EngineResult(
                engine=getattr(engine, "__name__", engine.__class__.__name__),
                version="unknown",
                status=EngineStatus.ERROR,
                warnings=(f"ENGINE_EXCEPTION:{type(exc).__name__}",),
            ))
    return aggregate_results(request.symbol, request.timeframe, request.as_of_ms, results)
