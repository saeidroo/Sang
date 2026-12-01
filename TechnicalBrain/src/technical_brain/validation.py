"""Input validation and tolerant preparation of candle batches.

Malformed candles are isolated instead of poisoning an otherwise usable batch.
Only request-level metadata failures or a batch with no usable closed candles
block the pipeline. All dropped/reordered records are surfaced as warnings.
"""

import math
import re
from collections import defaultdict
from dataclasses import dataclass, replace

from .contracts import AnalysisRequest


@dataclass(frozen=True)
class ValidationReport:
    valid: bool
    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    candle_count: int


def _timeframe_duration_ms(timeframe: str) -> int | None:
    """Parse fixed-duration intervals; calendar months are intentionally unsupported."""
    match = re.fullmatch(r"([1-9][0-9]*)(s|m|h|d|w)", timeframe)
    if not match:
        return None
    amount = int(match.group(1))
    unit_ms = {"s": 1_000, "m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}
    return amount * unit_ms[match.group(2)]


def _request_metadata_errors(request: AnalysisRequest) -> list[str]:
    errors: list[str] = []
    if not isinstance(request.symbol, str) or not request.symbol.strip():
        errors.append("SYMBOL_EMPTY")
    if not isinstance(request.timeframe, str) or not request.timeframe.strip():
        errors.append("TIMEFRAME_EMPTY")
    if (
        isinstance(request.as_of_ms, bool)
        or not isinstance(request.as_of_ms, int)
        or request.as_of_ms <= 0
    ):
        errors.append("AS_OF_INVALID")
    return errors


def prepare_request(request: AnalysisRequest) -> tuple[AnalysisRequest | None, ValidationReport]:
    """Sort and filter a batch, retaining valid closed candles where safely possible.

    Policy:
    - Sort out-of-order candles by open time.
    - Collapse byte-for-byte equivalent records sharing an open timestamp; exclude conflicting duplicates.
    - Exclude open/future, malformed OHLCV, invalid timestamp and overlapping candles.
    - Keep gaps and irregular interval spacing with explicit warnings.
    """
    errors = _request_metadata_errors(request)
    if errors:
        return None, ValidationReport(False, tuple(errors), (), 0)

    warnings: list[str] = []
    try:
        source = tuple(request.candles)
    except (TypeError, AttributeError):
        return None, ValidationReport(False, ("CANDLES_INVALID",), (), 0)

    if not source:
        return None, ValidationReport(False, ("NO_CANDLES",), (), 0)

    candidates = []
    invalid_count = 0
    for candle in source:
        fields = ("open_time_ms", "close_time_ms", "open", "high", "low", "close", "volume")
        if any(not hasattr(candle, field) for field in fields):
            invalid_count += 1
            continue
        opened, closed = candle.open_time_ms, candle.close_time_ms
        if (
            isinstance(opened, bool) or not isinstance(opened, int)
            or isinstance(closed, bool) or not isinstance(closed, int)
            or opened < 0 or closed <= opened
        ):
            invalid_count += 1
            continue
        if closed > request.as_of_ms:
            warnings.append("OPEN_OR_FUTURE_CANDLE_EXCLUDED")
            continue

        values = (candle.open, candle.high, candle.low, candle.close, candle.volume)
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in values
        ):
            invalid_count += 1
            continue
        prices = (candle.open, candle.high, candle.low, candle.close)
        if (
            any(value <= 0 for value in prices)
            or candle.low > min(candle.open, candle.close)
            or candle.high < max(candle.open, candle.close)
            or candle.low > candle.high
            or candle.volume < 0
        ):
            invalid_count += 1
            continue
        candidates.append(candle)

    if invalid_count:
        warnings.append(f"INVALID_CANDLES_EXCLUDED:{invalid_count}")

    original_order = [c.open_time_ms for c in candidates]
    candidates.sort(key=lambda candle: candle.open_time_ms)
    if original_order != [c.open_time_ms for c in candidates]:
        warnings.append("CANDLES_REORDERED_BY_OPEN_TIME")

    by_timestamp: dict[int, list] = defaultdict(list)
    for candle in candidates:
        by_timestamp[candle.open_time_ms].append(candle)

    deduplicated = []
    conflicting_duplicate_groups = 0
    collapsed_duplicate_groups = 0
    for stamp, group in by_timestamp.items():
        if len(group) == 1:
            deduplicated.append(group[0])
            continue
        first = group[0]
        same_payload = all(
            (
                item.close_time_ms, item.open, item.high, item.low,
                item.close, item.volume,
            ) == (
                first.close_time_ms, first.open, first.high, first.low,
                first.close, first.volume,
            )
            for item in group[1:]
        )
        if same_payload:
            deduplicated.append(first)
            collapsed_duplicate_groups += 1
        else:
            conflicting_duplicate_groups += 1

    if collapsed_duplicate_groups:
        warnings.append(f"IDENTICAL_DUPLICATE_GROUPS_COLLAPSED:{collapsed_duplicate_groups}")
    if conflicting_duplicate_groups:
        warnings.append(f"CONFLICTING_DUPLICATE_GROUPS_EXCLUDED:{conflicting_duplicate_groups}")
    candidates = sorted(deduplicated, key=lambda candle: candle.open_time_ms)

    non_overlapping = []
    previous_close = None
    for candle in candidates:
        if previous_close is not None and candle.open_time_ms <= previous_close:
            warnings.append("OVERLAPPING_CANDLE_EXCLUDED")
            continue
        non_overlapping.append(candle)
        previous_close = candle.close_time_ms

    interval_ms = _timeframe_duration_ms(request.timeframe)
    if len(non_overlapping) > 1 and interval_ms is None:
        warnings.append("TIMEFRAME_GAP_CHECK_UNSUPPORTED")
    elif interval_ms is not None:
        for index, (previous, current) in enumerate(zip(non_overlapping, non_overlapping[1:]), start=1):
            delta = current.open_time_ms - previous.open_time_ms
            if delta > interval_ms:
                if delta % interval_ms == 0:
                    warnings.append(f"CANDLE_{index}_GAP_DETECTED:{delta // interval_ms - 1}")
                else:
                    warnings.extend((
                        f"CANDLE_{index}_GAP_DETECTED:IRREGULAR",
                        f"CANDLE_{index}_INTERVAL_MISMATCH",
                    ))
            elif delta < interval_ms:
                warnings.append(f"CANDLE_{index}_INTERVAL_SHORTER_THAN_TIMEFRAME")

    if not non_overlapping:
        return None, ValidationReport(
            False, ("NO_USABLE_CLOSED_CANDLES",),
            tuple(dict.fromkeys(warnings)), 0,
        )

    prepared = replace(request, candles=tuple(non_overlapping))
    return prepared, ValidationReport(
        True, (), tuple(dict.fromkeys(warnings)), len(non_overlapping),
    )


