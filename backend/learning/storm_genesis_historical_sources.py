"""Bounded, historical-only data acquisition helpers for Storm Genesis.

This module does not calculate lesson scores, infer missing evidence, connect to
live market streams, or place orders. Every network request requires an explicit
closed time window bounded by an as-of timestamp. Provider payloads remain
separated by venue and native unit until a lesson-specific adapter validates them.

Only Python's standard library is required. Parquet decoding is deliberately
left to the caller (pyarrow + zstandard); downloaded bytes are returned intact.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable


Transport = Callable[[str, dict[str, str], int], bytes]

# Both are documented Bybit mainnet API hosts. Some regions/IP ranges are
# denied by api.bybit.com; the official api.bytick.com host is the fallback.
BYBIT_MAINNET_BASE_URLS = ("https://api.bybit.com", "https://api.bytick.com")


class HistoricalSourceError(RuntimeError):
    """A historical provider response could not be safely accepted."""


@dataclass(frozen=True)
class HistoricalWindow:
    """An explicit, point-in-time bounded UTC millisecond interval."""

    start_ms: int
    end_ms: int
    observed_at_ms: int

    def __post_init__(self) -> None:
        values = (self.start_ms, self.end_ms, self.observed_at_ms)
        if any(not isinstance(v, int) or isinstance(v, bool) or v <= 0 for v in values):
            raise ValueError("historical window timestamps must be positive integer milliseconds")
        if self.start_ms >= self.end_ms:
            raise ValueError("historical window start_ms must be earlier than end_ms")
        if self.end_ms > self.observed_at_ms:
            raise ValueError("historical window cannot extend beyond observed_at_ms")

    def contains(self, timestamp_ms: int) -> bool:
        return self.start_ms <= timestamp_ms < self.end_ms and timestamp_ms <= self.observed_at_ms


# A data-source registry is descriptive: a provider is not considered complete
# or authoritative for a lesson merely because the provider exposes a dataset.
HISTORICAL_SOURCE_CATALOG: dict[str, dict[str, Any]] = {
    "coinmetrics_community": {
        "datasets": ("daily_asset_metrics",),
        "history": "bounded daily asset-metric time series; asset/metric coverage varies",
        "integrity": "asset ID, metric ID, UTC daily timestamp, bounded pagination, point-in-time publication lag",
        "limits": ("community data is free for community/non-commercial use under its license",
                   "10 requests per 6 seconds per IP; some metrics/assets require Pro access",
                   "publication lag is a conservative proxy, not a provider-certified first-seen timestamp"),
    },
    "blockchain_com_charts": {
        "datasets": ("btc_unique_addresses_used", "btc_confirmed_transactions_per_day"),
        "history": "daily Bitcoin chart history; BTC only",
        "integrity": "chart metric allowlist, Unix-second timestamps, daily UTC period, point-in-time publication lag",
        "limits": ("not a multi-chain source",
                   "chart API start/end parameter behavior must be confirmed by live CI before relying on strict bounded retrieval",
                   "unique addresses used is not semantically interchangeable with Coin Metrics active addresses"),
    },
    "binance_vision": {
        "datasets": ("klines", "aggTrades", "bookDepth", "fundingRate", "metrics", "liquidationSnapshot"),
        "history": "daily/monthly archives; availability depends on market/dataset",
        "integrity": "official .CHECKSUM sidecar; SHA-256",
        "limits": ("bookDepth is aggregated depth, not full raw L2", "liquidationSnapshot must not be assumed continuous or complete", "Spot timestamps from 2025-01-01 may be microseconds"),
    },
    "bybit_v5_historical": {
        "datasets": ("kline", "funding_history", "open_interest_history"),
        "history": "bounded historical endpoints; explicit start/end required by this adapter",
        "integrity": "response schema, symbol, category, timestamp and as-of validation",
        "limits": ("volume units depend on category", "OI unit is contract-specific", "funding endpoint errors if only startTime is sent"),
    },
    "okx_v5_historical": {
        "datasets": ("history_candles",),
        "history": "historical candle adapter implemented; public funding-history endpoint is documented but not wired into this adapter yet",
        "integrity": "instrument ID, UTC timestamps, confirm flag, response status",
        "limits": ("bar volume fields have distinct units", "current open-interest endpoint is a snapshot, not historical evidence"),
    },
    "cryptohftdata_hourly": {
        "datasets": ("orderbook", "trades", "mark_price", "open_interest", "liquidations"),
        "history": "hourly UTC Parquet files; documented coverage begins 2025-06-28 for initial venues",
        "integrity": "fixed hour/path, non-empty file, SHA-256 recorded on download",
        "limits": ("anonymous API rate limit 60 requests/minute", "known gaps and per-venue unit/semantics must be checked", "liquidations are sampled for some venues, not a full market census"),
    },
    "gdelt_historical": {
        "datasets": ("events", "gkg", "daily_archives"),
        "history": "bulk historical archives; coverage and schema differ by GDELT generation",
        "integrity": "archive filename/date, source publication time, ingest availability time",
        "limits": ("CAMEO/GKG data is not a direct crypto trade signal", "event severity and asset impact need verified structured classification"),
    },
    "fred_alfred": {
        "datasets": ("macro_series_observations", "vintage_dates", "initial_release"),
        "history": "historical observations with explicit vintage/as-of dates",
        "integrity": "series ID, observation date, real-time/vintage date, API response metadata",
        "limits": ("requires user-supplied free FRED API key", "revised values must not replace the value known at the historical decision time"),
    },
    "social_sentiment": {
        "datasets": (),
        "history": "not enabled by this adapter",
        "integrity": "requires independent source groups, author/bot metadata and point-in-time capture",
        "limits": ("no source is auto-selected or assumed complete; lesson must abstain without auditable data"),
    },
    "token_supply_unlocks": {
        "datasets": (),
        "history": "not enabled by this adapter",
        "integrity": "requires dated unlock events, circulating supply, source timestamps and reconciliation",
        "limits": ("no schedule is guessed from a headline; lesson must abstain without auditable data"),
    },
}


def _default_transport(url: str, headers: dict[str, str], timeout: int) -> bytes:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except Exception as exc:  # pragma: no cover - exact network failures vary
        raise HistoricalSourceError(f"historical request failed: {type(exc).__name__}: {exc}") from exc


def _get_json(url: str, transport: Transport, timeout: int = 20) -> dict[str, Any]:
    raw = transport(url, {"User-Agent": "StormGenesis-Historical-Audit/1.0"}, timeout)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HistoricalSourceError("provider returned non-JSON or invalid UTF-8") from exc
    if not isinstance(data, dict):
        raise HistoricalSourceError("provider JSON root must be an object")
    return data

def _bybit_get_json(
    path: str,
    params: dict[str, Any],
    transport: Transport,
    timeout: int = 20,
) -> dict[str, Any]:
    """Call only official Bybit mainnet hosts, retrying a blocked primary host.

    This remains a caller-bounded historical request: callers must supply the
    explicit start/end/as-of fields in params. API-level retCode failures are
    returned to the caller and are not hidden by host fallback.
    """
    query = urllib.parse.urlencode(params)
    last_error: HistoricalSourceError | None = None
    for base_url in BYBIT_MAINNET_BASE_URLS:
        try:
            return _get_json(f"{base_url}{path}?{query}", transport, timeout)
        except HistoricalSourceError as exc:
            last_error = exc
    raise last_error or HistoricalSourceError("no Bybit historical API host is configured")


def _number(value: Any, name: str, *, allow_zero: bool = True) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise HistoricalSourceError(f"invalid numeric field: {name}") from exc
    if number != number or number in (float("inf"), float("-inf")):
        raise HistoricalSourceError(f"non-finite numeric field: {name}")
    if number < 0 or (not allow_zero and number <= 0):
        raise HistoricalSourceError(f"out-of-range numeric field: {name}")
    return number


def _signed_number(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise HistoricalSourceError(f"invalid numeric field: {name}") from exc
    if number != number or number in (float("inf"), float("-inf")):
        raise HistoricalSourceError(f"non-finite numeric field: {name}")
    return number


def _interval_ms(interval: str) -> int:
    mapping = {
        "1": 60_000, "1m": 60_000, "3": 180_000, "3m": 180_000,
        "5": 300_000, "5m": 300_000, "15": 900_000, "15m": 900_000,
        "30": 1_800_000, "30m": 1_800_000, "60": 3_600_000, "1H": 3_600_000,
        "120": 7_200_000, "2H": 7_200_000, "240": 14_400_000, "4H": 14_400_000,
        "360": 21_600_000, "6H": 21_600_000, "720": 43_200_000, "12H": 43_200_000,
        "D": 86_400_000, "1D": 86_400_000, "1Dutc": 86_400_000,
        "W": 604_800_000, "1W": 604_800_000,
    }
    if interval not in mapping:
        raise ValueError(f"unsupported interval for bounded parser: {interval}")
    return mapping[interval]


def _to_ms(timestamp: int | str) -> int:
    value = int(timestamp)
    # Binance Spot archives changed to microseconds from 2025-01-01.
    return value // 1000 if value >= 100_000_000_000_000 else value


def _month_ok(value: str) -> bool:
    return bool(re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", value))


def _parse_checksum(payload: bytes) -> str:
    text = payload.decode("ascii", errors="strict").strip()
    match = re.search(r"\b([0-9a-fA-F]{64})\b", text)
    if not match:
        raise HistoricalSourceError("Binance checksum sidecar has no SHA-256 digest")
    return match.group(1).lower()


def download_binance_vision_monthly_klines(
    symbol: str,
    interval: str,
    month: str,
    *,
    market: str = "spot",
    transport: Transport = _default_transport,
    timeout: int = 60,
) -> dict[str, Any]:
    """Download and verify one official Binance Vision monthly kline archive."""
    symbol = symbol.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{2,30}", symbol):
        raise ValueError("invalid symbol")
    if not _month_ok(month):
        raise ValueError("month must be YYYY-MM")
    if market not in {"spot", "um", "cm"}:
        raise ValueError("market must be spot, um, or cm")
    if not re.fullmatch(r"[0-9]+[mhdwM]", interval):
        raise ValueError("invalid Binance kline interval")
    if market == "spot":
        prefix = "spot"
    elif market == "um":
        prefix = "futures/um"
    else:
        prefix = "futures/cm"
    filename = f"{symbol}-{interval}-{month}.zip"
    base = f"https://data.binance.vision/data/{prefix}/monthly/klines/{symbol}/{interval}/{filename}"
    archive_bytes = transport(base, {"User-Agent": "StormGenesis-Historical-Audit/1.0"}, timeout)
    checksum_bytes = transport(base + ".CHECKSUM", {"User-Agent": "StormGenesis-Historical-Audit/1.0"}, timeout)
    expected = _parse_checksum(checksum_bytes)
    actual = hashlib.sha256(archive_bytes).hexdigest()
    if actual != expected:
        raise HistoricalSourceError("Binance Vision archive SHA-256 mismatch")

    rows: list[dict[str, Any]] = []
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
            if len(csv_names) != 1:
                raise HistoricalSourceError("expected exactly one CSV in Binance archive")
            with archive.open(csv_names[0]) as stream:
                reader = csv.reader(io.TextIOWrapper(stream, encoding="utf-8", newline=""))
                for raw in reader:
                    if len(raw) < 11:
                        continue
                    try:
                        open_ms = _to_ms(raw[0])
                        close_ms = _to_ms(raw[6])
                    except (ValueError, TypeError):
                        # Some archive types have a header row.
                        continue
                    row = {
                        "open_time_ms": open_ms,
                        "close_time_ms": close_ms,
                        "open": _number(raw[1], "open", allow_zero=False),
                        "high": _number(raw[2], "high", allow_zero=False),
                        "low": _number(raw[3], "low", allow_zero=False),
                        "close": _number(raw[4], "close", allow_zero=False),
                        "volume": _number(raw[5], "volume"),
                        "quote_volume": _number(raw[7], "quote_volume"),
                        "trade_count": int(raw[8]),
                        "taker_buy_base_volume": _number(raw[9], "taker_buy_base_volume"),
                        "taker_buy_quote_volume": _number(raw[10], "taker_buy_quote_volume"),
                    }
                    if row["trade_count"] < 0:
                        raise HistoricalSourceError("negative trade_count in Binance archive")
                    rows.append(row)
    except zipfile.BadZipFile as exc:
        raise HistoricalSourceError("Binance Vision returned an invalid ZIP archive") from exc

    if not rows:
        raise HistoricalSourceError("Binance archive contained no readable kline rows")
    if any(rows[i]["open_time_ms"] >= rows[i + 1]["open_time_ms"] for i in range(len(rows) - 1)):
        raise HistoricalSourceError("Binance archive rows are duplicated or out of order")
    return {
        "provider": "binance_vision", "market": market, "symbol": symbol,
        "interval": interval, "month": month, "source_id": f"binance_vision:{market}:{symbol}:{interval}",
        "archive_sha256": actual, "archive_url": base, "rows": rows,
        "completeness": "not_asserted_by_archive_parser",
    }


def fetch_bybit_historical_klines(
    symbol: str,
    interval: str,
    window: HistoricalWindow,
    *,
    category: str = "linear",
    transport: Transport = _default_transport,
    timeout: int = 20,
    max_pages: int = 100,
) -> dict[str, Any]:
    """Fetch Bybit historical klines using only the caller's explicit window."""
    symbol = symbol.strip().upper()
    if category not in {"spot", "linear", "inverse"}:
        raise ValueError("unsupported Bybit category")
    bar_ms = _interval_ms(interval)
    cursor_end = window.end_ms
    found: dict[int, dict[str, Any]] = {}
    pages = 0
    for _ in range(max_pages):
        pages += 1
        payload = _bybit_get_json("/v5/market/kline", {
            "category": category, "symbol": symbol, "interval": interval,
            "start": window.start_ms, "end": cursor_end, "limit": 1000,
        }, transport, timeout)
        if payload.get("retCode") != 0:
            raise HistoricalSourceError(f"Bybit kline error: {payload.get('retCode')} {payload.get('retMsg')}")
        result = payload.get("result") or {}
        if result.get("symbol", symbol) != symbol or result.get("category", category) != category:
            raise HistoricalSourceError("Bybit response instrument metadata mismatch")
        page_rows = result.get("list") or []
        if not page_rows:
            break
        oldest: int | None = None
        for item in page_rows:
            if not isinstance(item, list) or len(item) < 7:
                raise HistoricalSourceError("malformed Bybit kline row")
            stamp = int(item[0])
            oldest = stamp if oldest is None else min(oldest, stamp)
            close_ms = stamp + bar_ms
            if stamp < window.start_ms or stamp >= window.end_ms or close_ms > window.observed_at_ms:
                continue
            found[stamp] = {
                "open_time_ms": stamp, "close_time_ms": close_ms,
                "open": _number(item[1], "open", allow_zero=False),
                "high": _number(item[2], "high", allow_zero=False),
                "low": _number(item[3], "low", allow_zero=False),
                "close": _number(item[4], "close", allow_zero=False),
                "volume": _number(item[5], "volume"),
                "turnover": _number(item[6], "turnover"),
                "volume_unit": "quote_coin" if category == "inverse" else "base_coin",
                "turnover_unit": "base_coin" if category == "inverse" else "quote_coin",
            }
        if len(page_rows) < 1000 or oldest is None or oldest <= window.start_ms:
            break
        next_end = oldest - 1
        if next_end >= cursor_end:
            raise HistoricalSourceError("Bybit kline pagination did not move backwards")
        cursor_end = next_end
    else:
        raise HistoricalSourceError("Bybit kline exceeded max_pages; narrow the historical window")

    bars = [found[key] for key in sorted(found)]
    if any(bars[i]["open_time_ms"] >= bars[i + 1]["open_time_ms"] for i in range(len(bars) - 1)):
        raise HistoricalSourceError("Bybit kline contains duplicate timestamps")
    return {
        "provider": "bybit_v5_historical", "category": category, "symbol": symbol,
        "interval": interval, "window": window.__dict__,
        "source_id": f"bybit:{category}:{symbol}:{interval}", "pages": pages,
        "rows": bars, "completeness": "not_asserted_by_provider_response",
    }


