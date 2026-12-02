"""Safe, quote-consistent historical Spot provider fallback."""
from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any

from ..contracts import AnalysisRequest
from .binance import fetch_binance_spot_ohlcv
from .bitget import fetch_bitget_spot_history_ohlcv
from .bybit import fetch_bybit_ohlcv
from .gate import fetch_gate_spot_ohlcv
from .htx import fetch_htx_spot_ohlcv
from .kucoin import fetch_kucoin_spot_ohlcv
from .mexc import fetch_mexc_spot_ohlcv
from .okx import fetch_okx_history_ohlcv

_DEFAULT_PROVIDER_ORDER = ("binance", "bybit", "okx", "mexc", "kucoin", "gate", "bitget", "htx")
_ASSET_RE = re.compile(r"^[A-Z0-9]{1,20}$")


@dataclass(frozen=True)
class SpotProvider:
    """Provider mapping within one explicitly compatible quote/market group."""
    name: str
    symbol_style: str
    fetcher: Callable[..., Any]
    extra_kwargs: tuple[tuple[str, Any], ...] = ()
    timeframe_map: tuple[tuple[str, str], ...] = ()
    volume_unit_field: str | None = None
    required_volume_unit: str = "base"


@dataclass(frozen=True)
class ProviderAttempt:
    provider: str
    provider_symbol: str
    status: str
    received_rows: int = 0
    accepted_rows: int = 0
    pages: int = 0
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceFetchResult:
    request: AnalysisRequest | None
    canonical_symbol: str
    base_asset: str
    quote_asset: str
    market_type: str
    timeframe: str
    start_time_ms: int
    end_time_ms: int
    as_of_ms: int
    source_provider: str | None
    source_symbol: str | None
    attempts: tuple[ProviderAttempt, ...]
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def succeeded(self) -> bool:
        return self.request is not None

    @property
    def status(self) -> str:
        return "PASS" if self.succeeded else "FAILED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "canonical_symbol": self.canonical_symbol,
            "base_asset": self.base_asset,
            "quote_asset": self.quote_asset,
            "market_type": self.market_type,
            "timeframe": self.timeframe,
            "start_time_ms": self.start_time_ms,
            "end_time_ms": self.end_time_ms,
            "as_of_ms": self.as_of_ms,
            "source_provider": self.source_provider,
            "source_symbol": self.source_symbol,
            "accepted_candles": len(self.request.candles) if self.request else 0,
            "attempts": [asdict(item) for item in self.attempts],
            "errors": list(self.errors),
            "warnings": list(self.warnings),
        }


def _default_providers() -> tuple[SpotProvider, ...]:
    # Adapter volume fields are base-asset units, except Gate which is checked
    # against the response-specific volume_unit and admitted only for "base".
    return (
        SpotProvider("binance", "concat", fetch_binance_spot_ohlcv),
        SpotProvider(
            "bybit", "concat", fetch_bybit_ohlcv,
            extra_kwargs=(("category", "spot"),),
            timeframe_map=(("1m", "1"), ("3m", "3"), ("5m", "5"), ("15m", "15"),
                           ("30m", "30"), ("1h", "60"), ("2h", "120"), ("4h", "240"),
                           ("6h", "360"), ("12h", "720"), ("1d", "D"), ("1w", "W")),
        ),
        SpotProvider(
            "okx", "dash", fetch_okx_history_ohlcv,
            extra_kwargs=(("market_type", "spot"),),
            timeframe_map=(("1h", "1H"), ("2h", "2H"), ("4h", "4H"),
                           ("6h", "6Hutc"), ("12h", "12Hutc"),
                           ("1d", "1Dutc"), ("1w", "1Wutc")),
        ),
        SpotProvider(
            "mexc", "concat", fetch_mexc_spot_ohlcv,
            timeframe_map=(("1h", "60m"), ("1w", "1W")),
        ),
        SpotProvider("kucoin", "dash", fetch_kucoin_spot_ohlcv),
        SpotProvider("gate", "underscore", fetch_gate_spot_ohlcv,
                     volume_unit_field="volume_unit", required_volume_unit="base"),
        SpotProvider(
            "bitget", "concat", fetch_bitget_spot_history_ohlcv,
            timeframe_map=(("1h", "1H"), ("4h", "4H"), ("6h", "6H"),
                           ("12h", "12H"), ("1d", "1D")),
        ),
        SpotProvider("htx", "lower_concat", fetch_htx_spot_ohlcv),
    )


def _provider_timeframe(spec: SpotProvider, timeframe: str) -> str:
    return dict(spec.timeframe_map).get(timeframe, timeframe)


def _provider_symbol(spec: SpotProvider, base: str, quote: str) -> str:
    if spec.symbol_style == "concat":
        return base + quote
    if spec.symbol_style == "dash":
        return f"{base}-{quote}"
    if spec.symbol_style == "underscore":
        return f"{base}_{quote}"
    if spec.symbol_style == "lower_concat":
        return (base + quote).lower()
    raise ValueError(f"UNSUPPORTED_SYMBOL_STYLE:{spec.symbol_style}")


