"""Transparent group-capped score aggregation; thresholds remain uncalibrated."""

from collections import defaultdict
from math import isfinite

from .contracts import BrainResult, Direction, EngineResult, EngineStatus


def _finite_number(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and isfinite(value)


ENGINE_GROUPS = {
    "market_structure": "structure",
    "bos_choch": "structure",
    "trend": "structure",
    "ichimoku": "structure",
    "momentum": "flow",
    "volume": "flow",
    "fvg": "zones",
    "order_block": "zones",
    "supply_demand": "zones",
}


def _group_for(item: EngineResult) -> str:
    if item.engine in ENGINE_GROUPS:
        return ENGINE_GROUPS[item.engine]
    if item.evidence:
        return item.evidence[0].group or item.engine
    return item.engine


def aggregate_results(
    symbol: str,
    timeframe: str,
    as_of_ms: int,
    results: list[EngineResult],
    *,
    min_coverage: float = 0.40,
    min_valid_engines: int = 1,
    direction_margin: float = 0.50,
    group_cap: float = 1.0,
) -> BrainResult:
    if not _finite_number(min_coverage) or not 0.0 <= min_coverage <= 1.0:
        raise ValueError("min_coverage_must_be_between_0_and_1")
    if isinstance(min_valid_engines, bool) or not isinstance(min_valid_engines, int) or min_valid_engines < 1:
        raise ValueError("min_valid_engines_must_be_positive_integer")
    if not _finite_number(direction_margin) or direction_margin < 0:
        raise ValueError("direction_margin_must_be_finite_non_negative")
    if not _finite_number(group_cap) or group_cap <= 0:
        raise ValueError("group_cap_must_be_finite_positive")

    group_totals: dict[str, float] = defaultdict(float)
    for item in results:
        if _finite_number(item.weight) and item.weight > 0:
            group_totals[_group_for(item)] += item.weight

    total_weight = sum(min(total, group_cap) for total in group_totals.values())
    group_scales = {
        group: min(1.0, group_cap / total)
        for group, total in group_totals.items()
        if total > 0
    }

    valid: list[EngineResult] = []
    effective_weights: dict[int, float] = {}
    invalid_outputs: dict[str, str] = {}
    for item in results:
        if item.status != EngineStatus.VALID:
            continue
        scores_ok = (
            item.long_strength is not None
            and item.short_strength is not None
            and _finite_number(item.long_strength)
            and _finite_number(item.short_strength)
            and 0.0 <= item.long_strength <= 10.0
            and 0.0 <= item.short_strength <= 10.0
            and _finite_number(item.weight)
            and item.weight > 0
        )
        if scores_ok:
            valid.append(item)
            effective_weights[id(item)] = item.weight * group_scales[_group_for(item)]
        else:
            invalid_outputs[item.engine] = "INVALID_SCORE_OR_WEIGHT"

    valid_weight = sum(effective_weights.values())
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

    if len(valid) < min_valid_engines or coverage < min_coverage or valid_weight <= 0:
        direction = Direction.UNAVAILABLE
        long_score = short_score = score = None
    else:
        long_score = sum(item.long_strength * effective_weights[id(item)] for item in valid) / valid_weight
        short_score = sum(item.short_strength * effective_weights[id(item)] for item in valid) / valid_weight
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