def fetch_bybit_funding_history(
    symbol: str,
    window: HistoricalWindow,
    *,
    category: str = "linear",
    transport: Transport = _default_transport,
    timeout: int = 20,
    max_pages: int = 100,
) -> dict[str, Any]:
    """Fetch funding history; both startTime and endTime are always supplied."""
    symbol = symbol.strip().upper()
    if category not in {"linear", "inverse"}:
        raise ValueError("Bybit funding history supports linear or inverse")
    cursor_end = window.end_ms
    found: dict[int, dict[str, Any]] = {}
    pages = 0
    for _ in range(max_pages):
        pages += 1
        payload = _bybit_get_json("/v5/market/funding/history", {
            "category": category, "symbol": symbol,
            "startTime": window.start_ms, "endTime": cursor_end, "limit": 200,
        }, transport, timeout)
        if payload.get("retCode") != 0:
            raise HistoricalSourceError(f"Bybit funding error: {payload.get('retCode')} {payload.get('retMsg')}")
        rows = (payload.get("result") or {}).get("list") or []
        if not rows:
            break
        oldest: int | None = None
        for row in rows:
            stamp = int(row["fundingRateTimestamp"])
            oldest = stamp if oldest is None else min(oldest, stamp)
            if window.contains(stamp):
                found[stamp] = {
                    "timestamp_ms": stamp,
                    "rate": _signed_number(row.get("fundingRate"), "fundingRate"),
                    "unit": "fraction_per_provider_funding_interval",
                    "symbol": symbol, "category": category,
                }
        if len(rows) < 200 or oldest is None or oldest <= window.start_ms:
            break
        cursor_end = oldest - 1
    else:
        raise HistoricalSourceError("Bybit funding history exceeded max_pages")
    return {
        "provider": "bybit_v5_historical", "dataset": "funding_history",
        "symbol": symbol, "category": category, "window": window.__dict__,
        "source_id": f"bybit:{category}:{symbol}:funding", "pages": pages,
        "rows": [found[key] for key in sorted(found)],
        "completeness": "not_asserted_by_provider_response",
    }


