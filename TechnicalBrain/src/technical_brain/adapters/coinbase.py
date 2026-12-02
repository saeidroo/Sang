"""Historical Coinbase Exchange Spot OHLCV adapter; public REST only."""
from __future__ import annotations

import json
import math
import re
import time
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ..contracts import AnalysisRequest
from .standard import adapt_standard_rows

_BASE_URL = "https://api.exchange.coinbase.com"
_MAX_CANDLES = 300
_INTERVALS = {
    "1m": (60, 60_000), "5m": (300, 300_000),
    "15m": (900, 900_000), "1h": (3600, 3_600_000),
    "6h": (21600, 21_600_000), "1d": (86400, 86_400_000),
}


class CoinbaseProviderError(RuntimeError):
    """Bounded, source-specific Coinbase Exchange REST failure."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class CoinbaseFetchResult:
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


def _iso_utc(timestamp_ms: int) -> str:
    return datetime.fromtimestamp(
        timestamp_ms / 1000, tz=timezone.utc
    ).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _http_get(url: str, params: dict, timeout: float):
    request = Request(
        f"{url}?{urlencode(params)}",
        headers={
            "Accept": "application/json",
            "User-Agent": "TechnicalBrain/0.1",
        },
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
        raise CoinbaseProviderError(
            f"COINBASE_HTTP_{exc.code}:{detail}",
            status_code=exc.code, retry_after=retry_after,
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise CoinbaseProviderError(
            f"COINBASE_NETWORK_ERROR:{type(exc).__name__}"
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CoinbaseProviderError("COINBASE_RESPONSE_NOT_VALID_JSON") from exc


def fetch_coinbase_spot_ohlcv(
    *, symbol: str, timeframe: str, start_time_ms: int, end_time_ms: int,
    as_of_ms: int, limit: int = _MAX_CANDLES, max_pages: int = 1000,
    timeout: float = 10.0, max_retries: int = 2,
    backoff_seconds: float = 0.5, transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> CoinbaseFetchResult:
    """Fetch complete bounded Spot history in sequential <=300-candle windows.

    Coinbase returns newest-first rows [time, low, high, open, close, volume].
    Empty buckets are normal when no trades occurred, so pagination advances
    by requested time windows rather than stopping on a short/empty page.
    """
    sym = symbol.strip().upper() if isinstance(symbol, str) else ""
    if not sym:
        return _failure(symbol, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if not re.fullmatch(r"[A-Z0-9]{2,20}-[A-Z0-9]{2,20}", sym):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "COINBASE_PRODUCT_ID_INVALID")
    if timeframe not in _INTERVALS:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "COINBASE_INTERVAL_UNSUPPORTED")

    vals = (start_time_ms, end_time_ms, as_of_ms, limit, max_pages, max_retries)
    if any(isinstance(value, bool) or not isinstance(value, int) for value in vals):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "REQUEST_PARAMETERS_INVALID")
    if start_time_ms <= 0 or end_time_ms < start_time_ms or as_of_ms <= 0:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "TIME_WINDOW_INVALID")
    if (
        not 1 <= limit <= _MAX_CANDLES or max_pages < 1 or max_retries < 0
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

    granularity, duration = _INTERVALS[timeframe]
    cursor_ms = (start_time_ms // duration) * duration
    final_open_ms = (effective_end // duration) * duration
    get = transport or _http_get
    raw, received, pages, warnings = [], 0, 0, []

    while cursor_ms <= final_open_ms:
        page_end_ms = min(final_open_ms, cursor_ms + (limit - 1) * duration)
        params = {
            "start": _iso_utc(cursor_ms),
            "end": _iso_utc(page_end_ms),
            "granularity": str(granularity),
        }
        payload = None
        for attempt in range(max_retries + 1):
            try:
                payload = get(
                    f"{_BASE_URL}/products/{sym}/candles", params, timeout
                )
                break
            except CoinbaseProviderError as exc:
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
                    f"COINBASE_TRANSPORT_ERROR:{type(exc).__name__}",
                    received_rows=received, pages=pages, warnings=warnings,
                )

        if isinstance(payload, dict) and payload.get("message"):
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                f"COINBASE_API_ERROR:{payload['message']}",
                received_rows=received, pages=pages, warnings=warnings,
            )
        if not isinstance(payload, list):
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "COINBASE_RESPONSE_SHAPE_INVALID",
                received_rows=received, pages=pages, warnings=warnings,
            )
        if len(payload) > _MAX_CANDLES:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "COINBASE_RESPONSE_EXCEEDS_300_CANDLES",
                received_rows=received + len(payload), pages=pages,
                warnings=warnings,
            )

        pages += 1
        received += len(payload)
        page_timestamps = []
        for index, row in enumerate(payload):
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                warnings.append(f"COINBASE_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")
                continue
            try:
                raw_ts = row[0]
                if isinstance(raw_ts, bool) or not (
                    isinstance(raw_ts, int)
                    or (isinstance(raw_ts, str) and raw_ts.isdigit())
                ):
                    raise ValueError("timestamp")
                opened_sec = int(raw_ts)
                if opened_sec < 0:
                    raise ValueError("timestamp")
                opened_ms = opened_sec * 1000
                page_timestamps.append(opened_ms)
                if opened_ms < max(cursor_ms, start_time_ms) or opened_ms > min(page_end_ms, effective_end):
                    warnings.append(f"COINBASE_ROW_OUTSIDE_PAGE_WINDOW:{opened_sec}")
                    continue
                # Coinbase order: timestamp, low, high, open, close, volume.
                raw.append({
                    "open_time": opened_ms,
                    "close_time": opened_ms + duration - 1,
                    "open": row[3], "high": row[2], "low": row[1],
                    "close": row[4], "volume": row[5],
                })
            except (TypeError, ValueError, OverflowError, IndexError):
                warnings.append(f"COINBASE_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")

        if payload and not page_timestamps:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "COINBASE_PAGE_HAS_NO_VALID_TIMESTAMPS",
                received_rows=received, pages=pages, warnings=warnings,
            )
        if page_end_ms >= final_open_ms:
            break
        next_cursor = page_end_ms + duration
        if next_cursor <= cursor_ms:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "COINBASE_PAGINATION_CURSOR_DID_NOT_ADVANCE",
                received_rows=received, pages=pages, warnings=warnings,
            )
        cursor_ms = next_cursor
        if pages >= max_pages:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "COINBASE_MAX_PAGES_REACHED",
                received_rows=received, pages=pages, warnings=warnings,
            )

    adapted = adapt_standard_rows(
        symbol=sym, timeframe=timeframe, as_of=as_of_ms,
        rows=raw, timestamp_unit="ms",
    )
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return CoinbaseFetchResult(
            None, "coinbase", "spot", sym, timeframe, start_time_ms,
            effective_end, received, 0, pages, errors=adapted.errors,
            warnings=tuple(dict.fromkeys(warnings)),
        )
    return CoinbaseFetchResult(
        adapted.request, "coinbase", "spot", sym, timeframe,
        start_time_ms, effective_end, received, adapted.accepted_rows, pages,
        warnings=tuple(dict.fromkeys(warnings)),
    )


def _failure(symbol, timeframe, start, end, error, *,
             received_rows=0, pages=0, warnings=()):
    return CoinbaseFetchResult(
        None, "coinbase", "spot", symbol, timeframe, start, end,
        received_rows, 0, pages, errors=(error,),
        warnings=tuple(warnings),
    )
