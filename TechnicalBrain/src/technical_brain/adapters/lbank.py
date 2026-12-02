"""Historical LBank V3 Spot OHLCV adapter; public REST only.

The V3 Kline schema labels its millisecond field only as timestamp and does
not define whether it is candle-open or candle-close time. The caller must
explicitly confirm timestamp_semantics="open"; this adapter never guesses.
"""
from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from ..contracts import AnalysisRequest
from .standard import adapt_standard_rows

_BASE_URL = "https://openapi.lbank.com"
_PATH = "/api/v3/market/kline"
_MAX_LIMIT = 1000
_INTERVALS = {
    "1m": (60_000, "1m"), "3m": (180_000, "3m"),
    "5m": (300_000, "5m"), "15m": (900_000, "15m"),
    "30m": (1_800_000, "30m"), "1h": (3_600_000, "1h"),
    "2h": (7_200_000, "2h"), "4h": (14_400_000, "4h"),
    "6h": (21_600_000, "6h"), "8h": (28_800_000, "8h"),
    "12h": (43_200_000, "12h"),
}


class LBankProviderError(RuntimeError):
    """Bounded, source-specific LBank public REST failure."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class LBankFetchResult:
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


def _http_post(url: str, body: dict, timeout: float):
    request = Request(
        url,
        data=json.dumps(body, separators=(",", ":")).encode("utf-8"),
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "TechnicalBrain/0.1",
        },
        method="POST",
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
        raise LBankProviderError(
            f"LBANK_HTTP_{exc.code}:{detail}",
            status_code=exc.code, retry_after=retry_after,
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise LBankProviderError(
            f"LBANK_NETWORK_ERROR:{type(exc).__name__}"
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LBankProviderError("LBANK_RESPONSE_NOT_VALID_JSON") from exc


def fetch_lbank_spot_ohlcv(
    *, symbol: str, timeframe: str, start_time_ms: int, end_time_ms: int,
    as_of_ms: int, timestamp_semantics: str | None = None,
    limit: int = _MAX_LIMIT, max_pages: int = 1000,
    timeout: float = 10.0, max_retries: int = 2,
    backoff_seconds: float = 0.5, transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> LBankFetchResult:
    """Fetch complete historical Spot candles from LBank V3.

    Official response fields are timestamp(ms), OHLC, qty (base volume)
    and amount (turnover). Caller confirmation of timestamp semantics is
    mandatory because the official schema does not define the boundary.
    """
    sym = symbol.strip().lower() if isinstance(symbol, str) else ""
    if not sym:
        return _failure(symbol, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if not re.fullmatch(r"[a-z0-9]{2,20}_[a-z0-9]{2,20}", sym):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "LBANK_SPOT_SYMBOL_FORMAT_INVALID")
    if timeframe not in _INTERVALS:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "LBANK_INTERVAL_UNSUPPORTED")
    if timestamp_semantics != "open":
        return _failure(
            sym, timeframe, start_time_ms, end_time_ms,
            "LBANK_TIMESTAMP_SEMANTICS_CONFIRMATION_REQUIRED",
        )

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
    cursor_ms = (start_time_ms // duration) * duration
    final_open_ms = (effective_end // duration) * duration
    post = transport or _http_post
    raw, received, pages = [], 0, 0
    warnings = [
        "LBANK_TIMESTAMP_OPEN_SEMANTICS_CALLER_CONFIRMED",
        "LBANK_INTRADAY_INTERVALS_ONLY_BOUNDARY_TIMEZONE_UNDOCUMENTED",
    ]

    while cursor_ms <= final_open_ms:
        page_end_ms = min(final_open_ms, cursor_ms + (limit - 1) * duration)
        body = {
            "category": "spot", "symbol": sym, "interval": interval,
            "startTime": cursor_ms, "endTime": page_end_ms, "limit": limit,
        }
        payload = None
        for attempt in range(max_retries + 1):
            try:
                payload = post(f"{_BASE_URL}{_PATH}", body, timeout)
                if isinstance(payload, dict):
                    code = str(payload.get("code", ""))
                    if code in {"429", "10004", "500", "503"}:
                        raise LBankProviderError(
                            f"LBANK_API_RETRYABLE_{code}:{payload.get('message', '')}",
                            status_code=429 if code in {"429", "10004"} else 503,
                        )
                break
            except LBankProviderError as exc:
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
                    f"LBANK_TRANSPORT_ERROR:{type(exc).__name__}",
                    received_rows=received, pages=pages, warnings=warnings,
                )

        if not isinstance(payload, dict):
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "LBANK_RESPONSE_ENVELOPE_INVALID",
                received_rows=received, pages=pages, warnings=warnings,
            )
        code = str(payload.get("code", ""))
        if code != "200":
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                f"LBANK_API_ERROR:{code}:{payload.get('message', '')}",
                received_rows=received, pages=pages, warnings=warnings,
            )
        data = payload.get("data")
        rows = data.get("list") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "LBANK_RESPONSE_DATA_INVALID",
                received_rows=received, pages=pages, warnings=warnings,
            )
        if len(rows) > limit or len(rows) > _MAX_LIMIT:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "LBANK_RESPONSE_EXCEEDS_REQUESTED_LIMIT",
                received_rows=received + len(rows), pages=pages, warnings=warnings,
            )

        pages += 1
        received += len(rows)
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                warnings.append(f"LBANK_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")
                continue
            try:
                raw_ts = row.get("timestamp")
                if isinstance(raw_ts, bool) or not (
                    isinstance(raw_ts, int)
                    or (isinstance(raw_ts, str) and raw_ts.isdigit())
                ):
                    raise ValueError("timestamp")
                opened = int(raw_ts)
                if opened <= 0:
                    raise ValueError("timestamp")
                if opened < cursor_ms or opened > page_end_ms:
                    warnings.append(f"LBANK_ROW_OUTSIDE_PAGE_WINDOW:{opened}")
                    continue
                raw.append({
                    "open_time": opened, "close_time": opened + duration - 1,
                    "open": row.get("open"), "high": row.get("high"),
                    "low": row.get("low"), "close": row.get("close"),
                    "volume": row.get("qty"),
                })
            except (TypeError, ValueError, OverflowError):
                warnings.append(f"LBANK_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")

        next_cursor = cursor_ms + limit * duration
        if next_cursor <= cursor_ms:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "LBANK_PAGINATION_CURSOR_DID_NOT_ADVANCE",
                received_rows=received, pages=pages, warnings=warnings,
            )
        cursor_ms = next_cursor
        if pages >= max_pages and cursor_ms <= final_open_ms:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "LBANK_MAX_PAGES_REACHED",
                received_rows=received, pages=pages, warnings=warnings,
            )

    adapted = adapt_standard_rows(
        symbol=sym.upper().replace("_", ""),
        timeframe=timeframe, as_of=as_of_ms, rows=raw, timestamp_unit="ms",
    )
    warnings.extend(adapted.warnings)
    if adapted.request is None:
        return LBankFetchResult(
            None, "lbank", "spot", sym, timeframe, start_time_ms,
            effective_end, received, 0, pages, errors=adapted.errors,
            warnings=tuple(dict.fromkeys(warnings)),
        )
    return LBankFetchResult(
        adapted.request, "lbank", "spot", sym, timeframe,
        start_time_ms, effective_end, received, adapted.accepted_rows, pages,
        warnings=tuple(dict.fromkeys(warnings)),
    )


def _failure(symbol, timeframe, start, end, error, *,
             received_rows=0, pages=0, warnings=()):
    return LBankFetchResult(
        None, "lbank", "spot", symbol, timeframe, start, end,
        received_rows, 0, pages, errors=(error,),
        warnings=tuple(warnings),
    )
