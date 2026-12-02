"""Historical Gate.io Spot OHLCV adapter; public REST v4 only.

Gate Spot candlesticks are returned as arrays containing timestamp (seconds),
quote volume, close, high, low, open, and a closed flag. Some documented
response variants also expose base volume before the closed flag. The adapter
preserves the volume unit explicitly and never mixes units within one result.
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

_BASE_URL = "https://api.gateio.ws/api/v4"
_INTERVALS = {
    "1s": ("1s", 1_000), "10s": ("10s", 10_000),
    "1m": ("1m", 60_000), "5m": ("5m", 300_000),
    "15m": ("15m", 900_000), "30m": ("30m", 1_800_000),
    "1h": ("1h", 3_600_000), "4h": ("4h", 14_400_000),
    "8h": ("8h", 28_800_000), "1d": ("1d", 86_400_000),
    "7d": ("7d", 604_800_000),
}
_MAX_LIMIT = 1000


class GateProviderError(RuntimeError):
    """Bounded, source-specific Gate REST failure."""

    def __init__(self, message: str, *, status_code: int | None = None,
                 retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class GateFetchResult:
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
    volume_unit: str | None = None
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
        raise GateProviderError(
            f"GATE_HTTP_{exc.code}:{detail}",
            status_code=exc.code, retry_after=retry_after,
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise GateProviderError(
            f"GATE_NETWORK_ERROR:{type(exc).__name__}"
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GateProviderError("GATE_RESPONSE_NOT_VALID_JSON") from exc


def _is_bool_field(value) -> bool:
    return isinstance(value, bool) or (
        isinstance(value, str) and value.strip().lower() in {"true", "false"}
    )


def _bool_value(value) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
        return value.strip().lower() == "true"
    return None


def fetch_gate_spot_ohlcv(
    *, symbol: str, timeframe: str, start_time_ms: int, end_time_ms: int,
    as_of_ms: int, limit: int = _MAX_LIMIT, timeout: float = 10.0,
    max_retries: int = 2, backoff_seconds: float = 0.5,
    transport: Callable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> GateFetchResult:
    """Fetch a bounded historical Gate Spot window in time-range pages.

    Gate rejects limit when from/to are supplied, so pages are bounded by
    timestamp windows sized to contain no more than the requested point cap.
    """
    sym = symbol.strip().upper() if isinstance(symbol, str) else ""
    if not sym:
        return _failure(symbol, timeframe, start_time_ms, end_time_ms, "SYMBOL_EMPTY")
    if "_" not in sym or sym.startswith("_") or sym.endswith("_"):
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "GATE_SYMBOL_FORMAT_INVALID")
    if timeframe not in _INTERVALS:
        return _failure(sym, timeframe, start_time_ms, end_time_ms, "GATE_INTERVAL_UNSUPPORTED")
    vals = (start_time_ms, end_time_ms, as_of_ms, limit, max_retries)
    if any(isinstance(value, bool) or not isinstance(value, int) for value in vals):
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
    duration_sec = duration // 1000
    cursor_sec = start_time_ms // 1000
    final_sec = effective_end // 1000
    # A closed candle can only be accepted when its close boundary is <= as_of.
    get = transport or _http_get
    raw, received, pages, warnings, units = [], 0, 0, [], set()

    while cursor_sec <= final_sec:
        page_end_sec = min(final_sec, cursor_sec + (limit - 1) * duration_sec)
        params = {
            "currency_pair": sym,
            "from": cursor_sec,
            "to": page_end_sec,
            "interval": interval,
        }
        payload = None
        for attempt in range(max_retries + 1):
            try:
                payload = get(f"{_BASE_URL}/spot/candlesticks", params, timeout)
                break
            except GateProviderError as exc:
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
                    f"GATE_TRANSPORT_ERROR:{type(exc).__name__}",
                    received_rows=received, pages=pages, warnings=warnings,
                )

        if not isinstance(payload, list):
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "GATE_RESPONSE_SHAPE_INVALID",
                received_rows=received, pages=pages, warnings=warnings,
            )
        pages += 1
        received += len(payload)
        if not payload:
            if page_end_sec >= final_sec:
                break
            cursor_sec = page_end_sec + 1
            continue

        page_times = []
        for index, row in enumerate(payload):
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                warnings.append(f"GATE_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")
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
                page_times.append(opened_sec)
                opened_ms = opened_sec * 1000
                if opened_ms < start_time_ms or opened_ms > effective_end:
                    warnings.append(f"GATE_ROW_OUTSIDE_REQUEST_WINDOW:{opened_sec}")
                    continue

                # Documented order: t, quote volume, close, high, low, open,
                # optional base volume, optional closed flag.
                closed_flag = None
                volume_value = row[1]
                volume_unit = "quote"
                if len(row) >= 8 and _is_bool_field(row[7]):
                    closed_flag = _bool_value(row[7])
                    volume_value = row[6]
                    volume_unit = "base"
                elif len(row) >= 7 and _is_bool_field(row[6]):
                    closed_flag = _bool_value(row[6])
                elif len(row) >= 7:
                    volume_value = row[6]
                    volume_unit = "base"

                if closed_flag is False:
                    warnings.append(f"GATE_OPEN_CANDLE_EXCLUDED:{opened_sec}")
                    continue
                units.add(volume_unit)
                raw.append({
                    "open_time": opened_ms,
                    "close_time": opened_ms + duration - 1,
                    "open": row[5],
                    "high": row[3],
                    "low": row[4],
                    "close": row[2],
                    "volume": volume_value,
                })
            except (TypeError, ValueError, OverflowError, IndexError):
                warnings.append(f"GATE_ROW_MALFORMED:PAGE_{pages}_ROW_{index}")

        if not page_times:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "GATE_PAGE_HAS_NO_VALID_TIMESTAMPS",
                received_rows=received, pages=pages, warnings=warnings,
            )
        if len(units) > 1:
            return _failure(
                sym, timeframe, start_time_ms, effective_end,
                "GATE_VOLUME_UNIT_MIXED_WITHIN_RESPONSE",
                received_rows=received, pages=pages, warnings=warnings,
            )
        if page_end_sec >= final_sec:
            break
        cursor_sec = page_end_sec + 1

    adapted = adapt_standard_rows(
        symbol=sym, timeframe=timeframe, as_of=as_of_ms,
        rows=raw, timestamp_unit="ms",
    )
    warnings.extend(adapted.warnings)
    volume_unit = next(iter(units), None)
    if adapted.request is None:
        return GateFetchResult(
            None, "gate", "spot", sym, timeframe, start_time_ms,
            effective_end, received, 0, pages, volume_unit,
            errors=adapted.errors, warnings=tuple(dict.fromkeys(warnings)),
        )
    return GateFetchResult(
        adapted.request, "gate", "spot", sym, timeframe,
        start_time_ms, effective_end, received, adapted.accepted_rows,
        pages, volume_unit, warnings=tuple(dict.fromkeys(warnings)),
    )


def _failure(symbol, timeframe, start, end, error, *,
             received_rows=0, pages=0, warnings=()):
    return GateFetchResult(
        None, "gate", "spot", symbol, timeframe, start, end,
        received_rows, 0, pages, errors=(error,),
        warnings=tuple(warnings),
    )