def validate_request(request: AnalysisRequest, min_candles: int = 2) -> ValidationReport:
    """Non-mutating strict validator retained for diagnostics and engine contracts."""
    errors = _request_metadata_errors(request)
    if isinstance(min_candles, bool) or not isinstance(min_candles, int) or min_candles < 1:
        errors.append("MIN_CANDLES_INVALID")
        min_candles = 1

    try:
        candles = tuple(request.candles)
    except (TypeError, AttributeError):
        return ValidationReport(False, tuple((*errors, "CANDLES_INVALID")), (), 0)

    if len(candles) < min_candles:
        errors.append("INSUFFICIENT_CANDLES")

    warnings: list[str] = []
    interval_ms = _timeframe_duration_ms(request.timeframe) if isinstance(request.timeframe, str) else None
    if len(candles) > 1 and interval_ms is None:
        warnings.append("TIMEFRAME_GAP_CHECK_UNSUPPORTED")

    previous_open = previous_close = None
    seen_open_times: set[int] = set()
    for index, candle in enumerate(candles):
        prefix = f"CANDLE_{index}"
        fields = ("open_time_ms", "close_time_ms", "open", "high", "low", "close", "volume")
        if any(not hasattr(candle, field) for field in fields):
            errors.append(f"{prefix}_INVALID_OBJECT")
            continue

        opened, closed = candle.open_time_ms, candle.close_time_ms
        if any(isinstance(value, bool) or not isinstance(value, int) for value in (opened, closed)):
            errors.append(f"{prefix}_TIMESTAMP_NON_INTEGER")
        else:
            if opened in seen_open_times:
                errors.append(f"{prefix}_DUPLICATE_TIMESTAMP")
            seen_open_times.add(opened)
            if previous_open is not None and opened <= previous_open:
                errors.append(f"{prefix}_OPEN_TIME_OUT_OF_ORDER")
            if previous_close is not None and closed <= previous_close:
                errors.append(f"{prefix}_CLOSE_TIME_OUT_OF_ORDER")
            if previous_close is not None and opened <= previous_close:
                errors.append(f"{prefix}_CANDLES_OVERLAP")
            if previous_open is not None and interval_ms is not None:
                delta = opened - previous_open
                if delta > interval_ms:
                    warnings.append(
                        f"{prefix}_GAP_DETECTED:{delta // interval_ms - 1}"
                        if delta % interval_ms == 0 else f"{prefix}_GAP_DETECTED:IRREGULAR"
                    )
                elif delta < interval_ms:
                    warnings.append(f"{prefix}_INTERVAL_SHORTER_THAN_TIMEFRAME")
            previous_open, previous_close = opened, closed
            if opened < 0 or closed <= opened:
                errors.append(f"{prefix}_TIMESTAMP_INVALID")
            if isinstance(request.as_of_ms, int) and not isinstance(request.as_of_ms, bool) and closed > request.as_of_ms:
                errors.append(f"{prefix}_FUTURE_OR_OPEN_CANDLE")

        values = (candle.open, candle.high, candle.low, candle.close, candle.volume)
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values):
            errors.append(f"{prefix}_NON_NUMERIC")
            continue
        if any(not math.isfinite(v) for v in values):
            errors.append(f"{prefix}_NON_FINITE")
            continue
        if any(v <= 0 for v in (candle.open, candle.high, candle.low, candle.close)):
            errors.append(f"{prefix}_NON_POSITIVE_PRICE")
        if candle.low > min(candle.open, candle.close):
            errors.append(f"{prefix}_LOW_INCONSISTENT")
        if candle.high < max(candle.open, candle.close):
            errors.append(f"{prefix}_HIGH_INCONSISTENT")
        if candle.low > candle.high:
            errors.append(f"{prefix}_RANGE_INVERTED")
        if candle.volume < 0:
            errors.append(f"{prefix}_NEGATIVE_VOLUME")

    return ValidationReport(not errors, tuple(errors), tuple(warnings), len(candles))