def fetch_bybit_open_interest_history(
    symbol: str,
    window: HistoricalWindow,
    *,
    interval_time: str = "1d",
    category: str = "linear",
    transport: Transport = _default_transport,
    timeout: int = 20,
    max_pages: int = 100,
) -> dict[str, Any]:
    """Fetch Bybit historical OI via cursor pagination, never ticker snapshots."""
    symbol = symbol.strip().upper()
    if category not in {"linear", "inverse"}:
        raise ValueError("Bybit OI history supports linear or inverse")
    cursor: str | None = None
    found: dict[int, dict[str, Any]] = {}
    pages = 0
    for _ in range(max_pages):
        pages += 1
        query = {
            "category": category, "symbol": symbol, "intervalTime": interval_time,
            "startTime": window.start_ms, "endTime": window.end_ms, "limit": 200,
        }
        if cursor:
            query["cursor"] = cursor
        payload = _bybit_get_json("/v5/market/open-interest", query, transport, timeout)
        if payload.get("retCode") != 0:
            raise HistoricalSourceError(f"Bybit open-interest error: {payload.get('retCode')} {payload.get('retMsg')}")
        result = payload.get("result") or {}
        if result.get("symbol", symbol) != symbol:
            raise HistoricalSourceError("Bybit OI response symbol mismatch")
        for row in result.get("list") or []:
            stamp = int(row["timestamp"])
            if window.contains(stamp):
                found[stamp] = {
                    "timestamp_ms": stamp,
                    "value": _number(row.get("openInterest"), "openInterest", allow_zero=False),
                    "unit": "quote_coin" if category == "inverse" else "base_coin",
                    "unit_basis": "inverse_quote_coin" if category == "inverse" else "linear_base_coin",
                    "symbol": symbol, "category": category,
                    "interval_time": interval_time,
                }
        next_cursor = result.get("nextPageCursor") or None
        if not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
    else:
        raise HistoricalSourceError("Bybit OI history exceeded max_pages")
    return {
        "provider": "bybit_v5_historical", "dataset": "open_interest_history",
        "symbol": symbol, "category": category, "window": window.__dict__,
        "source_id": f"bybit:{category}:{symbol}:open_interest:{interval_time}",
        "pages": pages, "rows": [found[key] for key in sorted(found)],
        "completeness": "not_asserted_by_provider_response",
    }


def fetch_okx_historical_candles(
    instrument_id: str,
    bar: str,
    window: HistoricalWindow,
    *,
    transport: Transport = _default_transport,
    timeout: int = 20,
    max_pages: int = 100,
) -> dict[str, Any]:
    """Fetch OKX history-candles with explicit historical cursor and closed bars."""
    bar_ms = _interval_ms(bar)
    cursor = window.end_ms
    found: dict[int, dict[str, Any]] = {}
    pages = 0
    for _ in range(max_pages):
        pages += 1
        params = urllib.parse.urlencode({"instId": instrument_id, "bar": bar, "after": cursor, "limit": 300})
        payload = _get_json(f"https://www.okx.com/api/v5/market/history-candles?{params}", transport, timeout)
        if payload.get("code") != "0":
            raise HistoricalSourceError(f"OKX candles error: {payload.get('code')} {payload.get('msg')}")
        rows = payload.get("data") or []
        if not rows:
            break
        oldest: int | None = None
        for row in rows:
            if not isinstance(row, list) or len(row) < 9:
                raise HistoricalSourceError("malformed OKX history candle")
            stamp = int(row[0])
            oldest = stamp if oldest is None else min(oldest, stamp)
            close_ms = stamp + bar_ms
            # OKX confirmation flag: 1 means the candle is complete.
            if not window.contains(stamp) or close_ms > window.observed_at_ms or str(row[8]) != "1":
                continue
            found[stamp] = {
                "open_time_ms": stamp, "close_time_ms": close_ms,
                "open": _number(row[1], "open", allow_zero=False),
                "high": _number(row[2], "high", allow_zero=False),
                "low": _number(row[3], "low", allow_zero=False),
                "close": _number(row[4], "close", allow_zero=False),
                "volume_contracts_or_base": _number(row[5], "vol"),
                "volume_currency": _number(row[6], "volCcy"),
                "volume_quote": _number(row[7], "volCcyQuote"),
                "confirm": "1", "volume_unit": "field_specific_do_not_merge",
            }
        if len(rows) < 300 or oldest is None or oldest <= window.start_ms:
            break
        next_cursor = oldest - 1
        if next_cursor >= cursor:
            raise HistoricalSourceError("OKX history pagination did not move backwards")
        cursor = next_cursor
    else:
        raise HistoricalSourceError("OKX history candles exceeded max_pages")
    return {
        "provider": "okx_v5_historical", "instrument_id": instrument_id,
        "bar": bar, "window": window.__dict__,
        "source_id": f"okx:{instrument_id}:{bar}", "pages": pages,
        "rows": [found[key] for key in sorted(found)],
        "completeness": "not_asserted_by_provider_response",
    }


def download_cryptohftdata_hour(
    exchange: str,
    symbol: str,
    dataset: str,
    utc_date: str,
    utc_hour: int,
    *,
    jwt_token: str | None = None,
    transport: Transport = _default_transport,
    timeout: int = 60,
) -> dict[str, Any]:
    """Download one explicitly named historical hourly Parquet file.

    No date/hour inference is performed. This function returns the opaque bytes;
    the caller must decode Parquet and validate provider timestamp/sequence fields.
    """
    try:
        date.fromisoformat(utc_date)
    except ValueError as exc:
        raise ValueError("utc_date must be YYYY-MM-DD") from exc
    if not 0 <= utc_hour <= 23:
        raise ValueError("utc_hour must be in 0..23")
    if not re.fullmatch(r"[a-z0-9_]+", exchange):
        raise ValueError("invalid exchange code")
    if not re.fullmatch(r"[A-Z0-9_-]{2,30}", symbol.upper()):
        raise ValueError("invalid symbol")
    allowed = {"orderbook", "trades", "ticker", "mark_price", "open_interest", "liquidations"}
    if dataset not in allowed:
        raise ValueError("unsupported CryptoHFTData dataset")
    file_path = f"{exchange}/{utc_date}/{utc_hour:02d}/{symbol.upper()}_{dataset}.parquet"
    query: dict[str, str] = {"file": file_path}
    url = "https://api.cryptohftdata.com/v1/download?" + urllib.parse.urlencode(query)
    headers = {"User-Agent": "StormGenesis-Historical-Audit/1.0"}
    if jwt_token:
        # Use the provider's recommended bearer JWT flow; never place raw API keys in URLs.
        headers["Authorization"] = f"Bearer {jwt_token}"
    content = transport(url, headers, timeout)
    if not content or content.lstrip().startswith(b"{"):
        raise HistoricalSourceError("CryptoHFTData returned empty content or a JSON error instead of Parquet")
    return {
        "provider": "cryptohftdata_hourly", "exchange": exchange,
        "symbol": symbol.upper(), "dataset": dataset, "utc_date": utc_date,
        "utc_hour": utc_hour, "file_path": file_path,
        "sha256": hashlib.sha256(content).hexdigest(), "byte_length": len(content),
        "content": content, "timestamps_validated": False,
        "completeness": "not_asserted_by_download; inspect known gaps and stream sequences",
    }


