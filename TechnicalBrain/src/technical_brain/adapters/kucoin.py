"""Historical KuCoin Spot OHLCV adapter; public REST only.

The classic Spot candles endpoint returns newest-first rows:
[time_seconds, open, close, high, low, volume, turnover].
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

_BASE_URL = "https://api.kucoin.com"
_INTERVALS = {
    "1m": ("1min", 60_000), "3m": ("3min", 180_000),
    "5m": ("5min", 300_000), "15m": ("15min", 900_000),
    "30m": ("30min", 1_800_000), "1h": ("1hour", 3_600_000),
    "2h": ("2hour", 7_200_000), "4h": ("4hour", 14_400_000),
    "6h": ("6hour", 21_600_000), "8h": ("8hour", 28_800_000),
    "12h": ("12hour", 43_200_000), "1d": ("1day", 86_400_000),
    "1w": ("1week", 604_800_000),
}
_MAX_LIMIT = 1500


class KuCoinProviderError(RuntimeError):
    """Bounded, source-specific KuCoin REST failure."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class KuCoinFetchResult:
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
        raise KuCoinProviderError(
            f"KUCOIN_HTTP_{exc.code}:{detail}",
            status_code=exc.code, retry_after=retry_after,
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise KuCoinProviderError(
            f"KUCOIN_NETWORK_ERROR:{type(exc).__name__}"
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise KuCoinProviderError("KUCOIN_RESPONSE_NOT_VALID_JSON") from exc


def fetch_kucoin_spot_ohlcv(
    *, symbol: str, timeframe: str, start_time_ms: int, end_time_ms: int,
    as_of_ms: int, limit: int = _MAX_LIMIT, timeout: float = 10.0,
    max_retries: int = 2, backoff_seconds: float = 0.5,
    transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> KuCoinFetchResult:
    """Fetch a bounded historical Spot window using time-based backward pages.

    The provider accepts startAt/endAt in Unix seconds and returns at most
    1500 rows. Missing intervals with no trades are normal provider behavior.
    """
    sym = symbol.strip().upper() if isinstance(symbol, str) else ""
    if not sym:
        return _failure(symbol, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if "-" not in sym or sym.startswith("-") or sym.endswith("-"):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "KUCOIN_SYMBOL_FORMAT_INVALID")
    if timeframe not in _INTERVALS:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "KUCOIN_INTERVAL_UNSUPPORTED")
    vals = (start_time_ms, end_time_ms, as_of_ms, limit, max_retries)
    if any(isinstance(v, bool) or not isinstance(v, int) for v in vals):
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
    start_sec = start_time_ms // 1000
    cursor_end_sec = effective_end // 1000
    get = transport or _http_get
    raw, received, pages, warnings = [], 0, 0, []

    while cursor_end_sec >= start_sec:
        params = {
            "symbol": sym, "type": interval,
            "startAt": start_sec, "endAt": cursor_end_sec,
        }
        payload = None
        for attempt in range(max_retries + 1):
            try:
                payload = get(f"{_BASE_URL}/api/v1/market/candles", params, timeout)
                if isinstance(payload, dict) and str(payload.get("code")) == "429000":
                    if attempt < max_retries:
                        sleep(backoff_seconds * (2 ** attempt))
                        continue
                    return _failure(
                        sym, timeframe, start_time_ms, effective_end,
                        "KUCOIN_API_429000:rate limit",
                        received_rows=received, pages=pages, warnings=warnings,
                    )
                break
            except KuCoinProviderError as exc:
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
                    f"KUCOIN_TRANSPORT_ERROR:{type(exc).__name__}",
                    received_rows=received, pages=pages, warnings=warnings,
                )

        if not isinstance(payload, dict) or str(payload.get("code")) != "200000":
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "KUCOIN_RESPONSE_ENVELOPE_INVALID",
                received_rows=received, pages=pages, warnings=warnings,
            )
        rows = payload.get("data")
        if not isinstance(rows, list):
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "KUCOIN_RESPONSE_DATA_INVALID",
                received_rows=received, pages=pages, warnings=warnings,
            )
        pages += 1
        received += len(rows)
        if not rows:
            break

        page_times = []
        for index, row in enumerate(rows):
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                warnings.append(f"KUCOIN_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")
                continue
            try:
                raw_ts = row[0]
                if isinstance(raw_ts, bool) or not (
                    isinstance(raw_ts, int)
                    or (isinstance(raw_ts, str) and raw_ts.isdigit())
                ):
                    raise ValueError
                opened_sec = int(raw_ts)
                if opened_sec < 0:
                    raise ValueError
                page_times.append(opened_sec)
                opened_ms = opened_sec * 1000
                if opened_ms < start_time_ms or opened_ms > effective_end:
                    warnings.append(f"KUCOIN_ROW_OUTSIDE_REQUEST_WINDOW:{opened_sec}")
                    continue
                # KuCoin's classic Spot response order is open, close, high, low.
                raw.append({
                    "open_time": opened_sec,
                    "close_time": opened_sec + (duration // 1000) - 1,
                    "open": row[1], "close": row[2],
                    "high": row[3], "low": row[4], "volume": row[5],
                })
            except (TypeError, ValueError, OverflowError):
                warnings.append(f"KUCOIN_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")

        if not page_times:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "KUCOIN_PAGE_HAS_NO_VALID_TIMESTAMPS",
                received_rows=received, pages=pages, warnings=warnings,
            )
        oldest = min(page_times)
        if len(rows) < limit or oldest <= start_sec:
            break
        next_end = oldest - 1
        if next_end >= cursor_end_sec:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "KUCOIN_PAGINATION_CURSOR_DID_NOT_ADVANCE",
                received_rows=received, pages=pages, warnings=warnings,
            )
        cursor_end_sec = next_end

    adapted = adapt_standard_rows(
        symbol=sym, timeframe=timeframe, as_of=as_of_ms,
        rows=raw, timestamp_unit="s",
    )
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return KuCoinFetchResult(
            None, "kucoin", "spot", sym, timeframe, start_time_ms,
            effective_end, received, 0, pages, errors=adapted.errors,
            warnings=tuple(dict.fromkeys(warnings)),
        )
    return KuCoinFetchResult(
        adapted.request, "kucoin", "spot", sym, timeframe,
        start_time_ms, effective_end, received, adapted.accepted_rows, pages,
        warnings=tuple(dict.fromkeys(warnings)),
    )


def _failure(symbol, timeframe, start, end, error, *,
             received_rows=0, pages=0, warnings=()):
    return KuCoinFetchResult(
        None, "kucoin", "spot", symbol, timeframe, start, end,
        received_rows, 0, pages, errors=(error,),
        warnings=tuple(warnings),
    )
