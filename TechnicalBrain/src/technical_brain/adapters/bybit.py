"""Historical Bybit V5 OHLCV adapter.

Uses the public market-data REST endpoint only. The requested category is
explicit so Spot, linear and inverse candles can never be silently mixed.
No credentials, WebSockets, orders, or parent-app integration are used.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ..contracts import AnalysisRequest
from .standard import adapt_standard_rows

_BASE_URL = "https://api.bybit.com"
_INTERVALS = {
    "1": ("1m", 60_000),
    "3": ("3m", 180_000),
    "5": ("5m", 300_000),
    "15": ("15m", 900_000),
    "30": ("30m", 1_800_000),
    "60": ("1h", 3_600_000),
    "120": ("2h", 7_200_000),
    "240": ("4h", 14_400_000),
    "360": ("6h", 21_600_000),
    "720": ("12h", 43_200_000),
    "D": ("1d", 86_400_000),
    "W": ("1w", 604_800_000),
}
_CATEGORIES = {"spot", "linear", "inverse"}


class BybitProviderError(RuntimeError):
    """A bounded, source-specific Bybit REST failure."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class BybitFetchResult:
    request: AnalysisRequest | None
    provider: str
    market_type: str
    symbol: str
    timeframe: str
    start_time_ms: int
    end_time_ms: int
    received_rows: int
    accepted_rows: int
    pages: int
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def _http_get(url: str, params: dict, timeout: float):
    request = Request(
        f"{url}?{urlencode(params)}",
        headers={"Accept": "application/json", "User-Agent": "TechnicalBrain/0.1"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            detail = exc.read(512).decode("utf-8", errors="replace")
        except Exception:
            detail = "response body unavailable"
        raise BybitProviderError(
            f"BYBIT_HTTP_{exc.code}:{detail}", status_code=exc.code
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise BybitProviderError(
            f"BYBIT_NETWORK_ERROR:{type(exc).__name__}"
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BybitProviderError("BYBIT_RESPONSE_NOT_VALID_JSON") from exc


def fetch_bybit_ohlcv(
    *,
    symbol: str,
    timeframe: str,
    category: str,
    start_time_ms: int,
    end_time_ms: int,
    as_of_ms: int,
    limit: int = 1000,
    timeout: float = 10.0,
    max_retries: int = 2,
    backoff_seconds: float = 0.5,
    transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> BybitFetchResult:
    """Fetch historical Bybit candles, paging backward over the requested window.

    Bybit returns klines in descending start-time order. Pages are traversed
    backward using the oldest open time minus one millisecond as the next end.
    Monthly candles are deliberately unsupported because the core validator
    currently models fixed-duration intervals only.
    """
    normalized_symbol = symbol.strip().upper() if isinstance(symbol, str) else ""
    normalized_category = category.strip().lower() if isinstance(category, str) else ""
    if not normalized_symbol:
        return _failure(symbol, normalized_category, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if normalized_category not in _CATEGORIES:
        return _failure(normalized_symbol, normalized_category, timeframe, start_time_ms, end_time_ms, "BYBIT_CATEGORY_UNSUPPORTED")
    if timeframe not in _INTERVALS:
        return _failure(normalized_symbol, normalized_category, timeframe, start_time_ms, end_time_ms, "BYBIT_INTERVAL_UNSUPPORTED")

    integer_values = (start_time_ms, end_time_ms, as_of_ms, limit, max_retries)
    if any(isinstance(value, bool) or not isinstance(value, int) for value in integer_values):
        return _failure(normalized_symbol, normalized_category, timeframe, start_time_ms, end_time_ms, "REQUEST_PARAMETERS_INVALID")
    if start_time_ms <= 0 or end_time_ms < start_time_ms or as_of_ms <= 0:
        return _failure(normalized_symbol, normalized_category, timeframe, start_time_ms, end_time_ms, "TIME_WINDOW_INVALID")
    if (
        not 1 <= limit <= 1000 or max_retries < 0
        or isinstance(timeout, bool) or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout) or timeout <= 0
        or isinstance(backoff_seconds, bool) or not isinstance(backoff_seconds, (int, float))
        or not math.isfinite(backoff_seconds) or backoff_seconds < 0
    ):
        return _failure(normalized_symbol, normalized_category, timeframe, start_time_ms, end_time_ms, "REQUEST_LIMITS_INVALID")

    effective_end = min(end_time_ms, as_of_ms)
    if effective_end < start_time_ms:
        return _failure(normalized_symbol, normalized_category, timeframe, start_time_ms, effective_end, "AS_OF_BEFORE_WINDOW_START")

    canonical_timeframe, interval_ms = _INTERVALS[timeframe]
    get = transport or _http_get
    cursor_end = effective_end
    raw_rows = []
    received_rows = 0
    pages = 0
    warnings = []

    while cursor_end >= start_time_ms:
        params = {
            "category": normalized_category,
            "symbol": normalized_symbol,
            "interval": timeframe,
            "start": start_time_ms,
            "end": cursor_end,
            "limit": limit,
        }
        payload = None
        for attempt in range(max_retries + 1):
            try:
                payload = get(f"{_BASE_URL}/v5/market/kline", params, timeout)
                if isinstance(payload, dict) and str(payload.get("retCode")) == "10006":
                    if attempt < max_retries:
                        sleep(backoff_seconds * (2 ** attempt))
                        continue
                    return _failure(
                        normalized_symbol, normalized_category, timeframe,
                        start_time_ms, effective_end, "BYBIT_API_10006:rate limit",
                        received_rows=received_rows, pages=pages, warnings=warnings,
                    )
                break
            except BybitProviderError as exc:
                retryable = (
                    exc.status_code == 429
                    or (exc.status_code is not None and 500 <= exc.status_code < 600)
                    or exc.status_code is None
                )
                if not retryable or attempt >= max_retries:
                    return _failure(
                        normalized_symbol, normalized_category, timeframe,
                        start_time_ms, effective_end, str(exc),
                        received_rows=received_rows, pages=pages, warnings=warnings,
                    )
                sleep(backoff_seconds * (2 ** attempt))
            except Exception as exc:
                return _failure(
                    normalized_symbol, normalized_category, timeframe,
                    start_time_ms, effective_end,
                    f"BYBIT_TRANSPORT_ERROR:{type(exc).__name__}",
                    received_rows=received_rows, pages=pages, warnings=warnings,
                )

        if not isinstance(payload, dict):
            return _failure(normalized_symbol, normalized_category, timeframe, start_time_ms, effective_end,
                            "BYBIT_RESPONSE_SHAPE_INVALID", received_rows=received_rows, pages=pages, warnings=warnings)
        ret_code = payload.get("retCode")
        if isinstance(ret_code, bool) or ret_code != 0:
            message = str(payload.get("retMsg", "unknown provider error"))
            return _failure(
                normalized_symbol, normalized_category, timeframe, start_time_ms,
                effective_end, f"BYBIT_API_{ret_code}:{message}",
                received_rows=received_rows, pages=pages, warnings=warnings,
            )

        result = payload.get("result")
        if isinstance(result, dict):
            response_symbol = result.get("symbol")
            response_category = result.get("category")
            if response_symbol is not None and str(response_symbol).upper() != normalized_symbol:
                return _failure(
                    normalized_symbol, normalized_category, timeframe, start_time_ms,
                    effective_end, "BYBIT_RESPONSE_SYMBOL_MISMATCH",
                    received_rows=received_rows, pages=pages, warnings=warnings,
                )
            if response_category is not None and str(response_category).lower() != normalized_category:
                return _failure(
                    normalized_symbol, normalized_category, timeframe, start_time_ms,
                    effective_end, "BYBIT_RESPONSE_CATEGORY_MISMATCH",
                    received_rows=received_rows, pages=pages, warnings=warnings,
                )
        rows = result.get("list") if isinstance(result, dict) else None
        if not isinstance(rows, list):
            return _failure(normalized_symbol, normalized_category, timeframe, start_time_ms, effective_end,
                            "BYBIT_RESPONSE_LIST_INVALID", received_rows=received_rows, pages=pages, warnings=warnings)

        pages += 1
        received_rows += len(rows)
        if not rows:
            break

        page_open_times = []
        for row_index, row in enumerate(rows):
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                warnings.append(f"BYBIT_ROW_MALFORMED:PAGE_{pages}_ROW_{row_index}")
                continue
            try:
                raw_opened = row[0]
                if isinstance(raw_opened, bool) or not (
                    isinstance(raw_opened, int)
                    or (isinstance(raw_opened, str) and raw_opened.isdigit())
                ):
                    raise ValueError
                opened = int(raw_opened)
                if opened < 0:
                    raise ValueError
                page_open_times.append(opened)
                raw_rows.append({
                    "open_time": opened,
                    "close_time": opened + interval_ms - 1,
                    "open": row[1],
                    "high": row[2],
                    "low": row[3],
                    "close": row[4],
                    "volume": row[5],
                })
            except (TypeError, ValueError, OverflowError):
                warnings.append(f"BYBIT_ROW_MALFORMED:PAGE_{pages}_ROW_{row_index}")

        if not page_open_times:
            return _failure(normalized_symbol, normalized_category, timeframe, start_time_ms, effective_end,
                            "BYBIT_PAGE_HAS_NO_VALID_OPEN_TIMES", received_rows=received_rows, pages=pages, warnings=warnings)

        oldest_open = min(page_open_times)
        if oldest_open <= start_time_ms or len(rows) < limit:
            break
        next_end = oldest_open - 1
        if next_end >= cursor_end:
            return _failure(normalized_symbol, normalized_category, timeframe, start_time_ms, effective_end,
                            "BYBIT_PAGINATION_CURSOR_DID_NOT_ADVANCE", received_rows=received_rows, pages=pages, warnings=warnings)
        cursor_end = next_end

    adapted = adapt_standard_rows(
        symbol=normalized_symbol,
        timeframe=canonical_timeframe,
        as_of=as_of_ms,
        rows=raw_rows,
        timestamp_unit="ms",
    )
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return BybitFetchResult(
            None, "bybit", normalized_category, normalized_symbol, canonical_timeframe,
            start_time_ms, effective_end, received_rows, 0, pages,
            errors=adapted.errors, warnings=tuple(dict.fromkeys(warnings)),
        )
    return BybitFetchResult(
        adapted.request, "bybit", normalized_category, normalized_symbol, canonical_timeframe,
        start_time_ms, effective_end, received_rows, adapted.accepted_rows, pages,
        warnings=tuple(dict.fromkeys(warnings)),
    )


def _failure(symbol, category, timeframe, start, end, error, *, received_rows=0, pages=0, warnings=()):
    canonical = _INTERVALS.get(timeframe, (timeframe,))[0]
    return BybitFetchResult(
        None, "bybit", category, symbol, canonical, start, end,
        received_rows, 0, pages, errors=(error,), warnings=tuple(warnings),
    )