_CROSS_VENUE_ORDERBOOK_EXCHANGE_IDS: dict[str, dict[str, str]] = {
    "spot": {
        "binance": "binance_spot",
        "bybit": "bybit_spot",
        "okx": "okx_spot",
        "bitget": "bitget_spot",
    },
    "linear_perpetual": {
        "binance": "binance_futures",
        "bybit": "bybit",
        "okx": "okx_futures",
        "bitget": "bitget_futures",
        "kraken": "kraken_derivatives",
        "hyperliquid": "hyperliquid_futures",
        "aster": "aster_futures",
    },
}


def fetch_historical_cross_venue_orderbooks(
    symbol: str,
    instrument_type: str,
    utc_date: str,
    utc_hour: int,
    *,
    venue_order: tuple[str, ...] = ("binance", "bybit", "okx", "bitget"),
    venue_symbol_map: dict[str, str] | None = None,
    min_venues: int = 2,
    jwt_token: str | None = None,
    transport: Transport = _default_transport,
    timeout: int = 90,
) -> dict[str, Any]:
    """Download same-hour L2 archives from independent venues for Lesson 22.

    This acquisition layer returns raw Parquet bytes plus per-file SHA-256.
    A separate replay/decoder must validate timestamp units, snapshot bootstrap,
    venue-specific update-ID continuity and top-of-book integrity before the
    data is turned into Lesson 22 quote snapshots.
    """
    if not isinstance(symbol, str) or not re.fullmatch(r"[A-Z0-9_-]{2,30}", symbol.strip().upper()):
        raise ValueError("symbol must be a valid exchange symbol")
    if instrument_type not in _CROSS_VENUE_ORDERBOOK_EXCHANGE_IDS:
        raise ValueError("instrument_type must be spot or linear_perpetual")
    if not isinstance(venue_order, tuple) or not venue_order or len(set(venue_order)) != len(venue_order):
        raise ValueError("venue_order must be a non-empty tuple of unique venue names")
    supported = _CROSS_VENUE_ORDERBOOK_EXCHANGE_IDS[instrument_type]
    if any(not isinstance(venue, str) or venue not in supported for venue in venue_order):
        raise ValueError("venue_order contains an unsupported venue for this instrument type")
    if (isinstance(min_venues, bool) or not isinstance(min_venues, int)
            or min_venues < 2 or min_venues > len(venue_order)):
        raise ValueError("min_venues must be between two and venue_order length")
    try:
        date.fromisoformat(utc_date)
    except (TypeError, ValueError) as exc:
        raise ValueError("utc_date must be YYYY-MM-DD") from exc
    if isinstance(utc_hour, bool) or not isinstance(utc_hour, int) or not 0 <= utc_hour <= 23:
        raise ValueError("utc_hour must be an integer in 0..23")

    venue_symbols = dict(venue_symbol_map or {})
    if any(not isinstance(key, str) or key not in supported
           or not isinstance(value, str) or not value.strip()
           for key, value in venue_symbols.items()):
        raise ValueError("venue_symbol_map must contain supported venue-to-symbol strings")
    files: list[dict[str, Any]] = []
    attempts: list[dict[str, str]] = []
    for venue in venue_order:
        exchange_id = supported[venue]
        file_symbol = venue_symbols.get(venue, symbol.strip().upper())
        try:
            item = download_cryptohftdata_hour(
                exchange_id, file_symbol, "orderbook", utc_date, utc_hour,
                jwt_token=jwt_token, transport=transport, timeout=timeout,
            )
            files.append({
                "venue_id": venue,
                "exchange_id": exchange_id,
                "instrument_type": instrument_type,
                "symbol": symbol.strip().upper(),
                "file_symbol": file_symbol,
                "dataset": "orderbook",
                "source_id": f"cryptohftdata:{exchange_id}:orderbook",
                "utc_date": utc_date,
                "utc_hour": utc_hour,
                "sha256": item["sha256"],
                "byte_length": item["byte_length"],
                "content": item["content"],
                "timestamps_validated": False,
                "sequence_validated": False,
            })
            attempts.append({"venue_id": venue, "exchange_id": exchange_id, "status": "downloaded"})
        except Exception as exc:
            attempts.append({
                "venue_id": venue, "exchange_id": exchange_id,
                "status": "unavailable",
                "reason": f"{type(exc).__name__}: {str(exc)[:180]}",
            })
    status = "available" if len(files) >= min_venues else "partial"
    return {
        "status": status,
        "provider": "cryptohftdata_hourly",
        "symbol": symbol.strip().upper(),
        "instrument_type": instrument_type,
        "utc_date": utc_date,
        "utc_hour": utc_hour,
        "required_venue_count": min_venues,
        "downloaded_venue_count": len(files),
        "venue_ids": [item["venue_id"] for item in files],
        "files": files,
        "provider_attempts": attempts,
        "integrity_contract": {
            "sha256_recorded": True,
            "timestamp_unit_is_venue_specific": True,
            "received_time_is_nanoseconds": True,
            "exchange_event_time_must_be_normalized_by_explicit_venue_rule": True,
            "l2_requires_snapshot_and_contiguous_native_sequence": True,
            "unverified_files_must_not_enter_lesson22": True,
        },
        "history_limitations": [
            "CryptoHFTData hourly coverage begins 2025-06-28 for the initial venues",
            "some venues have later start dates or known missing hours",
            "a downloaded Parquet file is not proof of a complete or current order book",
        ],
    }


def fetch_fred_alfred_vintage(
    series_id: str,
    start_date: str,
    end_date: str,
    vintage_date: str,
    *,
    api_key: str,
    transport: Transport = _default_transport,
    timeout: int = 20,
) -> dict[str, Any]:
    """Fetch FRED observations as known on a fixed historical ALFRED vintage."""
    if not api_key or not re.fullmatch(r"[A-Za-z0-9]{32}", api_key):
        raise ValueError("a user-supplied 32-character FRED API key is required")
    for label, value in (("start_date", start_date), ("end_date", end_date), ("vintage_date", vintage_date)):
        date.fromisoformat(value)
    if start_date > end_date:
        raise ValueError("observation_start must not be after observation_end")
    params = urllib.parse.urlencode({
        "series_id": series_id, "api_key": api_key, "file_type": "json",
        "observation_start": start_date, "observation_end": end_date,
        "vintage_dates": vintage_date, "output_type": 2,
    })
    payload = _get_json(f"https://api.stlouisfed.org/fred/series/observations?{params}", transport, timeout)
    observations = payload.get("observations")
    if not isinstance(observations, list):
        raise HistoricalSourceError("FRED returned no observations list")
    normalized = []
    for row in observations:
        if row.get("date", "") > vintage_date:
            raise HistoricalSourceError("FRED observation is after requested ALFRED vintage")
        value = row.get("value")
        if value not in (None, "."):
            normalized.append({"date": row["date"], "value": value, "realtime_start": row.get("realtime_start"), "realtime_end": row.get("realtime_end")})
    return {
        "provider": "fred_alfred", "series_id": series_id,
        "observation_start": start_date, "observation_end": end_date,
        "vintage_date": vintage_date, "source_id": f"fred_alfred:{series_id}",
        "rows": normalized, "revision_safe": True,
    }



