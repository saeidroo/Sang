"""BingX Spot OHLCV adapter using current and historical public REST routes."""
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

_BASE_URL = "https://open-api.bingx.com"
_CURRENT_KLINE_PATH = "/openApi/spot/v2/market/kline"
_HISTORICAL_KLINE_PATH = "/openApi/market/his/v1/kline"
_MAX_LIMIT = 500
_INTERVALS = {
    "1m": (60_000, "1m"), "3m": (180_000, "3m"),
    "5m": (300_000, "5m"), "15m": (900_000, "15m"),
    "30m": (1_800_000, "30m"), "1h": (3_600_000, "1h"),
    "2h": (7_200_000, "2h"), "4h": (14_400_000, "4h"),
    "6h": (21_600_000, "6h"), "8h": (28_800_000, "8h"),
    "12h": (43_200_000, "12h"), "1d": (86_400_000, "1d"),
    "3d": (259_200_000, "3d"), "1w": (604_800_000, "1w"),
}


class BingXProviderError(RuntimeError):
    """Bounded, source-specific BingX public REST failure."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class BingXFetchResult:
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
    source_endpoints: tuple[str, ...] = ()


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
        raise BingXProviderError(
            f"BINGX_HTTP_{exc.code}:{detail}",
            status_code=exc.code, retry_after=retry_after,
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise BingXProviderError(
            f"BINGX_NETWORK_ERROR:{type(exc).__name__}"
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BingXProviderError("BINGX_RESPONSE_NOT_VALID_JSON") from exc


def fetch_bingx_spot_ohlcv(
    *, symbol: str, timeframe: str, start_time_ms: int, end_time_ms: int,
    as_of_ms: int, limit: int = _MAX_LIMIT, max_pages: int = 1000,
    timeout: float = 10.0, max_retries: int = 2,
    backoff_seconds: float = 1.0, transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> BingXFetchResult:
    """Fetch Spot candles through bounded current/history public REST routes.

    BingX row schema is [openTime, open, high, low, close, baseVolume,
    closeTime, quoteVolume]. The explicit closeTime is retained. The current
    Spot Kline route is tried first; API 100204 falls back to the historical
    Kline route for the exact same symbol, market, interval and time window.
    Empty successful pages do not stop time-window pagination.
    """
    sym = symbol.strip().upper() if isinstance(symbol, str) else ""
    if not sym:
        return _failure(symbol, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if not re.fullmatch(r"[A-Z0-9]{2,20}-[A-Z0-9]{2,20}", sym):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "BINGX_SPOT_SYMBOL_FORMAT_INVALID")
    if timeframe not in _INTERVALS:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "BINGX_INTERVAL_UNSUPPORTED")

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

    duration, interval = _INTERVALS[timeframe]
    # Align to candle-open boundaries; weekly candles are Monday 00:00 UTC.
    alignment_origin = 4 * 86_400_000 if timeframe == "1w" else 0
    cursor_ms = alignment_origin + ((start_time_ms - alignment_origin) // duration) * duration
    final_open_ms = alignment_origin + ((effective_end - alignment_origin) // duration) * duration
    get = transport or _http_get
    raw, received, pages, warnings = [], 0, 0, []
    last_request_at = None
    used_endpoints = []

    while cursor_ms <= final_open_ms:
        page_end_ms = min(final_open_ms, cursor_ms + (limit - 1) * duration)
        params = {
            "symbol": sym, "interval": interval,
            "startTime": cursor_ms, "endTime": page_end_ms, "limit": limit,
        }
        payload = None
        selected_endpoint = None
        for route_index, endpoint in enumerate(
            (_CURRENT_KLINE_PATH, _HISTORICAL_KLINE_PATH)
        ):
            for attempt in range(max_retries + 1):
                if last_request_at is not None:
                    sleep(max(0.0, 1.05 - (time.monotonic() - last_request_at)))
                last_request_at = time.monotonic()
                try:
                    payload = get(f"{_BASE_URL}{endpoint}", params, timeout)
                    if isinstance(payload, dict) and payload.get("code") not in (0, "0", None):
                        code = str(payload.get("code"))
                        if code in {"100410", "100500"}:
                            raise BingXProviderError(
                                f"BINGX_API_RETRYABLE_{code}:{payload.get('msg', '')}",
                                status_code=429 if code == "100410" else 503,
                            )
                    break
                except BingXProviderError as exc:
                    retryable = exc.status_code == 429 or (
                        exc.status_code is not None and 500 <= exc.status_code < 600
                    ) or exc.status_code is None
                    if not retryable or attempt >= max_retries:
                        return _failure(
                            sym, timeframe, start_time_ms, effective_end, str(exc),
                            received_rows=received, pages=pages, warnings=warnings,
                            source_endpoints=used_endpoints,
                        )
                    try:
                        delay = max(0.0, float(exc.retry_after)) if exc.retry_after else backoff_seconds * (2 ** attempt)
                    except (TypeError, ValueError):
                        delay = backoff_seconds * (2 ** attempt)
                    sleep(delay)
                except Exception as exc:
                    return _failure(
                        sym, timeframe, start_time_ms, effective_end,
                        f"BINGX_TRANSPORT_ERROR:{type(exc).__name__}",
                        received_rows=received, pages=pages, warnings=warnings,
                        source_endpoints=used_endpoints,
                    )

            if route_index == 0 and isinstance(payload, dict) and str(payload.get("code")) == "100204":
                warnings.append("BINGX_SPOT_V2_KLINE_100204_FALLBACK_TO_HISTORICAL_KLINE")
                continue
            selected_endpoint = endpoint
            break

        if isinstance(payload, dict) and payload.get("code") not in (0, "0", None):
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                f"BINGX_API_ERROR:{payload.get('code')}:{payload.get('msg', '')}",
                received_rows=received, pages=pages, warnings=warnings,
                source_endpoints=used_endpoints,
            )
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "BINGX_RESPONSE_SHAPE_INVALID",
                received_rows=received, pages=pages, warnings=warnings,
            )
        rows = payload["data"]
        if selected_endpoint is not None:
            used_endpoints.append(selected_endpoint)
        if len(rows) > limit or len(rows) > _MAX_LIMIT:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "BINGX_RESPONSE_EXCEEDS_REQUESTED_LIMIT",
                received_rows=received + len(rows), pages=pages, warnings=warnings,
            )

        pages += 1
        received += len(rows)
        for index, row in enumerate(rows):
            if not isinstance(row, (list, tuple)) or len(row) < 7:
                warnings.append(f"BINGX_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")
                continue
            try:
                opened, closed = row[0], row[6]
                if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in (opened, closed)):
                    raise ValueError("timestamp")
                opened, closed = int(opened), int(closed)
                if opened < cursor_ms or opened > page_end_ms:
                    warnings.append(f"BINGX_ROW_OUTSIDE_PAGE_WINDOW:{opened}")
                    continue
                raw.append({
                    "open_time": opened, "close_time": closed,
                    "open": row[1], "high": row[2], "low": row[3],
                    "close": row[4], "volume": row[5],
                })
            except (TypeError, ValueError, OverflowError, IndexError):
                warnings.append(f"BINGX_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")

        next_cursor = cursor_ms + limit * duration
        if next_cursor <= cursor_ms:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "BINGX_PAGINATION_CURSOR_DID_NOT_ADVANCE",
                received_rows=received, pages=pages, warnings=warnings,
            )
        cursor_ms = next_cursor
        if pages >= max_pages and cursor_ms <= final_open_ms:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "BINGX_MAX_PAGES_REACHED",
                received_rows=received, pages=pages, warnings=warnings,
            )

    adapted = adapt_standard_rows(
        symbol=sym, timeframe=timeframe, as_of=as_of_ms,
        rows=raw, timestamp_unit="ms",
    )
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return BingXFetchResult(
            None, "bingx", "spot", sym, timeframe, start_time_ms,
            effective_end, received, 0, pages, errors=adapted.errors,
            warnings=tuple(dict.fromkeys(warnings)),
            source_endpoints=tuple(dict.fromkeys(used_endpoints)),
        )
    return BingXFetchResult(
        adapted.request, "bingx", "spot", sym, timeframe,
        start_time_ms, effective_end, received, adapted.accepted_rows, pages,
        warnings=tuple(dict.fromkeys(warnings)),
        source_endpoints=tuple(dict.fromkeys(used_endpoints)),
    )


def _failure(symbol, timeframe, start, end, error, *,
             received_rows=0, pages=0, warnings=(), source_endpoints=()):
    return BingXFetchResult(
        None, "bingx", "spot", symbol, timeframe, start, end,
        received_rows, 0, pages, errors=(error,),
        warnings=tuple(warnings),
        source_endpoints=tuple(dict.fromkeys(source_endpoints)),
    )
