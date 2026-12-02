"""Historical MEXC Spot OHLCV adapter; public REST only."""
from __future__ import annotations
import json, math, time
from dataclasses import dataclass
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from ..contracts import AnalysisRequest
from .standard import adapt_standard_rows

_BASE_URL = "https://api.mexc.com"
_INTERVALS = {
    "1m": ("1m", 60_000), "5m": ("5m", 300_000), "15m": ("15m", 900_000),
    "30m": ("30m", 1_800_000), "60m": ("1h", 3_600_000),
    "4h": ("4h", 14_400_000), "1d": ("1d", 86_400_000), "1W": ("1w", 604_800_000),
}

class MEXCProviderError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after

@dataclass(frozen=True)
class MEXCFetchResult:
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
    request = Request(f"{url}?{urlencode(params)}",
        headers={"Accept": "application/json", "User-Agent": "TechnicalBrain/0.1"}, method="GET")
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try: detail = exc.read(512).decode("utf-8", errors="replace")
        except Exception: detail = "response body unavailable"
        retry_after = exc.headers.get("Retry-After") if exc.headers else None
        raise MEXCProviderError(f"MEXC_HTTP_{exc.code}:{detail}",
            status_code=exc.code, retry_after=retry_after) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise MEXCProviderError(f"MEXC_NETWORK_ERROR:{type(exc).__name__}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MEXCProviderError("MEXC_RESPONSE_NOT_VALID_JSON") from exc

def fetch_mexc_spot_ohlcv(*, symbol: str, timeframe: str, start_time_ms: int,
    end_time_ms: int, as_of_ms: int, limit: int = 1000, timeout: float = 10.0,
    max_retries: int = 2, backoff_seconds: float = 0.5,
    transport: Callable | None = None, sleep: Callable[[float], None] = time.sleep) -> MEXCFetchResult:
    """Fetch bounded Spot klines in ascending pages and retain closed candles only."""
    sym = symbol.strip().upper() if isinstance(symbol, str) else ""
    if not sym: return _failure(symbol, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if timeframe not in _INTERVALS:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "MEXC_INTERVAL_UNSUPPORTED")
    vals = (start_time_ms, end_time_ms, as_of_ms, limit, max_retries)
    if any(isinstance(v, bool) or not isinstance(v, int) for v in vals):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "REQUEST_PARAMETERS_INVALID")
    if start_time_ms <= 0 or end_time_ms < start_time_ms or as_of_ms <= 0:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "TIME_WINDOW_INVALID")
    if (not 1 <= limit <= 1000 or max_retries < 0 or isinstance(timeout, bool)
        or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0
        or isinstance(backoff_seconds, bool) or not isinstance(backoff_seconds, (int, float))
        or not math.isfinite(backoff_seconds) or backoff_seconds < 0):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "REQUEST_LIMITS_INVALID")
    effective_end = min(end_time_ms, as_of_ms)
    if effective_end < start_time_ms:
        return _failure(sym, timeframe, start_time_ms, effective_end, "AS_OF_BEFORE_WINDOW_START")
    canonical, duration = _INTERVALS[timeframe]
    get = transport or _http_get
    cursor = start_time_ms
    raw, received, pages, warnings = [], 0, 0, []
    while cursor <= effective_end:
        params = {"symbol": sym, "interval": timeframe, "startTime": cursor,
            "endTime": effective_end, "limit": limit}
        payload = None
        for attempt in range(max_retries + 1):
            try:
                payload = get(f"{_BASE_URL}/api/v3/klines", params, timeout)
                break
            except MEXCProviderError as exc:
                # 418 is an IP-ban response: do not retry it. 429 and transient
                # 5xx/network failures are retried with bounded backoff.
                retry = exc.status_code == 429 or (
                    exc.status_code is not None and 500 <= exc.status_code < 600
                ) or exc.status_code is None
                if not retry or attempt >= max_retries:
                    return _failure(sym, timeframe, start_time_ms, effective_end, str(exc),
                        received_rows=received, pages=pages, warnings=warnings)
                try:
                    delay = max(0.0, float(exc.retry_after)) if exc.retry_after is not None else backoff_seconds * (2 ** attempt)
                except (TypeError, ValueError):
                    delay = backoff_seconds * (2 ** attempt)
                sleep(delay)
            except Exception as exc:
                return _failure(sym, timeframe, start_time_ms, effective_end,
                    f"MEXC_TRANSPORT_ERROR:{type(exc).__name__}", received_rows=received,
                    pages=pages, warnings=warnings)
        if not isinstance(payload, list):
            return _failure(sym, timeframe, start_time_ms, effective_end,
                "MEXC_RESPONSE_SHAPE_INVALID", received_rows=received, pages=pages, warnings=warnings)
        pages += 1
        received += len(payload)
        if not payload: break
        page_times = []
        for idx, row in enumerate(payload):
            if not isinstance(row, (list, tuple)) or len(row) < 7:
                warnings.append(f"MEXC_ROW_MALFORMED:PAGE_{pages}_ROW_{idx}"); continue
            try:
                raw_ts = row[0]
                if isinstance(raw_ts, bool) or not (isinstance(raw_ts, int) or (isinstance(raw_ts, str) and raw_ts.isdigit())):
                    raise ValueError
                opened = int(raw_ts)
                if opened < 0: raise ValueError
                page_times.append(opened)
                raw_close = row[6]
                close_ms = int(raw_close) if isinstance(raw_close, (int, str)) and not isinstance(raw_close, bool) else None
                expected_inclusive = opened + duration - 1
                expected_exclusive = opened + duration
                if close_ms == expected_exclusive:
                    close_ms = expected_inclusive
                    warnings.append(f"MEXC_EXCLUSIVE_CLOSE_TIME_NORMALIZED:{opened}")
                raw.append({"open_time": opened, "close_time": close_ms,
                    "open": row[1], "high": row[2], "low": row[3],
                    "close": row[4], "volume": row[5]})
            except (TypeError, ValueError, OverflowError):
                warnings.append(f"MEXC_ROW_MALFORMED:PAGE_{pages}_ROW_{idx}")
        if not page_times:
            return _failure(sym, timeframe, start_time_ms, effective_end,
                "MEXC_PAGE_HAS_NO_VALID_OPEN_TIMES", received_rows=received,
                pages=pages, warnings=warnings)
        last_open = max(page_times)
        if last_open < cursor:
            return _failure(sym, timeframe, start_time_ms, effective_end,
                "MEXC_PAGINATION_CURSOR_DID_NOT_ADVANCE", received_rows=received,
                pages=pages, warnings=warnings)
        if len(payload) < limit or last_open >= effective_end: break
        next_cursor = last_open + 1
        if next_cursor <= cursor:
            return _failure(sym, timeframe, start_time_ms, effective_end,
                "MEXC_PAGINATION_CURSOR_DID_NOT_ADVANCE", received_rows=received,
                pages=pages, warnings=warnings)
        cursor = next_cursor
    adapted = adapt_standard_rows(symbol=sym, timeframe=canonical, as_of=as_of_ms,
        rows=raw, timestamp_unit="ms")
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return MEXCFetchResult(None, "mexc", "spot", sym, canonical, start_time_ms,
            effective_end, received, 0, pages, errors=adapted.errors,
            warnings=tuple(dict.fromkeys(warnings)))
    return MEXCFetchResult(adapted.request, "mexc", "spot", sym, canonical,
        start_time_ms, effective_end, received, adapted.accepted_rows, pages,
        warnings=tuple(dict.fromkeys(warnings)))

def _failure(symbol, timeframe, start, end, error, *, received_rows=0, pages=0, warnings=()):
    canonical = _INTERVALS.get(timeframe, (timeframe,))[0]
    return MEXCFetchResult(None, "mexc", "spot", symbol, canonical, start, end,
        received_rows, 0, pages, errors=(error,), warnings=tuple(warnings))