_MULTI_TIMEFRAME_PROVIDER_MAP: dict[str, tuple[int, str, str, str]] = {
    # timeframe_id: (interval_ms, Binance interval, Bybit interval, OKX bar)
    "1m":  (60_000, "1m", "1", "1m"),
    "3m":  (180_000, "3m", "3", "3m"),
    "5m":  (300_000, "5m", "5", "5m"),
    "15m": (900_000, "15m", "15", "15m"),
    "30m": (1_800_000, "30m", "30", "30m"),
    "1h":  (3_600_000, "1h", "60", "1H"),
    "2h":  (7_200_000, "2h", "120", "2H"),
    "4h":  (14_400_000, "4h", "240", "4H"),
    "6h":  (21_600_000, "6h", "360", "6H"),
    "12h": (43_200_000, "12h", "720", "12H"),
    "1d":  (86_400_000, "1d", "D", "1Dutc"),
    "1w":  (604_800_000, "1w", "W", "1W"),
}


def fetch_historical_multi_timeframe_structure(
    symbol: str,
    instrument_id: str,
    quote_currency: str,
    timeframe_ids: list[str] | tuple[str, ...],
    window: HistoricalWindow,
    *,
    market: str = "spot",
    source_order: tuple[str, ...] = (
        "binance_vision", "bybit_v5_historical", "okx_v5_historical",
    ),
    okx_instrument_id: str | None = None,
    transport: Transport = _default_transport,
    timeout: int = 60,
    min_bars_per_timeframe: int = 9,
) -> dict[str, Any]:
    """Fetch one coherent venue package for Lesson 21, falling back by venue.

    Every requested timeframe is fetched from the same provider/market. This
    avoids combining Binance 15m with Bybit 1h or mixing Spot and Perpetual.
    Binance archive close timestamps are normalized from inclusive to
    exclusive. Archive bars use an explicit bar-close availability proxy;
    this is not proof of the provider's original first-publication time.
    """
    if not isinstance(symbol, str) or not re.fullmatch(r"[A-Z0-9_-]{2,30}", symbol.strip().upper()):
        raise ValueError("symbol must be a valid exchange symbol")
    if not isinstance(instrument_id, str) or not instrument_id.strip():
        raise ValueError("instrument_id is required")
    if not isinstance(quote_currency, str) or not quote_currency.strip():
        raise ValueError("quote_currency is required")
    if not isinstance(window, HistoricalWindow):
        raise TypeError("window must be a HistoricalWindow")
    if market not in {"spot", "um"}:
        raise ValueError("market must be spot or um")
    if (isinstance(min_bars_per_timeframe, bool)
            or not isinstance(min_bars_per_timeframe, int)
            or min_bars_per_timeframe < 9):
        raise ValueError("min_bars_per_timeframe must be an integer >= 9")
    if not isinstance(timeframe_ids, (list, tuple)) or not timeframe_ids or len(timeframe_ids) > 8:
        raise ValueError("one to eight timeframe ids are required")

    canonical_ids = []
    aliases = {"60m": "1h", "120m": "2h", "240m": "4h",
               "360m": "6h", "720m": "12h", "1440m": "1d"}
    for raw in timeframe_ids:
        if not isinstance(raw, str):
            raise ValueError("timeframe ids must be strings")
        label = aliases.get(raw.strip().lower(), raw.strip().lower())
        if label not in _MULTI_TIMEFRAME_PROVIDER_MAP:
            raise ValueError(f"unsupported fixed-duration timeframe: {raw}")
        if label in canonical_ids:
            raise ValueError("duplicate timeframe aliases are not independent frames")
        canonical_ids.append(label)

    allowed = {"binance_vision", "bybit_v5_historical", "okx_v5_historical"}
    if (not isinstance(source_order, tuple) or not source_order
            or len(set(source_order)) != len(source_order)
            or any(provider not in allowed for provider in source_order)):
        raise ValueError("source_order must contain unique supported providers")

    instrument_type = "spot" if market == "spot" else "linear_perpetual"
    bybit_category = "spot" if market == "spot" else "linear"
    binance_market = "spot" if market == "spot" else "um"
    # OKX contract ids are venue-specific (for example BTC-USDT-SWAP); never guess from a generic symbol.
    okx_id = okx_instrument_id
    attempts: list[dict[str, Any]] = []
    candidates: list[tuple[int, int, int, int, dict[str, Any]]] = []

    for provider_index, provider in enumerate(source_order):
        frames: list[dict[str, Any]] = []
        missing_frames = 0
        total_gaps = 0
        total_rows = 0
        provider_errors: list[dict[str, str]] = []
        for timeframe_id in canonical_ids:
            interval_ms, binance_interval, bybit_interval, okx_bar = (
                _MULTI_TIMEFRAME_PROVIDER_MAP[timeframe_id]
            )
            try:
                if provider == "okx_v5_historical" and not okx_id:
                    raise ValueError("okx_instrument_id must be explicit for OKX fallback")
                result = fetch_historical_ohlcv_with_fallback(
                    symbol.strip().upper(), interval_ms, window,
                    source_order=(provider,),
                    binance_interval=binance_interval,
                    binance_market=binance_market,
                    bybit_interval=bybit_interval,
                    bybit_category=bybit_category,
                    okx_instrument_id=okx_id,
                    okx_bar=okx_bar,
                    transport=transport,
                    timeout=timeout,
                )
                raw_rows = result.get("rows", [])
                if not isinstance(raw_rows, list) or not raw_rows:
                    raise HistoricalSourceError("provider returned no bars for timeframe")
                close_semantics = result.get("close_time_semantics")
                if close_semantics not in {"inclusive", "exclusive"}:
                    raise HistoricalSourceError("provider close-time semantics are unknown")

                bars = []
                for row in raw_rows:
                    if not isinstance(row, dict):
                        continue
                    open_ms = row.get("open_time_ms")
                    close_ms = row.get("close_time_ms")
                    if (isinstance(open_ms, bool) or not isinstance(open_ms, int)
                            or isinstance(close_ms, bool) or not isinstance(close_ms, int)):
                        continue
                    close_exclusive = close_ms + 1 if close_semantics == "inclusive" else close_ms
                    if (close_exclusive <= open_ms
                            or close_exclusive - open_ms != interval_ms
                            or close_exclusive > window.observed_at_ms):
                        continue
                    bars.append({
                        "open_time_ms": open_ms,
                        "close_time_ms": close_exclusive,
                        "available_at_ms": close_exclusive,
                        "open": row.get("open"), "high": row.get("high"),
                        "low": row.get("low"), "close": row.get("close"),
                        "volume": row.get("volume"),
                    })
                bars.sort(key=lambda item: item["open_time_ms"])
                if len({row["open_time_ms"] for row in bars}) != len(bars):
                    raise HistoricalSourceError("normalized timeframe has duplicate bars")
                gap_count = sum(
                    1 for previous, current in zip(bars, bars[1:])
                    if current["open_time_ms"] - previous["open_time_ms"] != interval_ms
                )
                if len(bars) < min_bars_per_timeframe:
                    missing_frames += 1
                total_gaps += gap_count
                total_rows += len(bars)
                provider_source_id = result.get("source_id")
                if not isinstance(provider_source_id, str) or not provider_source_id.strip():
                    raise HistoricalSourceError("provider source identity missing")
                frames.append({
                    "timeframe_id": timeframe_id,
                    "instrument_id": instrument_id.strip(),
                    "quote_currency": quote_currency.strip().upper(),
                    "venue_id": {
                        "binance_vision": "binance",
                        "bybit_v5_historical": "bybit",
                        "okx_v5_historical": "okx",
                    }[provider],
                    "instrument_type": instrument_type,
                    "availability_semantics": "bar_close_time_proxy",
                    "source_id": provider_source_id,
                    "interval_ms": interval_ms,
                    "observed_at_ms": window.observed_at_ms,
                    "available_at_ms": window.observed_at_ms,
                    "bars": bars,
                    "row_count": len(bars),
                    "interior_gap_count": gap_count,
                    "source_close_time_semantics": close_semantics,
                    "provider_metadata": result.get("provider_metadata", {}),
                })
            except Exception as exc:
                missing_frames += 1
                provider_errors.append({
                    "timeframe_id": timeframe_id,
                    "reason": f"{type(exc).__name__}: {str(exc)[:180]}",
                })
                frames.append({
                    "timeframe_id": timeframe_id,
                    "instrument_id": instrument_id.strip(),
                    "quote_currency": quote_currency.strip().upper(),
                    "venue_id": {
                        "binance_vision": "binance",
                        "bybit_v5_historical": "bybit",
                        "okx_v5_historical": "okx",
                    }[provider],
                    "instrument_type": instrument_type,
                    "availability_semantics": "bar_close_time_proxy",
                    "source_id": f"{provider}:{symbol.strip().upper()}:{timeframe_id}",
                    "interval_ms": interval_ms,
                    "observed_at_ms": window.observed_at_ms,
                    "available_at_ms": window.observed_at_ms,
                    "bars": [],
                    "row_count": 0,
                    "interior_gap_count": None,
                    "provider_error": provider_errors[-1]["reason"],
                })

        complete = (
            missing_frames == 0 and total_gaps == 0
            and len(frames) == len(canonical_ids)
            and all(frame["row_count"] >= min_bars_per_timeframe for frame in frames)
        )
        candidate = {
            "status": "available" if complete else "partial",
            "provider": provider, "symbol": symbol.strip().upper(),
            "instrument_id": instrument_id.strip(),
            "instrument_type": instrument_type,
            "quote_currency": quote_currency.strip().upper(),
            "window": {
                "start_ms": window.start_ms, "end_ms": window.end_ms,
                "observed_at_ms": window.observed_at_ms,
            },
            "timeframes": frames,
            "provider_errors": provider_errors,
            "coverage": {
                "requested_timeframes": len(canonical_ids),
                "usable_timeframes": sum(
                    frame["row_count"] >= min_bars_per_timeframe
                    and frame["interior_gap_count"] == 0
                    for frame in frames
                ),
                "missing_or_short_timeframes": missing_frames,
                "interior_gap_count": total_gaps,
                "bar_count": total_rows,
            },
            "availability_limitations": [
                "bar_close_time_proxy_is_not_provider_first_seen_time",
                "historical_archive_is_not_a_live_or_original_capture",
            ],
        }
        candidates.append((missing_frames, total_gaps, -total_rows, provider_index, candidate))
        if complete:
            candidate["provider_attempts"] = attempts + [{
                "provider": provider, "status": "selected_complete_package",
            }]
            return candidate
        attempts.append({
            "provider": provider, "status": "partial_package",
            "missing_or_short_timeframes": missing_frames,
            "interior_gap_count": total_gaps,
            "bar_count": total_rows,
            "errors": provider_errors,
        })

    if not candidates or all(candidate[4]["coverage"]["bar_count"] == 0 for candidate in candidates):
        return {
            "status": "unavailable", "symbol": symbol.strip().upper(),
            "instrument_id": instrument_id.strip(), "instrument_type": instrument_type,
            "quote_currency": quote_currency.strip().upper(),
            "timeframes": [], "provider_attempts": attempts,
            "reason": "all_historical_providers_unavailable_for_requested_timeframes",
        }
    best = min(candidates, key=lambda item: item[:4])[4]
    best["provider_attempts"] = attempts + [{
        "provider": best["provider"], "status": "selected_best_single_provider_partial",
    }]
    return best



