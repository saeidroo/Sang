"""Causal, timestamp-aligned True Range and Wilder ATR features.

All outputs are computed from the request snapshot only. ATR values are aligned
one-to-one with input candles; warm-up positions are represented by None.
"""

from dataclasses import dataclass

from ..contracts import AnalysisRequest, EngineStatus
from ..validation import validate_request


@dataclass(frozen=True)
class NormalizationResult:
    status: EngineStatus
    true_range: tuple[float, ...]
    atr: tuple[float | None, ...]
    atr_fraction: tuple[float | None, ...]
    timestamps_ms: tuple[int, ...]
    atr_period: int
    abstain_reason: str | None = None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def analyze_normalization(
    request: AnalysisRequest,
    atr_period: int = 14,
) -> NormalizationResult:
    """Calculate True Range, Wilder ATR and ATR/close without future data."""
    empty = NormalizationResult(
        status=EngineStatus.ERROR,
        true_range=(),
        atr=(),
        atr_fraction=(),
        timestamps_ms=(),
        atr_period=atr_period if isinstance(atr_period, int) else 0,
    )
    if isinstance(atr_period, bool) or not isinstance(atr_period, int):
        return NormalizationResult(**{
            **empty.__dict__,
            "errors": ("ATR_PERIOD_MUST_BE_INTEGER",),
        })
    if atr_period < 1 or atr_period > 10000:
        return NormalizationResult(**{
            **empty.__dict__,
            "errors": ("ATR_PERIOD_OUT_OF_RANGE",),
        })

    validation = validate_request(request, min_candles=1)
    if not validation.valid:
        return NormalizationResult(
            status=EngineStatus.ERROR,
            true_range=(),
            atr=(),
            atr_fraction=(),
            timestamps_ms=(),
            atr_period=atr_period,
            errors=validation.errors,
            warnings=validation.warnings,
        )

    candles = request.candles
    for index, candle in enumerate(candles):
        prices = (candle.open, candle.high, candle.low, candle.close)
        if any(isinstance(value, bool) or value <= 0 for value in prices):
            return NormalizationResult(
                status=EngineStatus.ERROR,
                true_range=(),
                atr=(),
                atr_fraction=(),
                timestamps_ms=(),
                atr_period=atr_period,
                errors=(f"CANDLE_{index}_NON_POSITIVE_OR_BOOLEAN_PRICE",),
            )

    ranges: list[float] = []
    for index, candle in enumerate(candles):
        if index == 0:
            value = candle.high - candle.low
        else:
            previous_close = candles[index - 1].close
            value = max(
                candle.high - candle.low,
                abs(candle.high - previous_close),
                abs(candle.low - previous_close),
            )
        ranges.append(float(value))

    atr_values: list[float | None] = [None] * len(candles)
    fraction_values: list[float | None] = [None] * len(candles)
    if len(candles) < atr_period:
        return NormalizationResult(
            status=EngineStatus.ABSTAIN,
            true_range=tuple(ranges),
            atr=tuple(atr_values),
            atr_fraction=tuple(fraction_values),
            timestamps_ms=tuple(c.close_time_ms for c in candles),
            atr_period=atr_period,
            abstain_reason="ATR_WARMUP_INCOMPLETE",
            warnings=validation.warnings,
        )

    # Wilder seed: arithmetic mean of the first N True Range observations.
    seed_index = atr_period - 1
    current_atr = sum(ranges[:atr_period]) / atr_period
    atr_values[seed_index] = current_atr
    fraction_values[seed_index] = current_atr / candles[seed_index].close

    # Wilder recursion uses only the previous ATR and current TR.
    for index in range(atr_period, len(candles)):
        current_atr = (
            current_atr * (atr_period - 1) + ranges[index]
        ) / atr_period
        atr_values[index] = current_atr
        fraction_values[index] = current_atr / candles[index].close

    return NormalizationResult(
        status=EngineStatus.VALID,
        true_range=tuple(ranges),
        atr=tuple(atr_values),
        atr_fraction=tuple(fraction_values),
        timestamps_ms=tuple(c.close_time_ms for c in candles),
        atr_period=atr_period,
        warnings=validation.warnings,
    )
