"""Initial transparent score aggregation; thresholds require later calibration."""

from .contracts import BrainResult, Direction, EngineResult, EngineStatus


def aggregate_results(
    symbol: str,
    timeframe: str,
    as_of_ms: int,
    results: list[EngineResult],
    *,
    min_coverage: float = 0.40,
    min_valid_engines: int = 1,
    direction_margin: float = 0.50,
) -> BrainResult:
    total_weight = sum(max(0.0, item.weight) for item in results)
    valid: list[EngineResult] = []
    invalid_outputs: dict[str, str] = {}
    for item in results:
        if item.status != EngineStatus.VALID:
            continue
        scores_ok = (
            item.long_strength is not None
            and item.short_strength is not None
            and 0.0 <= item.long_strength <= 10.0
            and 0.0 <= item.short_strength <= 10.0
            and item.weight > 0
        )
        if scores_ok:
            valid.append(item)
        else:
            invalid_outputs[item.engine] = "INVALID_SCORE_OR_WEIGHT"

    valid_weight = sum(item.weight for item in valid)
    coverage = valid_weight / total_weight if total_weight > 0 else 0.0

    abstentions = {
        item.engine: item.abstain_reason or "ABSTAINED"
        for item in results if item.status == EngineStatus.ABSTAIN
    }
    errors = {
        item.engine: "ENGINE_ERROR"
        for item in results if item.status == EngineStatus.ERROR
    }
    errors.update(invalid_outputs)

    if len(valid) < min_valid_engines or coverage < min_coverage:
        direction = Direction.UNAVAILABLE
        long_score = short_score = score = None
    else:
        long_score = sum(item.long_strength * item.weight for item in valid) / valid_weight
        short_score = sum(item.short_strength * item.weight for item in valid) / valid_weight
        difference = long_score - short_score
        if difference >= direction_margin:
            direction = Direction.LONG
            score = round(long_score, 2)
        elif difference <= -direction_margin:
            direction = Direction.SHORT
            score = round(short_score, 2)
        else:
            direction = Direction.NEUTRAL
            score = round(max(long_score, short_score), 2)

    evidence = tuple(e for item in valid for e in item.evidence)
    return BrainResult(
        symbol=symbol,
        timeframe=timeframe,
        as_of_ms=as_of_ms,
        direction=direction,
        score=score,
        long_score=round(long_score, 2) if long_score is not None else None,
        short_score=round(short_score, 2) if short_score is not None else None,
        coverage=round(coverage, 4),
        valid_engines=tuple(item.engine for item in valid),
        abstentions=abstentions,
        errors=errors,
        evidence=evidence,
        warnings=tuple(w for item in results for w in item.warnings),
    )
