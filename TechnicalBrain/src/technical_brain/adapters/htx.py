"""Recent-window HTX Spot OHLCV adapter; public REST only.

HTX REST Kline supports a latest-N query (up to 2000 rows), not a custom
start/end window. Daily/weekly candles are anchored to Singapore time.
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

_BASE_URL = "https://api.huobi.pro"
_MAX_SIZE = 2000
_PERIODS = {
    "1m": ("1min", 60_000), "5m": ("5min", 300_000),
    "15m": ("15min", 900_000), "30m": ("30min", 1_800_000),
    "1h": ("60min", 3_600_000), "4h": ("4hour", 14_400_000),
    "1d": ("1day", 86_400_000), "1w": ("1week", 604_800_000),
}


class HTXProviderError(RuntimeError):
    """Bounded, source-specific HTX REST failure."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class HTXFetchResult:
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
        raise HTXProviderError(
            f"HTX_HTTP_{exc.code}:{detail}",
            status_code=exc.code, retry_after=retry_after,
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise HTXProviderError(
            f"HTX_NETWORK_ERROR:{type(exc).__name__}"
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTXProviderError("HTX_RESPONSE_NOT_VALID_JSON") from exc


def fetch_htx_spot_ohlcv(
    *, symbol: str, timeframe: str, start_time_ms: int, end_time_ms: int,
    as_of_ms: int, size: int = _MAX_SIZE, timeout: float = 10.0,
    max_retries: int = 2, backoff_seconds: float = 0.5,
    transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> HTXFetchResult:
    """Fetch the requested window only if it fits in HTX's latest-N response.

    The endpoint has no start/end cursor. It returns at most 2000 newest
    candles, newest-first. The adapter rejects a requested start older than
    the oldest row returned instead of claiming the incomplete window is full.
    """
    sym = symbol.strip().upper() if isinstance(symbol, str) else ""
    if not sym:
        return _failure(symbol, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if not re.fullmatch(r"[A-Z0-9]{2,32}", sym):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "HTX_SYMBOL_FORMAT_INVALID")
    if timeframe not in _PERIODS:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "HTX_INTERVAL_UNSUPPORTED")

    vals = (start_time_ms, end_time_ms, as_of_ms, size, max_retries)
    if any(isinstance(value, bool) or not isinstance(value, int) for value in vals):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "REQUEST_PARAMETERS_INVALID")
    if start_time_ms <= 0 or end_time_ms < start_time_ms or as_of_ms <= 0:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "TIME_WINDOW_INVALID")
    if (
        not 1 <= size <= _MAX_SIZE or max_retries < 0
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

    period, duration = _PERIODS[timeframe]
    params = {"symbol": sym.lower(), "period": period, "size": size}
    get = transport or _http_get
    payload = None
    for attempt in range(max_retries + 1):
        try:
            payload = get(f"{_BASE_URL}/market/history/kline", params, timeout)
            if isinstance(payload, dict) and payload.get("status") == "error":
                error_text = f"{payload.get('err-code', 'UNKNOWN')}:{payload.get('err-msg', '')}"
                if "rate" in error_text.lower() and attempt < max_retries:
                    sleep(backoff_seconds * (2 ** attempt))
                    continue
            break
        except HTXProviderError as exc:
            retryable = exc.status_code == 429 or (
                exc.status_code is not None and 500 <= exc.status_code < 600
            ) or exc.status_code is None
            if not retryable or attempt >= max_retries:
                return _failure(sym, timeframe, start_time_ms, effective_end, str(exc))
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
                f"HTX_TRANSPORT_ERROR:{type(exc).__name__}",
            )

    if not isinstance(payload, dict) or payload.get("status") != "ok":
        if isinstance(payload, dict) and payload.get("status") == "error":
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                f"HTX_API_ERROR:{payload.get('err-code', 'UNKNOWN')}:{payload.get('err-msg', '')}",
            )
        return _failure(sym, timeframe, start_time_ms, effective_end, "HTX_RESPONSE_ENVELOPE_INVALID")

    rows = payload.get("data")
    if not isinstance(rows, list):
        return _failure(sym, timeframe, start_time_ms, effective_end, "HTX_RESPONSE_DATA_INVALID")
    if len(rows) > size or len(rows) > _MAX_SIZE:
        return _failure(
            sym, timeframe, start_time_ms, effective_end,
            "HTX_RESPONSE_EXCEEDS_REQUESTED_SIZE", received_rows=len(rows),
        )

    warnings = []
    if timeframe in {"1d", "1w"}:
        warnings.append("HTX_DAILY_WEEKLY_BOUNDARIES_SINGAPORE_TIME")
    if not rows:
        return _failure(
            sym, timeframe, start_time_ms, effective_end, "NO_ADAPTABLE_ROWS",
            warnings=warnings,
        )

    timestamps = []
    raw = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            warnings.append(f"HTX_ROW_MALFORMED:ROW_{index}")
            continue
        try:
            raw_id = row.get("id")
            if isinstance(raw_id, bool) or not (
                isinstance(raw_id, int)
                or (isinstance(raw_id, str) and raw_id.isdigit())
            ):
                raise ValueError("timestamp")
            opened_sec = int(raw_id)
            if opened_sec < 0:
                raise ValueError("timestamp")
            opened_ms = opened_sec * 1000
            timestamps.append(opened_ms)
            if opened_ms < start_time_ms or opened_ms > effective_end:
                warnings.append(f"HTX_ROW_OUTSIDE_REQUEST_WINDOW:{opened_sec}")
                continue
            # HTX amount is base-asset volume; vol is quote-currency turnover.
            raw.append({
                "open_time": opened_ms,
                "close_time": opened_ms + duration - 1,
                "open": row.get("open"), "high": row.get("high"),
                "low": row.get("low"), "close": row.get("close"),
                "volume": row.get("amount"),
            })
        except (TypeError, ValueError, OverflowError):
            warnings.append(f"HTX_ROW_MALFORMED:ROW_{index}")

    if not timestamps:
        return _failure(
            sym, timeframe, start_time_ms, effective_end,
            "HTX_NO_VALID_CANDLE_TIMESTAMPS",
            received_rows=len(rows), pages=1, warnings=warnings,
        )

    oldest_available = min(timestamps)
    if oldest_available > start_time_ms:
        return _failure(
            sym, timeframe, start_time_ms, effective_end,
            "HTX_HISTORY_WINDOW_UNAVAILABLE_2000_LIMIT",
            received_rows=len(rows), pages=1,
            warnings=warnings + [f"HTX_OLDEST_AVAILABLE_OPEN_MS:{oldest_available}"],
        )

    adapted = adapt_standard_rows(
        symbol=sym, timeframe=timeframe, as_of=as_of_ms,
        rows=raw, timestamp_unit="ms",
    )
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return HTXFetchResult(
            None, "htx", "spot", sym, timeframe, start_time_ms,
            effective_end, len(rows), 0, 1, errors=adapted.errors,
            warnings=tuple(dict.fromkeys(warnings)),
        )
    return HTXFetchResult(
        adapted.request, "htx", "spot", sym, timeframe,
        start_time_ms, effective_end, len(rows), adapted.accepted_rows, 1,
        warnings=tuple(dict.fromkeys(warnings)),
    )


def _failure(symbol, timeframe, start, end, error, *,
             received_rows=0, pages=0, warnings=()):
    return HTXFetchResult(
        None, "htx", "spot", symbol, timeframe, start, end,
        received_rows, 0, pages, errors=(error,),
        warnings=tuple(warnings),
    )