def fetch_coinmetrics_community_onchain_metrics(
    asset: str,
    metrics: tuple[str, ...] | list[str],
    window: HistoricalWindow,
    *,
    chain_id: str,
    metric_units: dict[str, str],
    publication_lag_ms: int = 86_400_000,
    page_size: int = 1000,
    max_pages: int = 20,
    transport: Transport = _default_transport,
) -> dict[str, Any]:
    """Fetch bounded daily on-chain metrics from Coin Metrics Community API.

    Community access is unauthenticated and rate-limited. This adapter requests
    only an explicit historical interval, follows a bounded pagination token,
    and applies a conservative publication lag before making observations
    eligible for point-in-time analysis. It never calls stream/live endpoints.
    """
    clean_text = lambda value: value.strip() if isinstance(value, str) and value.strip() else None
    asset_id = (clean_text(asset) or "").lower()
    chain = clean_text(chain_id) or ""
    requested = tuple(clean_text(item) for item in metrics if clean_text(item))
    if (not re.fullmatch(r"[a-z0-9]{2,20}", asset_id)
            or not chain or not requested or len(set(requested)) != len(requested)
            or not isinstance(metric_units, dict)
            or any(not isinstance(metric_units.get(metric), str) or not metric_units[metric].strip()
                   for metric in requested)
            or not isinstance(publication_lag_ms, int) or isinstance(publication_lag_ms, bool)
            or publication_lag_ms < 0
            or not isinstance(page_size, int) or isinstance(page_size, bool)
            or not 1 <= page_size <= 10000
            or not isinstance(max_pages, int) or isinstance(max_pages, bool)
            or not 1 <= max_pages <= 100):
        raise ValueError("invalid Coin Metrics asset, metrics, units, lag, or pagination policy")

    start = datetime.fromtimestamp(window.start_ms / 1000, tz=timezone.utc).date().isoformat()
    # API end_time is inclusive; use the UTC date containing the last millisecond
    # inside the requested half-open window.
    end = datetime.fromtimestamp((window.end_ms - 1) / 1000, tz=timezone.utc).date().isoformat()
    base = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
    params = {
        "assets": asset_id, "metrics": ",".join(requested), "frequency": "1d",
        "start_time": start, "end_time": end, "page_size": str(page_size),
    }
    rows_by_key: dict[tuple[str, int], dict[str, Any]] = {}
    seen_page_tokens: set[str] = set()
    page_count = 0
    next_token: str | None = None
    while True:
        query = dict(params)
        if next_token:
            query["next_page_token"] = next_token
        url = base + "?" + urllib.parse.urlencode(query)
        payload = _get_json(url, transport)
        page_count += 1
        data = payload.get("data")
        if not isinstance(data, list):
            raise HistoricalSourceError("Coin Metrics response is missing its data array")
        for raw in data:
            if not isinstance(raw, dict) or clean_text(raw.get("asset")) != asset_id:
                raise HistoricalSourceError("Coin Metrics returned malformed or unexpected asset row")
            date_text = clean_text(raw.get("time"))
            try:
                if not date_text:
                    raise ValueError("missing timestamp")
                day = date.fromisoformat(date_text[:10])
                suffix = date_text[10:]
                if suffix and not re.fullmatch(r"T00:00:00(?:\.0+)?Z?", suffix):
                    raise ValueError("daily timestamp is not midnight UTC")
            except ValueError as exc:
                raise HistoricalSourceError("Coin Metrics returned an invalid daily UTC timestamp") from exc
            period_start = int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000)
            period_end = period_start + 86_400_000
            if period_start < window.start_ms or period_end > window.end_ms:
                continue
            for metric in requested:
                raw_value = raw.get(metric)
                if raw_value is None:
                    continue
                value = _number(raw_value, f"{metric}")
                key = (metric, period_start)
                observation = {
                    "observation_id": f"coinmetrics:{asset_id}:{metric}:{period_start}",
                    "metric": metric, "asset_id": asset_id, "chain_id": chain,
                    "source_id": "coinmetrics_community", "unit": metric_units[metric],
                    "period_start_ms": period_start, "period_end_ms": period_end,
                    "available_at_ms": period_end + publication_lag_ms,
                    "value": value,
                }
                if key in rows_by_key and rows_by_key[key] != observation:
                    raise HistoricalSourceError("Coin Metrics returned conflicting duplicate daily observations")
                rows_by_key[key] = observation
        token = payload.get("next_page_token")
        if token in (None, ""):
            break
        if not isinstance(token, str) or token in seen_page_tokens:
            raise HistoricalSourceError("Coin Metrics pagination token is invalid or repeated")
        if page_count >= max_pages:
            raise HistoricalSourceError("Coin Metrics pagination exceeded the configured page limit")
        seen_page_tokens.add(token)
        next_token = token

    observations = sorted(rows_by_key.values(), key=lambda row: (row["period_start_ms"], row["metric"]))
    eligible = [row for row in observations if row["available_at_ms"] <= window.observed_at_ms]
    if not observations:
        raise HistoricalSourceError("Coin Metrics returned no requested on-chain observations")
    return {
        "provider": "coinmetrics_community", "source_id": "coinmetrics_community",
        "asset_id": asset_id, "chain_id": chain, "frequency": "1d",
        "requested_metrics": list(requested), "requested_start": start, "requested_end": end,
        "publication_lag_ms": publication_lag_ms, "page_count": page_count,
        "observations": observations, "eligible_observations": eligible,
        "excluded_not_yet_available": len(observations) - len(eligible),
        "historical_only": True, "live_stream_used": False,
    }


