"""Historical OKX V5 OHLCV adapter; public REST only."""
from __future__ import annotations
import json, math, time
from dataclasses import dataclass
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from ..contracts import AnalysisRequest
from .standard import adapt_standard_rows

_BASE_URL = "https://www.okx.com"
_INTERVALS = {
    "1s": ("1s", 1_000), "1m": ("1m", 60_000), "3m": ("3m", 180_000),
    "5m": ("5m", 300_000), "15m": ("15m", 900_000), "30m": ("30m", 1_800_000),
    "1H": ("1h", 3_600_000), "2H": ("2h", 7_200_000), "4H": ("4h", 14_400_000),
    "6Hutc": ("6h", 21_600_000), "12Hutc": ("12h", 43_200_000),
    "1Dutc": ("1d", 86_400_000), "2Dutc": ("2d", 172_800_000),
    "3Dutc": ("3d", 259_200_000), "1Wutc": ("1w", 604_800_000),
}
_MARKET_TYPES = {"spot", "margin", "swap", "futures"}

class OKXProviderError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code

@dataclass(frozen=True)
class OKXFetchResult:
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
        raise OKXProviderError(f"OKX_HTTP_{exc.code}:{detail}", status_code=exc.code) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise OKXProviderError(f"OKX_NETWORK_ERROR:{type(exc).__name__}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OKXProviderError("OKX_RESPONSE_NOT_VALID_JSON") from exc

def fetch_okx_history_ohlcv(*, symbol: str, timeframe: str, market_type: str,
    start_time_ms: int, end_time_ms: int, as_of_ms: int, limit: int = 100,
    timeout: float = 10.0, max_retries: int = 2, backoff_seconds: float = 0.5,
    transport: Callable | None = None, sleep: Callable[[float], None] = time.sleep) -> OKXFetchResult:
    """Fetch bounded history-candles pages backward; retain only confirm=1 rows."""
    sym = symbol.strip().upper() if isinstance(symbol, str) else ""
    market = market_type.strip().lower() if isinstance(market_type, str) else ""
    if not sym: return _failure(symbol, market, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if market not in _MARKET_TYPES: return _failure(sym, market, timeframe, start_time_ms, end_time_ms, "OKX_MARKET_TYPE_UNSUPPORTED")
    if timeframe not in _INTERVALS: return _failure(sym, market, timeframe, start_time_ms, end_time_ms, "OKX_INTERVAL_UNSUPPORTED")
    vals = (start_time_ms, end_time_ms, as_of_ms, limit, max_retries)
    if any(isinstance(v, bool) or not isinstance(v, int) for v in vals):
        return _failure(sym, market, timeframe, start_time_ms, end_time_ms, "REQUEST_PARAMETERS_INVALID")
    if start_time_ms <= 0 or end_time_ms < start_time_ms or as_of_ms <= 0:
        return _failure(sym, market, timeframe, start_time_ms, end_time_ms, "TIME_WINDOW_INVALID")
    if (not 1 <= limit <= 100 or max_retries < 0 or isinstance(timeout, bool)
        or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0
        or isinstance(backoff_seconds, bool) or not isinstance(backoff_seconds, (int, float))
        or not math.isfinite(backoff_seconds) or backoff_seconds < 0):
        return _failure(sym, market, timeframe, start_time_ms, end_time_ms, "REQUEST_LIMITS_INVALID")
    effective_end = min(end_time_ms, as_of_ms)
    if effective_end < start_time_ms:
        return _failure(sym, market, timeframe, start_time_ms, effective_end, "AS_OF_BEFORE_WINDOW_START")
    canonical, duration = _INTERVALS[timeframe]
    get = transport or _http_get
    cursor = effective_end + 1
    raw, received, pages, warnings = [], 0, 0, []
    while cursor > start_time_ms:
        params = {"instId": sym, "bar": timeframe, "after": cursor, "limit": limit}
        payload = None
        for attempt in range(max_retries + 1):
            try:
                payload = get(f"{_BASE_URL}/api/v5/market/history-candles", params, timeout)
                if isinstance(payload, dict) and str(payload.get("code")) == "50011":
                    if attempt < max_retries:
                        sleep(backoff_seconds * (2 ** attempt)); continue
                    return _failure(sym, market, timeframe, start_time_ms, effective_end,
                        "OKX_API_50011:rate limit", received_rows=received, pages=pages, warnings=warnings)
                break
            except OKXProviderError as exc:
                retry = exc.status_code == 429 or (exc.status_code is not None and 500 <= exc.status_code < 600) or exc.status_code is None
                if not retry or attempt >= max_retries:
                    return _failure(sym, market, timeframe, start_time_ms, effective_end, str(exc),
                        received_rows=received, pages=pages, warnings=warnings)
                sleep(backoff_seconds * (2 ** attempt))
            except Exception as exc:
                return _failure(sym, market, timeframe, start_time_ms, effective_end,
                    f"OKX_TRANSPORT_ERROR:{type(exc).__name__}", received_rows=received, pages=pages, warnings=warnings)
        if not isinstance(payload, dict):
            return _failure(sym, market, timeframe, start_time_ms, effective_end, "OKX_RESPONSE_SHAPE_INVALID",
                received_rows=received, pages=pages, warnings=warnings)
        code_value = payload.get("code")
        if isinstance(code_value, bool) or str(code_value) != "0":
            return _failure(sym, market, timeframe, start_time_ms, effective_end,
                f"OKX_API_{code_value}:{payload.get('msg', 'unknown provider error')}",
                received_rows=received, pages=pages, warnings=warnings)
        rows = payload.get("data")
        if not isinstance(rows, list):
            return _failure(sym, market, timeframe, start_time_ms, effective_end, "OKX_RESPONSE_LIST_INVALID",
                received_rows=received, pages=pages, warnings=warnings)
        pages += 1; received += len(rows)
        if not rows: break
        page_times = []
        for idx, row in enumerate(rows):
            if not isinstance(row, (list, tuple)) or len(row) < 9:
                warnings.append(f"OKX_ROW_MALFORMED:PAGE_{pages}_ROW_{idx}"); continue
            try:
                raw_ts = row[0]
                if isinstance(raw_ts, bool) or not (isinstance(raw_ts, int) or (isinstance(raw_ts, str) and raw_ts.isdigit())):
                    raise ValueError
                opened = int(raw_ts)
                if opened < 0: raise ValueError
                page_times.append(opened)
                if str(row[8]) != "1":
                    warnings.append(f"OKX_UNCONFIRMED_CANDLE_EXCLUDED:{opened}"); continue
                if opened < start_time_ms or opened > effective_end:
                    warnings.append(f"OKX_CANDLE_OUTSIDE_REQUEST_WINDOW:{opened}"); continue
                raw.append({"open_time": opened, "close_time": opened + duration - 1,
                    "open": row[1], "high": row[2], "low": row[3], "close": row[4], "volume": row[5]})
            except (TypeError, ValueError, OverflowError):
                warnings.append(f"OKX_ROW_MALFORMED:PAGE_{pages}_ROW_{idx}")
        if not page_times:
            return _failure(sym, market, timeframe, start_time_ms, effective_end, "OKX_PAGE_HAS_NO_VALID_TIMESTAMPS",
                received_rows=received, pages=pages, warnings=warnings)
        oldest = min(page_times)
        if oldest <= start_time_ms or len(rows) < limit: break
        if oldest >= cursor:
            return _failure(sym, market, timeframe, start_time_ms, effective_end, "OKX_PAGINATION_CURSOR_DID_NOT_ADVANCE",
                received_rows=received, pages=pages, warnings=warnings)
        cursor = oldest
    adapted = adapt_standard_rows(symbol=sym, timeframe=canonical, as_of=as_of_ms, rows=raw, timestamp_unit="ms")
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return OKXFetchResult(None, "okx", market, sym, canonical, start_time_ms, effective_end,
            received, 0, pages, errors=adapted.errors, warnings=tuple(dict.fromkeys(warnings)))
    return OKXFetchResult(adapted.request, "okx", market, sym, canonical, start_time_ms, effective_end,
        received, adapted.accepted_rows, pages, warnings=tuple(dict.fromkeys(warnings)))

def _failure(symbol, market, timeframe, start, end, error, *, received_rows=0, pages=0, warnings=()):
    canonical = _INTERVALS.get(timeframe, (timeframe,))[0]
    return OKXFetchResult(None, "okx", market, symbol, canonical, start, end,
        received_rows, 0, pages, errors=(error,), warnings=tuple(warnings))
