"""Strict input validation with candle chronology and timeframe-gap diagnostics."""

import re
from dataclasses import dataclass

from .contracts import AnalysisRequest


@dataclass(frozen=True)
class ValidationReport:
    valid: bool
    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    candle_count: int


def _timeframe_duration_ms(timeframe: str) -> int | None:
    """Parse fixed-duration crypto intervals; calendar months are intentionally unsupported."""
    match = re.fullmatch(r"([1-9][0-9]*)(s|m|h|d|w)", timeframe)
    if not match:
        return None
    amount = int(match.group(1))
    unit_ms = {"s": 1_000, "m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}
    return amount * unit_ms[match.group(2)]


def validate_request(request: AnalysisRequest, min_candles: int = 2) -> ValidationReport:
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(request.symbol, str) or not request.symbol.strip():
        errors.append("SYMBOL_EMPTY")
    if not isinstance(request.timeframe, str) or not request.timeframe.strip():
        errors.append("TIMEFRAME_EMPTY")

    as_of_valid = (
        isinstance(request.as_of_ms, int)
        and not isinstance(request.as_of_ms, bool)
        and request.as_of_ms > 0
    )
    if not as_of_valid:
        errors.append("AS_OF_INVALID")

    if isinstance(min_candles, bool) or not isinstance(min_candles, int) or min_candles < 1:
        errors.append("MIN_CANDLES_INVALID")
        min_candles = 1

    try:
        candles = tuple(request.candles)
    except (TypeError, AttributeError):
        candles = ()
        errors.append("CANDLES_INVALID")

    if len(candles) < min_candles:
        errors.append("INSUFFICIENT_CANDLES")

    interval_ms = _timeframe_duration_ms(request.timeframe) if isinstance(request.timeframe, str) else None
    if len(candles) > 1 and interval_ms is None:
        warnings.append("TIMEFRAME_GAP_CHECK_UNSUPPORTED")

    previous_open: int | None = None
    previous_close: int | None = None
    seen_open_times: set[int] = set()

    for index, candle in enumerate(candles):
        prefix = f"CANDLE_{index}"
        required_fields = (
            "open_time_ms", "close_time_ms", "open", "high",
            "low", "close", "volume",
        )
        if any(not hasattr(candle, field) for field in required_fields):
            errors.append(f"{prefix}_INVALID_OBJECT")
            continue

        open_time = candle.open_time_ms
        close_time = candle.close_time_ms
        timestamps_valid = all(
            isinstance(value, int) and not isinstance(value, bool)
            for value in (open_time, close_time)
        )
        if not timestamps_valid:
            errors.append(f"{prefix}_TIMESTAMP_NON_INTEGER")
        else:
            if open_time in seen_open_times:
                errors.append(f"{prefix}_DUPLICATE_TIMESTAMP")
            seen_open_times.add(open_time)

            if previous_open is not None and open_time <= previous_open:
                errors.append(f"{prefix}_OPEN_TIME_OUT_OF_ORDER")
            if previous_close is not None and close_time <= previous_close:
                errors.append(f"{prefix}_CLOSE_TIME_OUT_OF_ORDER")
            if previous_close is not None and open_time <= previous_close:
                errors.append(f"{prefix}_CANDLES_OVERLAP")

            if previous_open is not None and interval_ms is not None:
                delta = open_time - previous_open
                if delta > interval_ms:
                    if delta % interval_ms == 0:
                        missing = delta // interval_ms - 1
                        warnings.append(f"{prefix}_GAP_DETECTED:{missing}")
                    else:
                        warnings.append(f"{prefix}_GAP_DETECTED:IRREGULAR")
                        warnings.append(f"{prefix}_INTERVAL_MISMATCH")
                elif delta < interval_ms:
                    warnings.append(f"{prefix}_INTERVAL_SHORTER_THAN_TIMEFRAME")

            previous_open = open_time
            previous_close = close_time

            if open_time < 0 or close_time <= open_time:
                errors.append(f"{prefix}_TIMESTAMP_INVALID")
            if as_of_valid and close_time > request.as_of_ms:
                errors.append(f"{prefix}_FUTURE_OR_OPEN_CANDLE")

        values = (candle.open, candle.high, candle.low, candle.close, candle.volume)
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
            errors.append(f"{prefix}_NON_NUMERIC")
            continue
        if any(value != value or abs(value) == float("inf") for value in values):
            errors.append(f"{prefix}_NON_FINITE")
            continue

        prices = (candle.open, candle.high, candle.low, candle.close)
        if any(value <= 0 for value in prices):
            errors.append(f"{prefix}_NON_POSITIVE_PRICE")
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
        candle_count=len(candles),
    )
