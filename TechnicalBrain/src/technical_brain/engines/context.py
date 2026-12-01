"""Shared causal feature context for downstream technical engines."""

from dataclasses import dataclass
from math import isfinite, log, sqrt

from ..contracts import AnalysisRequest, EngineStatus
from ..validation import validate_request
from .normalization import analyze_normalization


@dataclass(frozen=True)
class FeatureContext:
    status: EngineStatus
    timestamps_ms: tuple[int, ...]
    simple_return: tuple[float | None, ...]
    log_return: tuple[float | None, ...]
    rolling_return_volatility: tuple[float | None, ...]
    relative_volume: tuple[float | None, ...]
    atr_fraction: tuple[float | None, ...]
    return_volatility_period: int
    relative_volume_period: int
    atr_period: int
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def build_feature_context(
    request: AnalysisRequest,
    *,
    return_volatility_period: int = 20,
    relative_volume_period: int = 20,
    atr_period: int = 14,
) -> FeatureContext:
    """Build index-aligned features using only candles available at each index."""
    periods = (
        ("RETURN_VOLATILITY_PERIOD", return_volatility_period, 2),
        ("RELATIVE_VOLUME_PERIOD", relative_volume_period, 1),
        ("ATR_PERIOD", atr_period, 1),
    )
    for name, period, minimum in periods:
        if isinstance(period, bool) or not isinstance(period, int):
            return FeatureContext(
                EngineStatus.ERROR, (), (), (), (), (), (),
                return_volatility_period, relative_volume_period, atr_period,
                errors=(f"{name}_MUST_BE_INTEGER",),
            )
        if period < minimum or period > 10000:
            return FeatureContext(
                EngineStatus.ERROR, (), (), (), (), (), (),
                return_volatility_period, relative_volume_period, atr_period,
                errors=(f"{name}_OUT_OF_RANGE",),
            )

    validation = validate_request(request, min_candles=1)
    if not validation.valid:
        return FeatureContext(
            EngineStatus.ERROR, (), (), (), (), (), (),
            return_volatility_period, relative_volume_period, atr_period,
            errors=validation.errors,
            warnings=validation.warnings,
        )

    candles = request.candles
    count = len(candles)
    simple_returns: list[float | None] = [None] * count
    log_returns: list[float | None] = [None] * count
    volatility: list[float | None] = [None] * count
    relative_volume: list[float | None] = [None] * count
    warnings = list(validation.warnings)

    for index in range(1, count):
        previous_close = candles[index - 1].close
        current_close = candles[index].close
        simple_returns[index] = current_close / previous_close - 1.0
        log_returns[index] = log(current_close / previous_close)

    # Population standard deviation of the latest N log returns, ending at t.
    for index in range(return_volatility_period, count):
        window = log_returns[index - return_volatility_period + 1:index + 1]
        if any(value is None for value in window):
            continue
        values = [float(value) for value in window]
        mean = sum(values) / return_volatility_period
        variance = sum((value - mean) ** 2 for value in values) / return_volatility_period
        volatility[index] = sqrt(variance)

    # Current volume divided by the mean of the N prior candles (not including t).
    for index in range(relative_volume_period, count):
        baseline = [candles[j].volume for j in range(index - relative_volume_period, index)]
        mean_volume = sum(baseline) / relative_volume_period
        if mean_volume <= 0:
            warnings.append(f"CANDLE_{index}_RELATIVE_VOLUME_BASELINE_ZERO")
            continue
        relative_volume[index] = candles[index].volume / mean_volume

    atr = analyze_normalization(request, atr_period=atr_period)
    if atr.status == EngineStatus.ERROR:
        return FeatureContext(
            EngineStatus.ERROR, (), (), (), (), (), (),
            return_volatility_period, relative_volume_period, atr_period,
            errors=atr.errors,
            warnings=tuple(dict.fromkeys((*warnings, *atr.warnings))),
        )

    atr_values = atr.atr_fraction
    any_feature = any(value is not None for value in simple_returns[1:])
    any_feature = any_feature or any(value is not None for value in volatility)
    any_feature = any_feature or any(value is not None for value in relative_volume)
    any_feature = any_feature or any(value is not None for value in atr_values)

    return FeatureContext(
        status=EngineStatus.VALID if any_feature else EngineStatus.ABSTAIN,
        timestamps_ms=tuple(c.close_time_ms for c in candles),
        simple_return=tuple(simple_returns),
        log_return=tuple(log_returns),
        rolling_return_volatility=tuple(volatility),
        relative_volume=tuple(relative_volume),
        atr_fraction=atr_values,
        return_volatility_period=return_volatility_period,
        relative_volume_period=relative_volume_period,
        atr_period=atr_period,
        abstain_reason=None if any_feature else "FEATURE_WARMUP_INCOMPLETE",
        warnings=tuple(dict.fromkeys((*warnings, *atr.warnings))),
    )
