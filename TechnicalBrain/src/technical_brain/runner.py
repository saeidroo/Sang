"""Independent orchestration entry point."""

from collections.abc import Callable
from dataclasses import replace

from .contracts import AnalysisRequest, BrainResult, Direction, EngineResult, EngineStatus
from .registry import build_default_engines
from .scoring import aggregate_results
from .validation import prepare_request

Engine = Callable[[AnalysisRequest], EngineResult]


def run_analysis(
    request: AnalysisRequest,
    engines: list[Engine] | None = None,
) -> BrainResult:
    # Keep usable closed candles flowing. Per-engine warm-up remains local to
    # each engine; malformed/open records are excluded with explicit warnings.
    prepared, report = prepare_request(request)
    if prepared is None or not report.valid:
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

    # None means use the complete independent registry; [] explicitly disables all engines.
    selected_engines = build_default_engines() if engines is None else engines
    results: list[EngineResult] = []
    for engine in selected_engines:
        try:
            result = engine(prepared)
            if not isinstance(result, EngineResult):
                raise TypeError("ENGINE_MUST_RETURN_EngineResult")
            results.append(result)
        except Exception as exc:
            results.append(EngineResult(
                engine=getattr(engine, "__name__", engine.__class__.__name__),
                version="unknown",
                status=EngineStatus.ERROR,
                warnings=(f"ENGINE_EXCEPTION:{type(exc).__name__}",),
            ))
    aggregated = aggregate_results(
        prepared.symbol, prepared.timeframe, prepared.as_of_ms, results
    )
    return replace(
        aggregated,
        warnings=tuple(dict.fromkeys((*report.warnings, *aggregated.warnings))),
    )
