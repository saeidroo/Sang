"""Historical Binance Spot OHLCV adapter.

Uses the public market-data REST endpoint only. No credentials, WebSockets,
orders, or connection to the parent trading application are involved.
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

_BASE_URL = "https://data-api.binance.vision"
_SUPPORTED_INTERVALS = {
    "1s", "1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h",
    "6h", "8h", "12h", "1d", "3d", "1w", "1M",
}


class BinanceProviderError(RuntimeError):
    """A bounded, source-specific Binance REST failure."""

    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class BinanceFetchResult:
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
    query = urlencode(params)
    request = Request(
        f"{url}?{query}",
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
        retry_after = exc.headers.get("Retry-After") if exc.headers else None
        error = BinanceProviderError(
            f"BINANCE_HTTP_{exc.code}:{detail}", status_code=exc.code
        )
        error.retry_after = retry_after
        raise error from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise BinanceProviderError(f"BINANCE_NETWORK_ERROR:{type(exc).__name__}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BinanceProviderError("BINANCE_RESPONSE_NOT_VALID_JSON") from exc


def fetch_binance_spot_ohlcv(
    *,
    symbol: str,
    timeframe: str,
    start_time_ms: int,
    end_time_ms: int,
    as_of_ms: int,
    limit: int = 1000,
    timeout: float = 10.0,
    max_retries: int = 2,
    backoff_seconds: float = 0.5,
    transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> BinanceFetchResult:
    """Fetch a bounded historical Spot candle window with pagination.

    start_time_ms/end_time_ms are UTC Unix milliseconds and both boundaries
    are inclusive at the provider. Only candles whose close time is <= as_of_ms
    are retained by the shared validator. The transport hook is for deterministic
    tests; production defaults to urllib against Binance's public data host.
    """
    normalized_symbol = symbol.strip().upper() if isinstance(symbol, str) else ""
    if not normalized_symbol:
        return _failure(symbol, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if timeframe not in _SUPPORTED_INTERVALS:
        return _failure(normalized_symbol, timeframe, start_time_ms, end_time_ms, "BINANCE_INTERVAL_UNSUPPORTED")
    integer_values = (start_time_ms, end_time_ms, as_of_ms, limit, max_retries)
    if any(isinstance(v, bool) or not isinstance(v, int) for v in integer_values):
        return _failure(normalized_symbol, timeframe, start_time_ms, end_time_ms, "REQUEST_PARAMETERS_INVALID")
    if start_time_ms <= 0 or end_time_ms < start_time_ms or as_of_ms <= 0:
        return _failure(normalized_symbol, timeframe, start_time_ms, end_time_ms, "TIME_WINDOW_INVALID")
    if (
        not 1 <= limit <= 1000 or max_retries < 0
        or isinstance(timeout, bool) or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout) or timeout <= 0
        or isinstance(backoff_seconds, bool) or not isinstance(backoff_seconds, (int, float))
        or not math.isfinite(backoff_seconds) or backoff_seconds < 0
    ):
        return _failure(normalized_symbol, timeframe, start_time_ms, end_time_ms, "REQUEST_LIMITS_INVALID")

    # Never request data beyond the analysis cut-off. Binance endTime is inclusive.
    effective_end = min(end_time_ms, as_of_ms)
    if effective_end < start_time_ms:
        return _failure(normalized_symbol, timeframe, start_time_ms, effective_end, "AS_OF_BEFORE_WINDOW_START")
    get = transport or _http_get
    cursor = start_time_ms
    raw_rows = []
    received_rows = 0
    warnings = []
    pages = 0

    while cursor <= effective_end:
        params = {
            "symbol": normalized_symbol,
            "interval": timeframe,
            "startTime": cursor,
            "endTime": effective_end,
            "limit": limit,
        }
        payload = None
        for attempt in range(max_retries + 1):
            try:
                payload = get(f"{_BASE_URL}/api/v3/klines", params, timeout)
                break
            except BinanceProviderError as exc:
                retryable = exc.status_code == 429 or (
                    exc.status_code is not None and 500 <= exc.status_code < 600
                ) or exc.status_code is None
                if not retryable or attempt >= max_retries:
                    return _failure(
                        normalized_symbol, timeframe, start_time_ms, effective_end,
                        str(exc), received_rows=received_rows, pages=pages,
                        warnings=warnings,
                    )
                retry_after = getattr(exc, "retry_after", None)
                try:
                    delay = max(0.0, float(retry_after)) if retry_after is not None else backoff_seconds * (2 ** attempt)
                except (TypeError, ValueError):
                    delay = backoff_seconds * (2 ** attempt)
                sleep(delay)
            except Exception as exc:
                return _failure(
                    normalized_symbol, timeframe, start_time_ms, effective_end,
                    f"BINANCE_TRANSPORT_ERROR:{type(exc).__name__}",
                    received_rows=len(raw_rows), pages=pages, warnings=warnings,
                )

        if not isinstance(payload, list):
            return _failure(
                normalized_symbol, timeframe, start_time_ms, effective_end,
                "BINANCE_RESPONSE_SHAPE_INVALID", received_rows=len(raw_rows),
                pages=pages, warnings=warnings,
            )
        pages += 1
        received_rows += len(payload)
        if not payload:
            break

        page_open_times = []
        for row_index, row in enumerate(payload):
            if not isinstance(row, (list, tuple)) or len(row) < 7:
                warnings.append(f"BINANCE_ROW_MALFORMED:PAGE_{pages}_ROW_{row_index}")
                continue
            try:
                opened = row[0]
                if isinstance(opened, bool) or not isinstance(opened, int):
                    raise ValueError
                page_open_times.append(opened)
                raw_rows.append({
                    "open_time": row[0],
                    "open": row[1],
                    "high": row[2],
                    "low": row[3],
                    "close": row[4],
                    "volume": row[5],
                    "close_time": row[6],
                })
            except (IndexError, TypeError, ValueError):
                warnings.append(f"BINANCE_ROW_MALFORMED:PAGE_{pages}_ROW_{row_index}")

        if not page_open_times:
            return _failure(
                normalized_symbol, timeframe, start_time_ms, effective_end,
                "BINANCE_PAGE_HAS_NO_VALID_OPEN_TIMES", received_rows=len(raw_rows),
                pages=pages, warnings=warnings,
            )
        last_open = max(page_open_times)
        if last_open < cursor:
            return _failure(
                normalized_symbol, timeframe, start_time_ms, effective_end,
                "BINANCE_PAGINATION_CURSOR_DID_NOT_ADVANCE",
                received_rows=len(raw_rows), pages=pages, warnings=warnings,
            )
        if len(payload) < limit or last_open >= effective_end:
            break
        cursor = last_open + 1

    adapted = adapt_standard_rows(
        symbol=normalized_symbol,
        timeframe=timeframe,
        as_of=as_of_ms,
        rows=raw_rows,
        timestamp_unit="ms",
    )
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return BinanceFetchResult(
            None, "binance", "spot", normalized_symbol, timeframe,
            start_time_ms, effective_end, received_rows, 0, pages,
            errors=adapted.errors, warnings=tuple(dict.fromkeys(warnings)),
        )
    return BinanceFetchResult(
        adapted.request, "binance", "spot", normalized_symbol, timeframe,
        start_time_ms, effective_end, received_rows, adapted.accepted_rows,
        pages, warnings=tuple(dict.fromkeys(warnings)),
    )


def _failure(symbol, timeframe, start, end, error, *, received_rows=0, pages=0, warnings=()):
    return BinanceFetchResult(
        None, "binance", "spot", symbol, timeframe, start, end,
        received_rows, 0, pages, errors=(error,), warnings=tuple(warnings),
    )
