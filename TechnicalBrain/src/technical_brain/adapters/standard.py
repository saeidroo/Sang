"""Adapter for normalized dictionary-based OHLCV source rows.

This module performs schema conversion only. It does not fetch network data,
guess candle close boundaries, infer timestamp units, or repair missing rows.
"""

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ..contracts import AnalysisRequest, Candle
from ..timestamp import normalize_timestamp
from ..validation import prepare_request


@dataclass(frozen=True)
class AdaptationResult:
    request: AnalysisRequest | None
    accepted_rows: int
    received_rows: int
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def _timestamp_ms(value, numeric_unit: str | None):
    unit = numeric_unit if isinstance(value, int) and not isinstance(value, bool) else None
    return normalize_timestamp(value, numeric_unit=unit)


def _number(value) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        try:
            result = float(value)
        except OverflowError:
            return None
    elif isinstance(value, str):
        try:
            result = float(value.strip())
        except (ValueError, OverflowError):
            return None
    else:
        return None
    return result if math.isfinite(result) else None


def adapt_standard_rows(
    *,
    symbol: str,
    timeframe: str,
    as_of,
    rows: Iterable[Mapping],
    timestamp_unit: str | None = None,
) -> AdaptationResult:
    """Convert explicit OHLCV mappings into a validated AnalysisRequest.

    Required row keys: open_time, close_time, open, high, low, close, volume.
    Numeric timestamps require timestamp_unit='s' or 'ms'. ISO-8601 strings and
    timezone-aware datetime objects carry their own timezone information.
    """
    as_of_result = _timestamp_ms(as_of, timestamp_unit)
    if not as_of_result.valid:
        return AdaptationResult(None, 0, 0, errors=(f"AS_OF_{as_of_result.error}",))
    if not isinstance(symbol, str) or not symbol.strip():
        return AdaptationResult(None, 0, 0, errors=("SYMBOL_EMPTY",))
    if not isinstance(timeframe, str) or not timeframe.strip():
        return AdaptationResult(None, 0, 0, errors=("TIMEFRAME_EMPTY",))

    try:
        source_rows = tuple(rows)
    except TypeError:
        return AdaptationResult(None, 0, 0, errors=("ROWS_NOT_ITERABLE",))

    candles: list[Candle] = []
    warnings: list[str] = []
    for index, row in enumerate(source_rows):
        if not isinstance(row, Mapping):
            warnings.append(f"ROW_{index}_NOT_A_MAPPING")
            continue

        required = ("open_time", "close_time", "open", "high", "low", "close", "volume")
        missing = [key for key in required if key not in row]
        if missing:
            warnings.append(f"ROW_{index}_MISSING_FIELDS:{','.join(missing)}")
            continue

        opened = _timestamp_ms(row["open_time"], timestamp_unit)
        closed = _timestamp_ms(row["close_time"], timestamp_unit)
        if not opened.valid or not closed.valid:
            reason = opened.error if not opened.valid else closed.error
            warnings.append(f"ROW_{index}_TIMESTAMP_INVALID:{reason}")
            continue

        values = {
            key: _number(row[key])
            for key in ("open", "high", "low", "close", "volume")
        }
        invalid_fields = [key for key, value in values.items() if value is None]
        if invalid_fields:
            warnings.append(f"ROW_{index}_NON_NUMERIC:{','.join(invalid_fields)}")
            continue

        candles.append(Candle(
            open_time_ms=opened.epoch_ms,
            close_time_ms=closed.epoch_ms,
            open=values["open"],
            high=values["high"],
            low=values["low"],
            close=values["close"],
            volume=values["volume"],
        ))

    if not candles:
        return AdaptationResult(
            None, 0, len(source_rows), errors=("NO_ADAPTABLE_ROWS",),
            warnings=tuple(warnings),
        )

    request = AnalysisRequest(
        symbol=symbol,
        timeframe=timeframe,
        as_of_ms=as_of_result.epoch_ms,
        candles=tuple(candles),
    )
    prepared, report = prepare_request(request)
    warnings.extend(report.warnings)
    if prepared is None:
        return AdaptationResult(
            None, 0, len(source_rows),
            errors=report.errors,
            warnings=tuple(dict.fromkeys(warnings)),
        )

    return AdaptationResult(
        request=prepared,
        accepted_rows=len(prepared.candles),
        received_rows=len(source_rows),
        warnings=tuple(dict.fromkeys(warnings)),
    )