def _error_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value[:300],) if value else ()
    try:
        return tuple(str(item)[:300] for item in value)
    except TypeError:
        return (str(value)[:300],)


def _failure_status(errors: tuple[str, ...]) -> str:
    text = " ".join(errors).lower()
    if "403" in text and any(token in text for token in ("cloudfront", "country", "region", "geo")):
        return "GEO_BLOCKED"
    return "FAILED"


def _empty_result(base: str, quote: str, timeframe: str, start: int, end: int,
                  as_of: int, error: str) -> SourceFetchResult:
    return SourceFetchResult(
        None, f"{base}{quote}", base, quote, "spot", timeframe,
        start, end, as_of, None, None, (), errors=(error,),
    )


def fetch_spot_ohlcv_with_fallback(
    *,
    base_asset: str,
    quote_asset: str,
    timeframe: str,
    start_time_ms: int,
    end_time_ms: int,
    as_of_ms: int,
    provider_order: Sequence[str] | None = None,
    providers: Sequence[SpotProvider] | None = None,
    min_candles: int = 1,
    timeout: float = 10.0,
) -> SourceFetchResult:
    """Fetch one historical Spot pair with ordered, quote-safe provider fallback.

    Only the USDT-quoted Spot group is enabled. USD, USDC, IRT and derivative
    markets are deliberately excluded rather than being silently converted.
    Candles from different venues are never merged. The returned AnalysisRequest
    uses BASEQUOTE; source-specific symbol and attempt lineage remain attached.
    """
    base = base_asset.strip().upper() if isinstance(base_asset, str) else ""
    quote = quote_asset.strip().upper() if isinstance(quote_asset, str) else ""
    safe_timeframe = timeframe if isinstance(timeframe, str) else ""
    if not _ASSET_RE.fullmatch(base) or not _ASSET_RE.fullmatch(quote):
        return _empty_result(base, quote, safe_timeframe, start_time_ms, end_time_ms, as_of_ms, "ASSET_SYMBOL_INVALID")
    if quote != "USDT":
        return _empty_result(base, quote, safe_timeframe, start_time_ms, end_time_ms, as_of_ms,
                             f"NO_COMPATIBLE_SPOT_PROVIDER_GROUP:{quote}")
    if not safe_timeframe.strip():
        return _empty_result(base, quote, "", start_time_ms, end_time_ms, as_of_ms, "TIMEFRAME_INVALID")

    numbers = (start_time_ms, end_time_ms, as_of_ms, min_candles)
    if any(isinstance(value, bool) or not isinstance(value, int) for value in numbers):
        return _empty_result(base, quote, safe_timeframe, start_time_ms, end_time_ms, as_of_ms, "TIME_PARAMETERS_INVALID")
    if start_time_ms <= 0 or end_time_ms < start_time_ms or as_of_ms <= 0:
        return _empty_result(base, quote, safe_timeframe, start_time_ms, end_time_ms, as_of_ms, "TIME_WINDOW_INVALID")
    if min_candles < 1:
        return _empty_result(base, quote, safe_timeframe, start_time_ms, end_time_ms, as_of_ms, "MIN_CANDLES_INVALID")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        return _empty_result(base, quote, safe_timeframe, start_time_ms, end_time_ms, as_of_ms, "TIMEOUT_INVALID")

    registry = tuple(providers) if providers is not None else _default_providers()
    names = tuple(spec.name for spec in registry)
    if not registry or len(set(names)) != len(names):
        return _empty_result(base, quote, safe_timeframe, start_time_ms, end_time_ms, as_of_ms, "PROVIDER_REGISTRY_INVALID")
    order = tuple(provider_order) if provider_order is not None else (
        _DEFAULT_PROVIDER_ORDER if providers is None else names
    )
    if not order or len(set(order)) != len(order):
        return _empty_result(base, quote, safe_timeframe, start_time_ms, end_time_ms, as_of_ms, "PROVIDER_ORDER_INVALID")
    by_name = {spec.name: spec for spec in registry}
    unknown = tuple(name for name in order if name not in by_name)
    if unknown:
        return _empty_result(base, quote, safe_timeframe, start_time_ms, end_time_ms, as_of_ms,
                             f"UNKNOWN_PROVIDER:{','.join(unknown)}")

    canonical_symbol = f"{base}{quote}"
    effective_end = min(end_time_ms, as_of_ms)
    attempts: list[ProviderAttempt] = []
    aggregate_warnings: list[str] = []

    for provider_name in order:
        spec = by_name[provider_name]
        symbol = _provider_symbol(spec, base, quote)
        kwargs = {
            "symbol": symbol,
            "timeframe": _provider_timeframe(spec, safe_timeframe),
            "start_time_ms": start_time_ms,
            "end_time_ms": end_time_ms,
            "as_of_ms": as_of_ms,
            "timeout": float(timeout),
        }
        kwargs.update(dict(spec.extra_kwargs))
        try:
            result = spec.fetcher(**kwargs)
        except Exception as exc:
            errors = (f"PROVIDER_EXCEPTION:{type(exc).__name__}:{str(exc)[:220]}",)
            attempts.append(ProviderAttempt(provider_name, symbol, _failure_status(errors), errors=errors))
            aggregate_warnings.extend(errors)
            continue

        errors = _error_tuple(getattr(result, "errors", ()))
        warnings = _error_tuple(getattr(result, "warnings", ()))
        aggregate_warnings.extend(warnings)
        try:
            received = max(0, int(getattr(result, "received_rows", 0)))
            pages = max(0, int(getattr(result, "pages", 0)))
        except (TypeError, ValueError, OverflowError):
            received, pages = 0, 0
        request = getattr(result, "request", None)

        if request is None:
            if not errors:
                errors = ("NO_ANALYSIS_REQUEST",)
            attempts.append(ProviderAttempt(
                provider_name, symbol, _failure_status(errors),
                received_rows=received, pages=pages, errors=errors, warnings=warnings,
            ))
            continue

        rejection = None
        if not isinstance(request, AnalysisRequest):
            rejection = "ADAPTER_REQUEST_TYPE_INVALID"
        elif str(getattr(result, "provider", "")).lower() != provider_name:
            rejection = "ADAPTER_PROVIDER_MISMATCH"
        elif str(getattr(result, "market_type", "")).lower() != "spot":
            rejection = "ADAPTER_MARKET_TYPE_MISMATCH"
        elif str(getattr(result, "symbol", "")).upper() != symbol.upper():
            rejection = "ADAPTER_SOURCE_SYMBOL_MISMATCH"
        elif request.symbol.upper() != symbol.upper():
            rejection = "ADAPTER_REQUEST_SYMBOL_MISMATCH"
        elif str(getattr(result, "timeframe", "")) != safe_timeframe:
            rejection = "ADAPTER_RESULT_TIMEFRAME_MISMATCH"
        elif request.timeframe != safe_timeframe:
            rejection = "ADAPTER_REQUEST_TIMEFRAME_MISMATCH"
        elif request.as_of_ms != as_of_ms:
            rejection = "ADAPTER_AS_OF_MISMATCH"

        if rejection is None and spec.volume_unit_field:
            unit = getattr(result, spec.volume_unit_field, None)
            if not isinstance(unit, str) or unit.strip().lower() != spec.required_volume_unit:
                rejection = f"VOLUME_UNIT_NOT_COMPATIBLE:{unit!r}"

        candles = tuple(request.candles) if rejection is None else ()
        if rejection is None and len(candles) < min_candles:
            rejection = f"INSUFFICIENT_CANDLES:{len(candles)}<{min_candles}"
        if rejection is None:
            opens = [candle.open_time_ms for candle in candles]
            if opens != sorted(set(opens)):
                rejection = "CANDLE_TIMESTAMPS_NOT_STRICTLY_ASCENDING"
            elif any(
                candle.open_time_ms < start_time_ms
                or candle.open_time_ms > effective_end
                or candle.close_time_ms < candle.open_time_ms
                or candle.close_time_ms > as_of_ms
                for candle in candles
            ):
                rejection = "CANDLE_OUTSIDE_REQUEST_OR_AS_OF_WINDOW"

        if rejection is not None:
            errors = (*errors, rejection)
            attempts.append(ProviderAttempt(
                provider_name, symbol, _failure_status(errors),
                received_rows=received, accepted_rows=len(candles), pages=pages,
                errors=errors, warnings=warnings,
            ))
            aggregate_warnings.append(f"{provider_name}:{rejection}")
            continue

        attempts.append(ProviderAttempt(
            provider_name, symbol, "PASS", received_rows=received,
            accepted_rows=len(candles), pages=pages, errors=errors, warnings=warnings,
        ))
        canonical_request = replace(request, symbol=canonical_symbol)
        return SourceFetchResult(
            canonical_request, canonical_symbol, base, quote, "spot",
            safe_timeframe, start_time_ms, end_time_ms, as_of_ms,
            provider_name, symbol, tuple(attempts),
            warnings=tuple(dict.fromkeys(aggregate_warnings)),
        )

    failure_errors = tuple(
        f"{item.provider}:{'|'.join(item.errors) or item.status}"
        for item in attempts
    )
    return SourceFetchResult(
        None, canonical_symbol, base, quote, "spot", safe_timeframe,
        start_time_ms, end_time_ms, as_of_ms, None, None, tuple(attempts),
        errors=(*failure_errors, "ALL_COMPATIBLE_PROVIDERS_FAILED"),
        warnings=tuple(dict.fromkeys(aggregate_warnings)),
    )