def fetch_blockchain_com_charts_onchain_metrics(
    asset: str,
    metrics: tuple[str, ...] | list[str],
    window: HistoricalWindow,
    *,
    chain_id: str = "bitcoin",
    publication_lag_ms: int = 86_400_000,
    transport: Transport = _default_transport,
) -> dict[str, Any]:
    """Fetch daily BTC network charts from Blockchain.com historical charts.

    This provider is BTC-only. Metric names intentionally remain distinct from
    Coin Metrics metrics (e.g. unique_addresses_used is not silently equated to
    AdrActCnt). Every point receives a conservative publication-time proxy.
    """
    asset_id = asset.strip().lower() if isinstance(asset, str) else ""
    chain = chain_id.strip() if isinstance(chain_id, str) else ""
    endpoint_by_metric = {
        "unique_addresses_used": ("n-unique-addresses", "addresses"),
        "confirmed_transactions_per_day": ("n-transactions", "transactions"),
    }
    requested = tuple(item.strip() for item in metrics if isinstance(item, str) and item.strip())
    if (asset_id != "btc" or chain != "bitcoin" or not requested
            or len(set(requested)) != len(requested)
            or any(metric not in endpoint_by_metric for metric in requested)
            or not isinstance(publication_lag_ms, int) or isinstance(publication_lag_ms, bool)
            or publication_lag_ms < 0):
        raise ValueError("Blockchain.com charts adapter supports BTC/bitcoin and its documented daily metrics only")

    start = datetime.fromtimestamp(window.start_ms / 1000, tz=timezone.utc).date().isoformat()
    end = datetime.fromtimestamp((window.end_ms - 1) / 1000, tz=timezone.utc).date().isoformat()
    observations: list[dict[str, Any]] = []
    for metric in requested:
        endpoint, unit = endpoint_by_metric[metric]
        params = urllib.parse.urlencode({
            "start": start, "end": end, "format": "json",
            "sampled": "false", "metadata": "true",
        })
        payload = _get_json(f"https://api.blockchain.info/charts/{endpoint}?{params}", transport)
        if payload.get("status") != "ok" or payload.get("period") != "day":
            raise HistoricalSourceError("Blockchain.com chart status or daily period metadata is invalid")
        values = payload.get("values")
        if not isinstance(values, list):
            raise HistoricalSourceError(f"Blockchain.com chart {endpoint} is missing its values array")
        seen: dict[int, dict[str, Any]] = {}
        for raw in values:
            if not isinstance(raw, dict):
                raise HistoricalSourceError("Blockchain.com chart contains a malformed value row")
            timestamp = raw.get("x")
            if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
                raise HistoricalSourceError("Blockchain.com chart timestamp must be Unix seconds")
            period_start = int(timestamp) * 1000
            period_end = period_start + 86_400_000
            if period_start < window.start_ms or period_end > window.end_ms:
                continue
            value = _number(raw.get("y"), metric)
            observation = {
                "observation_id": f"blockchain_com:{metric}:{period_start}",
                "metric": metric, "asset_id": "btc", "chain_id": "bitcoin",
                "source_id": "blockchain_com_charts", "unit": unit,
                "period_start_ms": period_start, "period_end_ms": period_end,
                "available_at_ms": period_end + publication_lag_ms,
                "value": value,
            }
            if period_start in seen and seen[period_start] != observation:
                raise HistoricalSourceError("Blockchain.com chart contains conflicting duplicate daily points")
            seen[period_start] = observation
        observations.extend(seen[key] for key in sorted(seen))

    eligible = [row for row in observations if row["available_at_ms"] <= window.observed_at_ms]
    if not observations:
        raise HistoricalSourceError("Blockchain.com returned no observations in the requested historical window")
    return {
        "provider": "blockchain_com_charts", "source_id": "blockchain_com_charts",
        "asset_id": "btc", "chain_id": "bitcoin", "frequency": "1d",
        "requested_metrics": list(requested), "requested_start": start, "requested_end": end,
        "publication_lag_ms": publication_lag_ms,
        "observations": observations, "eligible_observations": eligible,
        "excluded_not_yet_available": len(observations) - len(eligible),
        "historical_only": True, "live_stream_used": False,
    }


def build_lesson23_historical_payload(
    asset: str,
    chain_id: str,
    window: HistoricalWindow,
    *,
    coinmetrics_metrics: tuple[str, ...] | list[str],
    coinmetrics_units: dict[str, str],
    policy: dict[str, Any],
    blockchain_metrics: tuple[str, ...] | list[str] = (),
    publication_lag_ms: int = 86_400_000,
    transport: Transport = _default_transport,
) -> dict[str, Any]:
    """Acquire and assemble point-in-time Lesson 23 evidence from known providers.

    Provider failures are reported individually. They do not fabricate values
    or silently relax the caller's required_metrics policy; the lesson will
    return partial/unknown if any required evidence is absent.
    """
    if not isinstance(policy, dict) or not isinstance(coinmetrics_units, dict):
        raise ValueError("Lesson 23 policy and Coin Metrics unit map are required")
    observations: list[dict[str, Any]] = []
    reports: dict[str, Any] = {}
    errors: dict[str, str] = {}

    try:
        result = fetch_coinmetrics_community_onchain_metrics(
            asset, coinmetrics_metrics, window, chain_id=chain_id,
            metric_units=coinmetrics_units, publication_lag_ms=publication_lag_ms,
            transport=transport,
        )
        reports["coinmetrics_community"] = {
            "status": "available", "observation_count": len(result["observations"]),
            "eligible_count": len(result["eligible_observations"]),
            "excluded_not_yet_available": result["excluded_not_yet_available"],
        }
        observations.extend(result["eligible_observations"])
    except HistoricalSourceError as exc:
        errors["coinmetrics_community"] = str(exc)
        reports["coinmetrics_community"] = {"status": "unavailable"}

    if blockchain_metrics:
        if isinstance(asset, str) and asset.strip().lower() == "btc":
            try:
                result = fetch_blockchain_com_charts_onchain_metrics(
                    asset, blockchain_metrics, window,
                    publication_lag_ms=publication_lag_ms, transport=transport,
                )
                reports["blockchain_com_charts"] = {
                    "status": "available", "observation_count": len(result["observations"]),
                    "eligible_count": len(result["eligible_observations"]),
                    "excluded_not_yet_available": result["excluded_not_yet_available"],
                }
                observations.extend(result["eligible_observations"])
            except HistoricalSourceError as exc:
                errors["blockchain_com_charts"] = str(exc)
                reports["blockchain_com_charts"] = {"status": "unavailable"}
        else:
            errors["blockchain_com_charts"] = "provider supports BTC/bitcoin only"
            reports["blockchain_com_charts"] = {"status": "not_applicable"}

    return {
        "observations": observations, "policy": dict(policy),
        "source_reports": reports, "source_errors": errors,
        "historical_only": True, "live_stream_used": False,
        "observed_at_ms": window.observed_at_ms,
    }

