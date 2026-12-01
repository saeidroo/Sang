"""Input validation. Invalid data is rejected, never silently repaired."""

from dataclasses import dataclass

from .contracts import AnalysisRequest


@dataclass(frozen=True)
class ValidationReport:
    valid: bool
    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    candle_count: int


def validate_request(request: AnalysisRequest, min_candles: int = 2) -> ValidationReport:
    errors: list[str] = []
    warnings: list[str] = []

    if not request.symbol.strip():
        errors.append("SYMBOL_EMPTY")
    if not request.timeframe.strip():
        errors.append("TIMEFRAME_EMPTY")
    if request.as_of_ms <= 0:
        errors.append("AS_OF_INVALID")
    if len(request.candles) < min_candles:
        errors.append("INSUFFICIENT_CANDLES")

    previous_open: int | None = None
    seen: set[int] = set()
    for index, candle in enumerate(request.candles):
        prefix = f"CANDLE_{index}"
        values = (candle.open, candle.high, candle.low, candle.close, candle.volume)
        if any(not isinstance(value, (int, float)) for value in values):
            errors.append(f"{prefix}_NON_NUMERIC")
            continue
        if any(value != value or abs(value) == float("inf") for value in values):
            errors.append(f"{prefix}_NON_FINITE")
        if candle.open_time_ms in seen:
            errors.append(f"{prefix}_DUPLICATE_TIMESTAMP")
        seen.add(candle.open_time_ms)
        if previous_open is not None and candle.open_time_ms <= previous_open:
            errors.append(f"{prefix}_OUT_OF_ORDER")
        previous_open = candle.open_time_ms
        if candle.open_time_ms < 0 or candle.close_time_ms <= candle.open_time_ms:
            errors.append(f"{prefix}_TIMESTAMP_INVALID")
        if candle.close_time_ms > request.as_of_ms:
            errors.append(f"{prefix}_FUTURE_OR_OPEN_CANDLE")
        if candle.low > min(candle.open, candle.close):
            errors.append(f"{prefix}_LOW_INCONSISTENT")
        if candle.high < max(candle.open, candle.close):
            errors.append(f"{prefix}_HIGH_INCONSISTENT")
        if candle.low > candle.high:
            errors.append(f"{prefix}_RANGE_INVERTED")
        if candle.volume < 0:
            errors.append(f"{prefix}_NEGATIVE_VOLUME")

    return ValidationReport(
        valid=not errors,
        errors=tuple(errors),
        warnings=tuple(warnings),
        candle_count=len(request.candles),
    )
