"""Historical Nobitex Spot OHLCV adapter using the public TradingView UDF API.

The endpoint returns parallel OHLCV arrays with candle-open timestamps in
Unix seconds. It is an exchange-local Spot feed; IRT/USDT pairs are never
merged with similarly named symbols from other venues.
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

_BASE_URL = "https://apiv2.nobitex.ir"
_PATH = "/market/udf/history"
_MAX_CANDLES = 500
# Conservative UTC floor after the start of Iranian calendar year 1401.
# Nobitex documents minute-candle availability only from year 1401, without
# publishing an exact UTC boundary; this later boundary avoids false coverage.
_MINUTE_HISTORY_FLOOR_MS = 1_647_820_800_000  # 2022-03-21 00:00:00 UTC
_INTERVALS = {
    "1m": (60, "1"), "5m": (300, "5"), "15m": (900, "15"),
    "30m": (1_800, "30"), "1h": (3_600, "60"),
    "3h": (10_800, "180"), "4h": (14_400, "240"),
    "6h": (21_600, "360"), "12h": (43_200, "720"),
    "1d": (86_400, "D"), "2d": (172_800, "2D"),
    "3d": (259_200, "3D"),
}


class NobitexProviderError(RuntimeError):
    """Bounded, source-specific Nobitex public REST failure."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class NobitexFetchResult:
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
    price_unit: str
    volume_unit: str
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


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
        raise NobitexProviderError(
            f"NOBITEX_HTTP_{exc.code}:{detail}",
            status_code=exc.code, retry_after=retry_after,
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise NobitexProviderError(
            f"NOBITEX_NETWORK_ERROR:{type(exc).__name__}"
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise NobitexProviderError("NOBITEX_RESPONSE_NOT_VALID_JSON") from exc


def fetch_nobitex_spot_ohlcv(
    *, symbol: str, timeframe: str, start_time_ms: int, end_time_ms: int,
    as_of_ms: int, limit: int = _MAX_CANDLES, max_pages: int = 1000,
    timeout: float = 10.0, max_retries: int = 2,
    backoff_seconds: float = 0.5, transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> NobitexFetchResult:
    """Fetch complete historical Spot candles from Nobitex UDF history.

    Public documentation defines Unix-second candle-start timestamps, OHLCV
    parallel arrays, 500 candles maximum per page, and page-based pagination.
    """
    sym = symbol.strip().upper() if isinstance(symbol, str) else ""
    if not sym:
        return _failure(symbol, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if not re.fullmatch(r"[A-Z0-9]{3,30}", sym):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "NOBITEX_SYMBOL_INVALID")
    if timeframe not in _INTERVALS:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "NOBITEX_INTERVAL_UNSUPPORTED")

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

    duration_sec, resolution = _INTERVALS[timeframe]
    if duration_sec < 86_400 and start_time_ms < _MINUTE_HISTORY_FLOOR_MS:
        return _failure(
            sym, timeframe, start_time_ms, effective_end,
            "NOBITEX_INTRADAY_HISTORY_BEFORE_CONSERVATIVE_1401_FLOOR",
        )
    start_sec = start_time_ms // 1000
    end_sec = effective_end // 1000
    get = transport or _http_get
    raw, received, pages, warnings = [], 0, 0, []
    last_page_count = 0
    if sym.endswith("IRT"):
        warnings.append("NOBITEX_IRT_UDF_PRICE_UNIT_TOMAN_ORDERBOOK_RIAL_10X_LIVE_VERIFIED")
    if timeframe in {"1d", "2d", "3d"}:
        warnings.append("NOBITEX_DAILY_BOUNDARY_TIMEZONE_NOT_EXPLICIT_IN_DOCS")

    while pages < max_pages:
        page_number = pages + 1
        params = {
            "symbol": sym,
            "resolution": resolution,
            "from": start_sec,
            "to": end_sec,
            "page": page_number,
        }
        payload = None
        for attempt in range(max_retries + 1):
            try:
                payload = get(f"{_BASE_URL}{_PATH}", params, timeout)
                break
            except NobitexProviderError as exc:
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
                    f"NOBITEX_TRANSPORT_ERROR:{type(exc).__name__}",
                    received_rows=received, pages=pages, warnings=warnings,
                )

        if not isinstance(payload, dict):
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "NOBITEX_RESPONSE_ENVELOPE_INVALID",
                received_rows=received, pages=pages, warnings=warnings,
            )
        status = payload.get("s")
        if status == "no_data":
            break
        if status != "ok":
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                f"NOBITEX_API_ERROR:{status}:{payload.get('errmsg', '')}",
                received_rows=received, pages=pages, warnings=warnings,
            )

        keys = ("t", "o", "h", "l", "c", "v")
        arrays = [payload.get(key) for key in keys]
        if any(not isinstance(values, list) for values in arrays):
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "NOBITEX_RESPONSE_ARRAYS_INVALID",
                received_rows=received, pages=pages, warnings=warnings,
            )
        lengths = {len(values) for values in arrays}
        if len(lengths) != 1:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "NOBITEX_RESPONSE_ARRAY_LENGTH_MISMATCH",
                received_rows=received, pages=pages, warnings=warnings,
            )
        count = len(arrays[0])
        last_page_count = count
        if count > limit or count > _MAX_CANDLES:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "NOBITEX_RESPONSE_EXCEEDS_REQUESTED_LIMIT",
                received_rows=received + count, pages=pages, warnings=warnings,
            )
        pages += 1
        received += count
        for index in range(count):
            try:
                raw_ts = arrays[0][index]
                if isinstance(raw_ts, bool) or not isinstance(raw_ts, int):
                    raise ValueError("timestamp")
                opened_sec = raw_ts
                if opened_sec <= 0:
                    raise ValueError("timestamp")
                opened_ms = opened_sec * 1000
                if opened_ms < start_time_ms or opened_ms > effective_end:
                    warnings.append(f"NOBITEX_ROW_OUTSIDE_REQUEST_WINDOW:{opened_sec}")
                    continue
                raw.append({
                    "open_time": opened_ms,
                    "close_time": opened_ms + duration_sec * 1000 - 1,
                    "open": arrays[1][index], "high": arrays[2][index],
                    "low": arrays[3][index], "close": arrays[4][index],
                    "volume": arrays[5][index],
                })
            except (TypeError, ValueError, OverflowError, IndexError):
                warnings.append(f"NOBITEX_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")

        if count < limit:
            break

    if pages >= max_pages and last_page_count == limit:
        # A full final page may mean additional rows exist; do not silently
        # present the fetched prefix as complete history.
        return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "NOBITEX_MAX_PAGES_REACHED",
                received_rows=received, pages=pages, warnings=warnings,
            )

    adapted = adapt_standard_rows(
        symbol=sym, timeframe=timeframe, as_of=as_of_ms,
        rows=raw, timestamp_unit="ms",
    )
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return NobitexFetchResult(
            None, "nobitex", "spot", sym, timeframe, start_time_ms,
            effective_end, received, 0, pages, _price_unit(sym), "BASE_ASSET",
            errors=adapted.errors, warnings=tuple(dict.fromkeys(warnings)),
        )
    return NobitexFetchResult(
        adapted.request, "nobitex", "spot", sym, timeframe,
        start_time_ms, effective_end, received, adapted.accepted_rows, pages,
        _price_unit(sym), "BASE_ASSET",
        warnings=tuple(dict.fromkeys(warnings)),
    )


def _price_unit(symbol: str) -> str:
    """Return the verified price scale for IRT pairs, otherwise stay explicit."""
    return "TOMAN" if isinstance(symbol, str) and symbol.upper().endswith("IRT") else "QUOTE_ASSET_NATIVE"


def _failure(symbol, timeframe, start, end, error, *,
             received_rows=0, pages=0, warnings=()):
    return NobitexFetchResult(
        None, "nobitex", "spot", symbol, timeframe, start, end,
        received_rows, 0, pages, _price_unit(symbol), "BASE_ASSET",
        errors=(error,), warnings=tuple(warnings),
    )
