"""Historical Bitget Spot OHLCV adapter; public REST v3 only."""
from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ..contracts import AnalysisRequest
from .standard import adapt_standard_rows

_BASE_URL = "https://api.bitget.com"
_MAX_LIMIT = 100
_MAX_WINDOW_MS = 90 * 24 * 60 * 60 * 1000
_INTERVALS = {
    "1m": ("1m", 60_000), "3m": ("3m", 180_000),
    "5m": ("5m", 300_000), "15m": ("15m", 900_000),
    "30m": ("30m", 1_800_000), "1h": ("1H", 3_600_000),
    "4h": ("4H", 14_400_000), "6h": ("6H", 21_600_000),
    "12h": ("12H", 43_200_000), "1d": ("1D", 86_400_000),
}


class BitgetProviderError(RuntimeError):
    """Bounded, source-specific Bitget REST failure."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class BitgetFetchResult:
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
        retry_after = exc.headers.get("Retry-After") if exc.headers else None
        raise BitgetProviderError(
            f"BITGET_HTTP_{exc.code}:{detail}",
            status_code=exc.code, retry_after=retry_after,
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise BitgetProviderError(
            f"BITGET_NETWORK_ERROR:{type(exc).__name__}"
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BitgetProviderError("BITGET_RESPONSE_NOT_VALID_JSON") from exc


def fetch_bitget_spot_history_ohlcv(
    *, symbol: str, timeframe: str, start_time_ms: int, end_time_ms: int,
    as_of_ms: int, limit: int = _MAX_LIMIT, timeout: float = 10.0,
    max_retries: int = 2, backoff_seconds: float = 0.5,
    transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> BitgetFetchResult:
    """Fetch historical Spot candles in bounded time windows (<=90 days each).

    Bitget history-candles uses exclusive start/end timestamp filters and a
    maximum 100-row page. Requests deliberately overlap the boundary by 1 ms;
    rows are then filtered against the exact requested open-time window because
    the provider documents possible extra earlier intervals near endTime.
    """
    sym = symbol.strip().upper() if isinstance(symbol, str) else ""
    if not sym:
        return _failure(symbol, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if not re.fullmatch(r"[A-Z0-9]+", sym):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "BITGET_SYMBOL_FORMAT_INVALID")
    if timeframe not in _INTERVALS:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "BITGET_INTERVAL_UNSUPPORTED")
    vals = (start_time_ms, end_time_ms, as_of_ms, limit, max_retries)
    if any(isinstance(value, bool) or not isinstance(value, int) for value in vals):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "REQUEST_PARAMETERS_INVALID")
    if start_time_ms <= 0 or end_time_ms < start_time_ms or as_of_ms <= 0:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "TIME_WINDOW_INVALID")
    if (
        not 1 <= limit <= _MAX_LIMIT or max_retries < 0
        or isinstance(timeout, bool) or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout) or timeout <= 0
        or isinstance(backoff_seconds, bool)
        or not isinstance(backoff_seconds, (int, float))
        or not math.isfinite(backoff_seconds) or backoff_seconds < 0
    ):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "REQUEST_LIMITS_INVALID")

    effective_end = min(end_time_ms, as_of_ms)
    if effective_end < start_time_ms:
        return _failure(sym, timeframe, start_time_ms, effective_end, "AS_OF_BEFORE_WINDOW_START")

    interval, duration = _INTERVALS[timeframe]
    cursor_ms = start_time_ms
    get = transport or _http_get
    raw, received, pages, warnings = [], 0, 0, []

    while cursor_ms <= effective_end:
        page_end_ms = min(
            effective_end,
            cursor_ms + limit * duration - 1,
            cursor_ms + _MAX_WINDOW_MS - 2,
        )
        params = {
            "category": "SPOT",
            "symbol": sym,
            "interval": interval,
            "type": "market",
            "startTime": str(max(0, cursor_ms - 1)),
            "endTime": str(page_end_ms + 1),
            "limit": str(limit),
        }
        payload = None
        for attempt in range(max_retries + 1):
            try:
                payload = get(f"{_BASE_URL}/api/v3/market/history-candles", params, timeout)
                break
            except BitgetProviderError as exc:
                retryable = exc.status_code == 429 or (
                    exc.status_code is not None and 500 <= exc.status_code < 600
                ) or exc.status_code is None
                if not retryable or attempt >= max_retries:
                    return _failure(
                        sym, timeframe, start_time_ms, effective_end, str(exc),
                        received_rows=received, pages=pages, warnings=warnings,
                    )
                try:
                    delay = (
                        max(0.0, float(exc.retry_after))
                        if exc.retry_after is not None
                        else backoff_seconds * (2 ** attempt)
                    )
                except (TypeError, ValueError):
                    delay = backoff_seconds * (2 ** attempt)
                sleep(delay)
            except Exception as exc:
                return _failure(
                    sym, timeframe, start_time_ms, effective_end,
                    f"BITGET_TRANSPORT_ERROR:{type(exc).__name__}",
                    received_rows=received, pages=pages, warnings=warnings,
                )

        if not isinstance(payload, dict) or str(payload.get("code")) != "00000":
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "BITGET_RESPONSE_ENVELOPE_INVALID",
                received_rows=received, pages=pages, warnings=warnings,
            )
        rows = payload.get("data")
        if not isinstance(rows, list):
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "BITGET_RESPONSE_DATA_INVALID",
                received_rows=received, pages=pages, warnings=warnings,
            )
        pages += 1
        received += len(rows)
        page_times = []
        for index, row in enumerate(rows):
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                warnings.append(f"BITGET_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")
                continue
            try:
                raw_ts = row[0]
                if isinstance(raw_ts, bool) or not (
                    isinstance(raw_ts, int)
                    or (isinstance(raw_ts, str) and raw_ts.isdigit())
                ):
                    raise ValueError("timestamp")
                opened_ms = int(raw_ts)
                if opened_ms < 0:
                    raise ValueError("timestamp")
                page_times.append(opened_ms)
                if opened_ms < cursor_ms or opened_ms > page_end_ms:
                    warnings.append(f"BITGET_ROW_OUTSIDE_PAGE_WINDOW:{opened_ms}")
                    continue
                raw.append({
                    "open_time": opened_ms,
                    "close_time": opened_ms + duration - 1,
                    "open": row[1], "high": row[2], "low": row[3],
                    "close": row[4], "volume": row[5],
                })
            except (TypeError, ValueError, OverflowError, IndexError):
                warnings.append(f"BITGET_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")

        if page_end_ms >= effective_end:
            break
        if not rows:
            warnings.append(f"BITGET_EMPTY_PAGE_CONTINUED:{cursor_ms}")
        next_cursor = page_end_ms + 1
        if next_cursor <= cursor_ms:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "BITGET_PAGINATION_CURSOR_DID_NOT_ADVANCE",
                received_rows=received, pages=pages, warnings=warnings,
            )
        cursor_ms = next_cursor

    adapted = adapt_standard_rows(
        symbol=sym, timeframe=timeframe, as_of=as_of_ms,
        rows=raw, timestamp_unit="ms",
    )
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return BitgetFetchResult(
            None, "bitget", "spot", sym, timeframe, start_time_ms,
            effective_end, received, 0, pages, errors=adapted.errors,
            warnings=tuple(dict.fromkeys(warnings)),
        )
    return BitgetFetchResult(
        adapted.request, "bitget", "spot", sym, timeframe,
        start_time_ms, effective_end, received, adapted.accepted_rows,
        pages, warnings=tuple(dict.fromkeys(warnings)),
    )


def _failure(symbol, timeframe, start, end, error, *,
             received_rows=0, pages=0, warnings=()):
    return BitgetFetchResult(
        None, "bitget", "spot", symbol, timeframe, start, end,
        received_rows, 0, pages, errors=(error,),
        warnings=tuple(warnings),
    )
