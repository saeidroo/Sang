"""Historical Bitfinex Spot OHLCV adapter; public REST v2 only.

Bitfinex candles use millisecond epoch timestamps and rows
[MTS, OPEN, CLOSE, HIGH, LOW, VOLUME]. The endpoint supports start/end
filters, ascending/descending sorting, and up to 10,000 rows per request.
"""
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

_BASE_URL = "https://api-pub.bitfinex.com/v2"
_MAX_LIMIT = 10_000
_INTERVALS = {
    "1m": ("1m", 60_000), "5m": ("5m", 300_000),
    "15m": ("15m", 900_000), "30m": ("30m", 1_800_000),
    "1h": ("1h", 3_600_000), "3h": ("3h", 10_800_000),
    "6h": ("6h", 21_600_000), "12h": ("12h", 43_200_000),
    "1d": ("1D", 86_400_000), "1w": ("1W", 604_800_000),
    "14d": ("14D", 1_209_600_000),
}


class BitfinexProviderError(RuntimeError):
    """Bounded, source-specific Bitfinex REST failure."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class BitfinexFetchResult:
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
        raise BitfinexProviderError(
            f"BITFINEX_HTTP_{exc.code}:{detail}",
            status_code=exc.code, retry_after=retry_after,
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise BitfinexProviderError(
            f"BITFINEX_NETWORK_ERROR:{type(exc).__name__}"
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BitfinexProviderError("BITFINEX_RESPONSE_NOT_VALID_JSON") from exc


def fetch_bitfinex_spot_ohlcv(
    *, symbol: str, timeframe: str, start_time_ms: int, end_time_ms: int,
    as_of_ms: int, limit: int = _MAX_LIMIT, max_pages: int = 1000,
    timeout: float = 10.0, max_retries: int = 2,
    backoff_seconds: float = 2.0, transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> BitfinexFetchResult:
    """Fetch a complete historical Spot window in bounded ascending pages.

    Symbols must use Bitfinex's explicit trading-pair form (for example
    tBTCUSD); no quote/base guessing or derivatives/funding conversion occurs.
    Requests are paced at 2.1 seconds by default to stay below the documented
    30 requests/minute candle endpoint limit.
    """
    sym = ("t" + symbol.strip()[1:].upper()) if isinstance(symbol, str) and symbol.strip().lower().startswith("t") else (symbol.strip() if isinstance(symbol, str) else "")
    if not sym:
        return _failure(symbol, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if not re.fullmatch(r"t[A-Z0-9]{2,20}", sym):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "BITFINEX_SPOT_SYMBOL_FORMAT_INVALID")
    if timeframe not in _INTERVALS:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "BITFINEX_INTERVAL_UNSUPPORTED")

    vals = (start_time_ms, end_time_ms, as_of_ms, limit, max_pages, max_retries)
    if any(isinstance(value, bool) or not isinstance(value, int) for value in vals):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "REQUEST_PARAMETERS_INVALID")
    if start_time_ms <= 0 or end_time_ms < start_time_ms or as_of_ms <= 0:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "TIME_WINDOW_INVALID")
    if (
        not 1 <= limit <= _MAX_LIMIT or max_pages < 1 or max_retries < 0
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
    last_request_at = None

    while cursor_ms <= effective_end:
        page_end_ms = min(effective_end, cursor_ms + limit * duration - 1)
        params = {
            "sort": 1, "start": cursor_ms, "end": page_end_ms, "limit": limit,
        }
        payload = None
        for attempt in range(max_retries + 1):
            if last_request_at is not None:
                sleep(max(0.0, 2.1 - (time.monotonic() - last_request_at)))
            last_request_at = time.monotonic()
            try:
                payload = get(
                    f"{_BASE_URL}/candles/trade:{interval}:{sym}/hist",
                    params, timeout,
                )
                if isinstance(payload, dict) and payload.get("error"):
                    api_error = str(payload.get("error"))
                    if "rate_limit" in api_error.lower() or "err_rate_limit" in api_error.lower():
                        raise BitfinexProviderError(
                            f"BITFINEX_API_RATE_LIMIT:{api_error}", status_code=429
                        )
                break
            except BitfinexProviderError as exc:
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
                    f"BITFINEX_TRANSPORT_ERROR:{type(exc).__name__}",
                    received_rows=received, pages=pages, warnings=warnings,
                )

        if isinstance(payload, dict) and payload.get("error"):
            api_error = str(payload.get("error"))
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                f"BITFINEX_API_ERROR:{payload.get('error')}",
                received_rows=received, pages=pages, warnings=warnings,
            )
        if not isinstance(payload, list):
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "BITFINEX_RESPONSE_SHAPE_INVALID",
                received_rows=received, pages=pages, warnings=warnings,
            )
        if len(payload) > limit or len(payload) > _MAX_LIMIT:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "BITFINEX_RESPONSE_EXCEEDS_REQUESTED_LIMIT",
                received_rows=received + len(payload), pages=pages,
                warnings=warnings,
            )

        pages += 1
        received += len(payload)
        page_times = []
        for index, row in enumerate(payload):
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                warnings.append(f"BITFINEX_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")
                continue
            try:
                stamp = row[0]
                if isinstance(stamp, bool) or not isinstance(stamp, (int, float)):
                    raise ValueError("timestamp")
                opened_ms = int(stamp)
                if opened_ms < 0 or float(stamp) != opened_ms:
                    raise ValueError("timestamp")
                page_times.append(opened_ms)
                if opened_ms < cursor_ms or opened_ms > page_end_ms:
                    warnings.append(f"BITFINEX_ROW_OUTSIDE_PAGE_WINDOW:{opened_ms}")
                    continue
                # Official order: MTS, OPEN, CLOSE, HIGH, LOW, VOLUME.
                raw.append({
                    "open_time": opened_ms,
                    "close_time": opened_ms + duration - 1,
                    "open": row[1], "close": row[2],
                    "high": row[3], "low": row[4], "volume": row[5],
                })
            except (TypeError, ValueError, OverflowError, IndexError):
                warnings.append(f"BITFINEX_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")

        if payload and not page_times:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "BITFINEX_PAGE_HAS_NO_VALID_TIMESTAMPS",
                received_rows=received, pages=pages, warnings=warnings,
            )
        if page_end_ms >= effective_end:
            break
        next_cursor = page_end_ms + 1
        if next_cursor <= cursor_ms:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "BITFINEX_PAGINATION_CURSOR_DID_NOT_ADVANCE",
                received_rows=received, pages=pages, warnings=warnings,
            )
        cursor_ms = next_cursor
        if pages >= max_pages:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "BITFINEX_MAX_PAGES_REACHED",
                received_rows=received, pages=pages, warnings=warnings,
            )

    adapted = adapt_standard_rows(
        symbol=sym, timeframe=timeframe, as_of=as_of_ms,
        rows=raw, timestamp_unit="ms",
    )
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return BitfinexFetchResult(
            None, "bitfinex", "spot", sym, timeframe, start_time_ms,
            effective_end, received, 0, pages, errors=adapted.errors,
            warnings=tuple(dict.fromkeys(warnings)),
        )
    return BitfinexFetchResult(
        adapted.request, "bitfinex", "spot", sym, timeframe,
        start_time_ms, effective_end, received, adapted.accepted_rows, pages,
        warnings=tuple(dict.fromkeys(warnings)),
    )


def _failure(symbol, timeframe, start, end, error, *,
             received_rows=0, pages=0, warnings=()):
    return BitfinexFetchResult(
        None, "bitfinex", "spot", symbol, timeframe, start, end,
        received_rows, 0, pages, errors=(error,),
        warnings=tuple(warnings),
    )