def build_genesis_historical_payload(
    *,
    symbol: str,
    instrument_id: str,
    interval_ms: int,
    observed_at_ms: int,
    bars: list[dict[str, Any]],
    source_id: str,
    close_time_semantics: str,
    context_evidence: dict[str, Any] | None = None,
    advanced_evidence: dict[str, Any] | None = None,
    extended_evidence: dict[str, Any] | None = None,
    research_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the existing Genesis runner payload without inventing missing feeds.

    The caller must pass one venue/instrument at a time. Cross-venue inputs are
    intentionally not merged here; each lesson still validates its own source,
    units, provenance and timestamps. Missing L2/derivatives/news/supply data
    remains absent so the existing lesson code can abstain.
    """
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("symbol is required")
    if not isinstance(instrument_id, str) or not instrument_id.strip():
        raise ValueError("instrument_id is required")
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("source_id is required")
    if isinstance(interval_ms, bool) or not isinstance(interval_ms, int) or interval_ms <= 0:
        raise ValueError("interval_ms must be a positive integer")
    if isinstance(observed_at_ms, bool) or not isinstance(observed_at_ms, int) or observed_at_ms <= 0:
        raise ValueError("observed_at_ms must be a positive integer")
    if close_time_semantics not in {"inclusive", "exclusive"}:
        raise ValueError("close_time_semantics must be inclusive or exclusive")
    if not isinstance(bars, list) or not bars:
        raise ValueError("at least one historical bar is required")
    previous = None
    for row in bars:
        if not isinstance(row, dict):
            raise ValueError("each historical bar must be an object")
        stamp = row.get("open_time_ms")
        close_stamp = row.get("close_time_ms")
        if (isinstance(stamp, bool) or not isinstance(stamp, int)
                or isinstance(close_stamp, bool) or not isinstance(close_stamp, int)):
            raise ValueError("historical bars require integer open_time_ms/close_time_ms")
        if stamp >= observed_at_ms or close_stamp > observed_at_ms:
            raise ValueError("historical bar is not closed by observed_at_ms")
        if previous is not None and stamp <= previous:
            raise ValueError("historical bars must be strictly chronological and deduplicated")
        previous = stamp

    context = dict(context_evidence or {})
    advanced = dict(advanced_evidence or {})
    extended = dict(extended_evidence or {})
    research = dict(research_payload or {})
    if not all(isinstance(item, dict) for item in (context, advanced, extended, research)):
        raise ValueError("evidence containers must be objects")
    reserved = {"observed_at_ms", "bars", "instrument_id", "expected_interval_ms"}
    if reserved.intersection(context) or reserved.intersection(advanced):
        raise ValueError("evidence overrides cannot replace canonical time/instrument/bar fields")

    foundation_payload = {
        "bars": bars, "interval_ms": interval_ms,
        "observed_at_ms": observed_at_ms,
        "close_time_semantics": close_time_semantics,
        "source_id": source_id,
    }
    context_payload = {
        **context, "bars": bars, "expected_interval_ms": interval_ms,
        "instrument_id": instrument_id, "observed_at_ms": observed_at_ms,
    }
    advanced_payload = {
        **advanced, "bars": bars, "expected_interval_ms": interval_ms,
        "instrument_id": instrument_id, "source_id": source_id,
        "observed_at_ms": observed_at_ms, "close_time_semantics": close_time_semantics,
    }
    return {
        "observed_at_ms": observed_at_ms,
        "symbol": symbol, "instrument_id": instrument_id,
        "foundation_payload": foundation_payload,
        "context_payload": context_payload,
        "advanced_payload": advanced_payload,
        "extended_payload": extended,
        "research_payload": research,
    }


def replay_genesis_historical_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Call the existing read-only Genesis runner with a prepared historical payload.

    This is only an acquisition-to-existing-runner bridge. It does not modify
    the runner's aggregation, calibration, lesson registry or scoring rules.
    """
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    from .storm_genesis_consensus import run_full_genesis_evidence
    return run_full_genesis_evidence(payload)


def _month_sequence(start_ms: int, end_ms: int) -> list[str]:
    start = datetime.fromtimestamp(start_ms / 1000, tz=timezone.utc)
    end = datetime.fromtimestamp((end_ms - 1) / 1000, tz=timezone.utc)
    year, month = start.year, start.month
    months = []
    while (year, month) <= (end.year, end.month):
        months.append(f"{year:04d}-{month:02d}")
        if month == 12:
            year, month = year + 1, 1
        else:
            month += 1
    return months


def fetch_historical_ohlcv_with_fallback(
    symbol: str,
    interval_ms: int,
    window: HistoricalWindow,
    *,
    source_order: tuple[str, ...] = ("binance_vision", "bybit_v5_historical", "okx_v5_historical"),
    binance_interval: str = "1d",
    binance_market: str = "spot",
    bybit_interval: str = "D",
    bybit_category: str = "spot",
    okx_instrument_id: str | None = None,
    okx_bar: str = "1Dutc",
    transport: Transport = _default_transport,
    timeout: int = 60,
) -> dict[str, Any]:
    """Use ordered historical providers as fallback without cross-venue merging.

    The first source with bars and zero interior interval gaps is selected. If
    no provider is gap-free, the best single-venue result (fewest gaps, then most
    rows, then source order) is returned with explicit partial-quality metadata.
    """
    if isinstance(interval_ms, bool) or not isinstance(interval_ms, int) or interval_ms <= 0:
        raise ValueError("interval_ms must be a positive integer")
    allowed = {"binance_vision", "bybit_v5_historical", "okx_v5_historical"}
    if not source_order or len(set(source_order)) != len(source_order) or any(x not in allowed for x in source_order):
        raise ValueError("source_order must contain unique supported historical providers")

    attempts: list[dict[str, str]] = []
    candidates: list[tuple[int, int, int, dict[str, Any]]] = []
    for source_index, source in enumerate(source_order):
        try:
            if source == "binance_vision":
                monthly_rows = []
                monthly_sha = {}
                for month in _month_sequence(window.start_ms, window.end_ms):
                    result = download_binance_vision_monthly_klines(
                        symbol, binance_interval, month, market=binance_market,
                        transport=transport, timeout=timeout,
                    )
                    monthly_sha[month] = result["archive_sha256"]
                    # Binance archive close_time_ms is inclusive. Require its
                    # exclusive successor to be <= as-of so a candle that has
                    # started but is not yet closed cannot enter historical replay.
                    monthly_rows.extend(
                        row for row in result["rows"]
                        if window.contains(row["open_time_ms"])
                        and row["close_time_ms"] + 1 <= window.observed_at_ms
                    )
                rows = sorted(monthly_rows, key=lambda row: row["open_time_ms"])
                close_semantics = "inclusive"
                source_id = f"binance_vision:{binance_market}:{symbol.upper()}:{binance_interval}"
                metadata = {"archive_sha256_by_month": monthly_sha}
            elif source == "bybit_v5_historical":
                result = fetch_bybit_historical_klines(
                    symbol, bybit_interval, window, category=bybit_category,
                    transport=transport, timeout=min(timeout, 30),
                )
                rows = result["rows"]
                close_semantics = "exclusive"
                source_id = result["source_id"]
                metadata = {"pages": result["pages"], "category": bybit_category}
            else:
                if not okx_instrument_id:
                    raise ValueError("okx_instrument_id is required when OKX is in source_order")
                result = fetch_okx_historical_candles(
                    okx_instrument_id, okx_bar, window,
                    transport=transport, timeout=min(timeout, 30),
                )
                rows = result["rows"]
                close_semantics = "exclusive"
                source_id = result["source_id"]
                metadata = {"pages": result["pages"], "instrument_id": okx_instrument_id}

            rows = sorted(rows, key=lambda row: row["open_time_ms"])
            if not rows:
                raise HistoricalSourceError("provider returned no bars in the requested window")
            timestamps = [row["open_time_ms"] for row in rows]
            if len(timestamps) != len(set(timestamps)):
                raise HistoricalSourceError("provider returned duplicate bar timestamps")
            gap_count = sum(1 for left, right in zip(timestamps, timestamps[1:])
                            if right - left != interval_ms)
            result = {
                "provider": source, "symbol": symbol.upper(),
                "window": window.__dict__, "interval_ms": interval_ms,
                "source_id": source_id, "close_time_semantics": close_semantics,
                "rows": rows, "row_count": len(rows), "interior_gap_count": gap_count,
                "completeness": "gap_free_in_supplied_rows" if gap_count == 0 else "partial_interior_gaps",
                "provider_metadata": metadata, "attempts": list(attempts),
            }
            candidates.append((gap_count, -len(rows), source_index, result))
            if gap_count == 0:
                result["attempts"].append({"provider": source, "status": "selected_gap_free"})
                return result
            attempts.append({"provider": source, "status": "partial", "reason": f"interior_gap_count={gap_count}"})
        except Exception as exc:
            attempts.append({"provider": source, "status": "unavailable",
                             "reason": f"{type(exc).__name__}: {str(exc)[:240]}"})

    if not candidates:
        return {
            "status": "unavailable", "symbol": symbol.upper(),
            "window": window.__dict__, "interval_ms": interval_ms,
            "rows": [], "row_count": 0, "interior_gap_count": None,
            "attempts": attempts, "completeness": "unavailable_all_sources_failed",
        }
    _, _, _, best = min(candidates, key=lambda item: item[:3])
    best["attempts"] = attempts + [{"provider": best["provider"], "status": "selected_partial_best_available"}]
    return best
