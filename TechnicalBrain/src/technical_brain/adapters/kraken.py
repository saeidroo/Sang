"""Recent-window Kraken Spot OHLCV adapter; public REST only.

Kraken's OHLC endpoint returns at most 720 recent entries and always includes
the current, uncommitted candle. It cannot retrieve arbitrary old OHLC windows.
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

_BASE_URL = "https://api.kraken.com"
_MAX_ROWS = 720
_INTERVALS = {
    "1m": (1, 60_000), "5m": (5, 300_000),
    "15m": (15, 900_000), "30m": (30, 1_800_000),
    "1h": (60, 3_600_000), "4h": (240, 14_400_000),
    "1d": (1440, 86_400_000), "1w": (10080, 604_800_000),
    "15d": (21600, 1_296_000_000),
}


class KrakenProviderError(RuntimeError):
    """Bounded, source-specific Kraken REST failure."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class KrakenFetchResult:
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
        raise KrakenProviderError(
            f"KRAKEN_HTTP_{exc.code}:{detail}",
            status_code=exc.code, retry_after=retry_after,
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise KrakenProviderError(
            f"KRAKEN_NETWORK_ERROR:{type(exc).__name__}"
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise KrakenProviderError("KRAKEN_RESPONSE_NOT_VALID_JSON") from exc


def fetch_kraken_spot_ohlcv(
    *, symbol: str, timeframe: str, start_time_ms: int, end_time_ms: int,
    as_of_ms: int, timeout: float = 10.0, max_retries: int = 2,
    backoff_seconds: float = 1.0, transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> KrakenFetchResult:
    """Fetch a requested window only when it is inside Kraken's 720-row horizon.

    Kraken documents the last returned row as the current uncommitted candle;
    this adapter always discards that row. The provider's `last` cursor is
    informational only and is not treated as proof of historical coverage.
    """
    sym = symbol.strip().upper() if isinstance(symbol, str) else ""
    if not sym:
        return _failure(symbol, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if not re.fullmatch(r"[A-Z0-9]{2,20}(?:/[A-Z0-9]{2,20})?", sym):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "KRAKEN_PAIR_FORMAT_INVALID")
    if timeframe not in _INTERVALS:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "KRAKEN_INTERVAL_UNSUPPORTED")

    vals = (start_time_ms, end_time_ms, as_of_ms, max_retries)
    if any(isinstance(value, bool) or not isinstance(value, int) for value in vals):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "REQUEST_PARAMETERS_INVALID")
    if start_time_ms <= 0 or end_time_ms < start_time_ms or as_of_ms <= 0:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "TIME_WINDOW_INVALID")
    if (
        max_retries < 0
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
    params = {
        "pair": sym,
        "interval": interval,
        "since": start_time_ms // 1000,
    }
    get = transport or _http_get
    payload = None
    for attempt in range(max_retries + 1):
        try:
            payload = get(f"{_BASE_URL}/0/public/OHLC", params, timeout)
            if isinstance(payload, dict) and isinstance(payload.get("error"), list):
                rate_limited = any(
                    isinstance(item, str) and "rate limit" in item.lower()
                    for item in payload["error"]
                )
                if rate_limited and attempt < max_retries:
                    sleep(backoff_seconds * (2 ** attempt))
                    continue
            break
        except KrakenProviderError as exc:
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
                f"KRAKEN_TRANSPORT_ERROR:{type(exc).__name__}",
            )

    if not isinstance(payload, dict) or not isinstance(payload.get("error"), list):
        return _failure(sym, timeframe, start_time_ms, effective_end, "KRAKEN_RESPONSE_ENVELOPE_INVALID")
    if payload["error"]:
        error_text = ";".join(str(item) for item in payload["error"])
        retryable = any("rate limit" in item.lower() for item in payload["error"] if isinstance(item, str))
        if retryable:
            return _failure(sym, timeframe, start_time_ms, effective_end, f"KRAKEN_API_RATE_LIMIT:{error_text}")
        return _failure(sym, timeframe, start_time_ms, effective_end, f"KRAKEN_API_ERROR:{error_text}")

    result = payload.get("result")
    if not isinstance(result, dict):
        return _failure(sym, timeframe, start_time_ms, effective_end, "KRAKEN_RESULT_INVALID")
    pair_keys = [key for key, value in result.items() if key != "last" and isinstance(value, list)]
    if len(pair_keys) != 1:
        return _failure(sym, timeframe, start_time_ms, effective_end, "KRAKEN_PAIR_RESULT_AMBIGUOUS")
    rows = result[pair_keys[0]]
    if not isinstance(rows, list):
        return _failure(sym, timeframe, start_time_ms, effective_end, "KRAKEN_OHLC_ROWS_INVALID")
    if len(rows) > _MAX_ROWS:
        return _failure(sym, timeframe, start_time_ms, effective_end, "KRAKEN_RESPONSE_EXCEEDS_720_ROWS")

    # The final row is always the current, not-yet-committed candle per Kraken.
    committed_rows = rows[:-1]
    warnings = []
    if rows:
        warnings.append("KRAKEN_CURRENT_UNCOMMITTED_ROW_EXCLUDED")
    if not committed_rows:
        return _failure(
            sym, timeframe, start_time_ms, effective_end,
            "NO_ADAPTABLE_ROWS", received_rows=len(rows), pages=1,
            warnings=warnings,
        )

    timestamps = []
    raw = []
    for index, row in enumerate(committed_rows):
        if not isinstance(row, (list, tuple)) or len(row) < 8:
            warnings.append(f"KRAKEN_ROW_MALFORMED:ROW_{index}")
            continue
        try:
            raw_ts = row[0]
            if isinstance(raw_ts, bool) or not isinstance(raw_ts, (int, float)):
                raise ValueError("timestamp")
            opened_sec = int(raw_ts)
            if opened_sec < 0 or float(raw_ts) != opened_sec:
                raise ValueError("timestamp")
            opened_ms = opened_sec * 1000
            timestamps.append(opened_ms)
            if opened_ms < start_time_ms or opened_ms > effective_end:
                warnings.append(f"KRAKEN_ROW_OUTSIDE_REQUEST_WINDOW:{opened_sec}")
                continue
            # Kraken OHLC columns: time, open, high, low, close, VWAP, volume, count.
            raw.append({
                "open_time": opened_ms,
                "close_time": opened_ms + duration - 1,
                "open": row[1], "high": row[2], "low": row[3],
                "close": row[4], "volume": row[6],
            })
        except (TypeError, ValueError, OverflowError, IndexError):
            warnings.append(f"KRAKEN_ROW_MALFORMED:ROW_{index}")

    if not timestamps:
        return _failure(
            sym, timeframe, start_time_ms, effective_end,
            "KRAKEN_NO_VALID_CANDLE_TIMESTAMPS",
            received_rows=len(rows), pages=1, warnings=warnings,
        )

    oldest_returned = min(timestamps)
    if oldest_returned > start_time_ms:
        return _failure(
            sym, timeframe, start_time_ms, effective_end,
            "KRAKEN_HISTORY_WINDOW_UNAVAILABLE_720_LIMIT",
            received_rows=len(rows), pages=1,
            warnings=warnings + [f"KRAKEN_OLDEST_AVAILABLE_OPEN_MS:{oldest_returned}"],
        )

    adapted = adapt_standard_rows(
        symbol=sym, timeframe=timeframe, as_of=as_of_ms,
        rows=raw, timestamp_unit="ms",
    )
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return KrakenFetchResult(
            None, "kraken", "spot", sym, timeframe, start_time_ms,
            effective_end, len(rows), 0, 1, errors=adapted.errors,
            warnings=tuple(dict.fromkeys(warnings)),
        )
    return KrakenFetchResult(
        adapted.request, "kraken", "spot", sym, timeframe,
        start_time_ms, effective_end, len(rows), adapted.accepted_rows, 1,
        warnings=tuple(dict.fromkeys(warnings)),
    )


def _failure(symbol, timeframe, start, end, error, *,
             received_rows=0, pages=0, warnings=()):
    return KrakenFetchResult(
        None, "kraken", "spot", symbol, timeframe, start, end,
        received_rows, 0, pages, errors=(error,),
        warnings=tuple(warnings),
    )
