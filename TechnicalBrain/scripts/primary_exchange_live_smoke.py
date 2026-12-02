"""Controlled read-only OHLCV smoke test for configured primary Spot providers."""
from __future__ import annotations

import json
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

_BINGX_BASE_URL = "https://open-api.bingx.com"
_BINGX_SYMBOL_PATH = "/openApi/spot/v1/common/symbols"
_BINGX_HISTORICAL_PATH = "/openApi/market/his/v1/kline"
_BINGX_CURRENT_KLINE_PATH = "/openApi/spot/v2/market/kline"

from technical_brain.adapters.binance import fetch_binance_spot_ohlcv
from technical_brain.adapters.bybit import fetch_bybit_ohlcv
from technical_brain.adapters.okx import fetch_okx_history_ohlcv
from technical_brain.adapters.mexc import fetch_mexc_spot_ohlcv
from technical_brain.adapters.kucoin import fetch_kucoin_spot_ohlcv
from technical_brain.adapters.gate import fetch_gate_spot_ohlcv
from technical_brain.adapters.bitget import fetch_bitget_spot_history_ohlcv
from technical_brain.adapters.kraken import fetch_kraken_spot_ohlcv
from technical_brain.adapters.coinbase import fetch_coinbase_spot_ohlcv
from technical_brain.adapters.htx import fetch_htx_spot_ohlcv
from technical_brain.adapters.bitfinex import fetch_bitfinex_spot_ohlcv
from technical_brain.adapters.bingx import fetch_bingx_spot_ohlcv


def _check_result(provider: str, result, *, now_ms: int) -> dict:
    errors = tuple(getattr(result, "errors", ()))
    if result.request is None:
        reason = " | ".join(str(item) for item in errors) or "NO_ANALYSIS_REQUEST"
        if "403" in reason and ("CloudFront" in reason or "country" in reason.lower()):
            return {"provider": provider, "status": "GEO_BLOCKED",
                    "reason": "PUBLIC_ENDPOINT_REJECTED_RUNNER_REGION"}
        return {"provider": provider, "status": "FAILED", "reason": reason}
    candles = result.request.candles
    if not candles:
        return {"provider": provider, "status": "FAILED", "reason": "NO_CLOSED_CANDLES"}
    times = [c.open_time_ms for c in candles]
    if times != sorted(set(times)):
        return {"provider": provider, "status": "FAILED",
                "reason": "CANDLE_TIMESTAMPS_NOT_STRICTLY_ASCENDING"}
    latest = candles[-1]
    age_ms = now_ms - latest.close_time_ms
    if age_ms < 0:
        return {"provider": provider, "status": "FAILED",
                "reason": "LATEST_CANDLE_CLOSE_IN_FUTURE"}
    if age_ms > 300_000:
        return {"provider": provider, "status": "FAILED",
                "reason": f"LATEST_CLOSED_CANDLE_STALE:{age_ms}ms"}
    return {
        "provider": provider,
        "status": "PASS",
        "market_type": result.market_type,
        "symbol": result.symbol,
        "timeframe": result.timeframe,
        "accepted_candles": len(candles),
        "latest_candle_age_ms": age_ms,
        "pages": result.pages,
        "source_endpoints": list(getattr(result, "source_endpoints", ())),
        "warnings": list(getattr(result, "warnings", ())),
        "credentials_used": False,
        "trading_actions": 0,
    }



def _bingx_get_json(path: str, params: dict, *, timeout: float = 10.0):
    """Issue one bounded, public read-only BingX GET request."""
    url = f"{_BINGX_BASE_URL}{path}?{urlencode(params)}"
    request = Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "TechnicalBrain/0.1"},
        method="GET",
    )
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _summarize_bingx_diagnostic_response(probe: str, payload: object) -> dict:
    """Reduce a public BingX response to auditable, non-price diagnostic fields."""
    if not isinstance(payload, dict):
        return {"probe": probe, "status": "RESPONSE_SHAPE_INVALID"}
    code = payload.get("code")
    if code not in (0, "0", None):
        return {
            "probe": probe,
            "status": "API_ERROR",
            "api_code": str(code),
            "message": str(payload.get("msg", ""))[:200],
        }
    data = payload.get("data")
    if probe == "symbol_listing":
        rows = data.get("symbols") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return {"probe": probe, "status": "RESPONSE_SHAPE_INVALID"}
        matches = [
            {
                key: row.get(key)
                for key in ("symbol", "status", "state")
                if key in row
            }
            for row in rows
            if isinstance(row, dict) and row.get("symbol") == "BTC-USDT"
        ]
        return {
            "probe": probe,
            "status": "MATCH" if matches else "NOT_LISTED",
            "matches": matches,
        }
    if not isinstance(data, list):
        return {"probe": probe, "status": "RESPONSE_SHAPE_INVALID"}
    timestamps = []
    for row in data:
        if isinstance(row, (list, tuple)) and row:
            try:
                timestamps.append(int(row[0]))
            except (TypeError, ValueError, OverflowError):
                continue
    return {
        "probe": probe,
        "status": "DATA" if data else "EMPTY_DATA",
        "row_count": len(data),
        "first_open_time_ms": min(timestamps) if timestamps else None,
        "last_open_time_ms": max(timestamps) if timestamps else None,
    }


def _run_bingx_diagnostics(
    now_ms: int, *, get_json=None, sleep=time.sleep
) -> dict:
    """Compare symbol listing, legacy historical, and current Spot kline routes.

    The probes are deliberately small and read-only. Requests are spaced by at
    least 1.05 seconds to stay conservative against per-endpoint rate limits.
    """
    getter = get_json or _bingx_get_json
    minute_open = (now_ms // 60_000) * 60_000
    latest_closed_open = minute_open - 60_000
    window_start = latest_closed_open - 4 * 60_000
    window_end = latest_closed_open
    common_window = {
        "symbol": "BTC-USDT",
        "interval": "1m",
        "startTime": window_start,
        "endTime": window_end,
        "limit": 5,
    }
    probes = [
        (
            "symbol_listing",
            _BINGX_SYMBOL_PATH,
            {"symbol": "BTC-USDT"},
        ),
        (
            "historical_latest",
            _BINGX_HISTORICAL_PATH,
            {"symbol": "BTC-USDT", "interval": "1m", "limit": 5},
        ),
        (
            "historical_window_5m",
            _BINGX_HISTORICAL_PATH,
            common_window,
        ),
        (
            "historical_window_24h_ago",
            _BINGX_HISTORICAL_PATH,
            {
                **common_window,
                "startTime": window_start - 86_400_000,
                "endTime": window_end - 86_400_000,
            },
        ),
        (
            "historical_window_2d_ago",
            _BINGX_HISTORICAL_PATH,
            {
                **common_window,
                "startTime": window_start - 2 * 86_400_000,
                "endTime": window_end - 2 * 86_400_000,
            },
        ),
        (
            "historical_window_7d_ago",
            _BINGX_HISTORICAL_PATH,
            {
                **common_window,
                "startTime": window_start - 7 * 86_400_000,
                "endTime": window_end - 7 * 86_400_000,
            },
        ),
        (
            "historical_window_30d_ago",
            _BINGX_HISTORICAL_PATH,
            {
                **common_window,
                "startTime": window_start - 30 * 86_400_000,
                "endTime": window_end - 30 * 86_400_000,
            },
        ),
        (
            "historical_window_365d_ago",
            _BINGX_HISTORICAL_PATH,
            {
                **common_window,
                "startTime": window_start - 365 * 86_400_000,
                "endTime": window_end - 365 * 86_400_000,
            },
        ),
        (
            "current_spot_kline_window_5m",
            _BINGX_CURRENT_KLINE_PATH,
            common_window,
        ),
        (
            "current_spot_kline_window_24h_ago",
            _BINGX_CURRENT_KLINE_PATH,
            {
                **common_window,
                "startTime": window_start - 86_400_000,
                "endTime": window_end - 86_400_000,
            },
        ),
        (
            "current_spot_kline_window_2d_ago",
            _BINGX_CURRENT_KLINE_PATH,
            {
                **common_window,
                "startTime": window_start - 2 * 86_400_000,
                "endTime": window_end - 2 * 86_400_000,
            },
        ),
        (
            "current_spot_kline_window_30d_ago",
            _BINGX_CURRENT_KLINE_PATH,
            {
                **common_window,
                "startTime": window_start - 30 * 86_400_000,
                "endTime": window_end - 30 * 86_400_000,
            },
        ),
        (
            "current_spot_kline_window_365d_ago",
            _BINGX_CURRENT_KLINE_PATH,
            {
                **common_window,
                "startTime": window_start - 365 * 86_400_000,
                "endTime": window_end - 365 * 86_400_000,
            },
        ),
    ]
    results = []
    historical_latest_payload = None
    for name, path, params in probes:
        sleep(1.05)
        try:
            payload = getter(path, dict(params))
            if name == "historical_latest":
                historical_latest_payload = payload
            results.append(_summarize_bingx_diagnostic_response(name, payload))
        except Exception as exc:
            results.append({
                "probe": name,
                "status": "REQUEST_ERROR",
                "reason": f"{type(exc).__name__}:{str(exc)[:160]}",
            })

    # Re-query the exact timestamps returned by the historical endpoint when
    # called without a time window. This checks whether its current-window
    # 100204 response is caused by time-range selection rather than no market data.
    historical_rows = (
        historical_latest_payload.get("data")
        if isinstance(historical_latest_payload, dict)
        and historical_latest_payload.get("code") in (0, "0", None)
        else None
    )
    historical_times = []
    if isinstance(historical_rows, list):
        for row in historical_rows:
            if isinstance(row, (list, tuple)) and row:
                try:
                    historical_times.append(int(row[0]))
                except (TypeError, ValueError, OverflowError):
                    continue
    if historical_times:
        sleep(1.05)
        try:
            historical_anchor_payload = getter(
                _BINGX_HISTORICAL_PATH,
                {
                    "symbol": "BTC-USDT",
                    "interval": "1m",
                    "startTime": min(historical_times),
                    "endTime": max(historical_times),
                    "limit": min(5, len(historical_times)),
                },
            )
            results.append(
                _summarize_bingx_diagnostic_response(
                    "historical_window_from_latest_response",
                    historical_anchor_payload,
                )
            )
        except Exception as exc:
            results.append({
                "probe": "historical_window_from_latest_response",
                "status": "REQUEST_ERROR",
                "reason": f"{type(exc).__name__}:{str(exc)[:160]}",
            })
    else:
        results.append({
            "probe": "historical_window_from_latest_response",
            "status": "SKIPPED_NO_HISTORICAL_TIMESTAMP",
        })

    return {
        "symbol": "BTC-USDT",
        "market_type": "spot",
        "timeframe": "1m",
        "window_start_ms": window_start,
        "window_end_ms": window_end,
        "probes": results,
        "credentials_used": False,
        "trading_actions": 0,
    }



def _run_bingx_adapter_history_probe(now_ms: int, *, fetcher=None) -> dict:
    """Exercise the actual adapter against a small historical BTC-USDT window."""
    adapter = fetcher or fetch_bingx_spot_ohlcv
    minute_open = (now_ms // 60_000) * 60_000
    end_ms = minute_open - 30 * 86_400_000
    start_ms = end_ms - 4 * 60_000
    try:
        result = adapter(
            symbol="BTC-USDT",
            timeframe="1m",
            start_time_ms=start_ms,
            end_time_ms=end_ms,
            as_of_ms=now_ms,
            limit=5,
            max_pages=4,
            max_retries=1,
        )
    except Exception as exc:
        return {
            "status": "REQUEST_ERROR",
            "reason": f"{type(exc).__name__}:{str(exc)[:180]}",
            "symbol": "BTC-USDT",
            "market_type": "spot",
            "timeframe": "1m",
            "window_start_ms": start_ms,
            "window_end_ms": end_ms,
            "credentials_used": False,
            "trading_actions": 0,
        }

    request = getattr(result, "request", None)
    candles = tuple(getattr(request, "candles", ())) if request is not None else ()
    accepted = bool(
        request is not None
        and getattr(request, "symbol", None) == "BTC-USDT"
        and getattr(request, "timeframe", None) == "1m"
        and candles
        and all(start_ms <= candle.open_time_ms <= end_ms for candle in candles)
        and [candle.open_time_ms for candle in candles]
        == sorted({candle.open_time_ms for candle in candles})
    )
    return {
        "status": "PASS" if accepted else "FAILED",
        "provider": getattr(result, "provider", "bingx"),
        "market_type": getattr(result, "market_type", "spot"),
        "symbol": getattr(result, "symbol", "BTC-USDT"),
        "timeframe": getattr(result, "timeframe", "1m"),
        "accepted_candles": len(candles),
        "pages": getattr(result, "pages", 0),
        "source_endpoints": list(getattr(result, "source_endpoints", ())),
        "warnings": list(getattr(result, "warnings", ())),
        "errors": list(getattr(result, "errors", ())),
        "window_start_ms": start_ms,
        "window_end_ms": end_ms,
        "credentials_used": False,
        "trading_actions": 0,
    }


def run_smoke_test() -> dict:
    now_ms = int(time.time() * 1000)
    # Align the lower bound to the 1m candle grid; Kraken's OHLC endpoint
    # returns candle-open timestamps, not arbitrary millisecond boundaries.
    start_ms = (now_ms // 60_000) * 60_000 - 5 * 60_000
    common = {
        "symbol": "BTCUSDT",
        "timeframe": "1m",
        "start_time_ms": start_ms,
        "end_time_ms": now_ms,
        "as_of_ms": now_ms,
        "limit": 5,
        "max_retries": 1,
        "backoff_seconds": 0.5,
    }
    probes = [
        ("binance", lambda: fetch_binance_spot_ohlcv(**common)),
        ("bybit", lambda: fetch_bybit_ohlcv(
            **{**common, "timeframe": "1"}, category="spot"
        )),
        ("okx", lambda: fetch_okx_history_ohlcv(
            **{**common, "symbol": "BTC-USDT"}, market_type="spot"
        )),
        ("mexc", lambda: fetch_mexc_spot_ohlcv(**common)),
        ("kucoin", lambda: fetch_kucoin_spot_ohlcv(
            **{**common, "symbol": "BTC-USDT"}
        )),
        ("gate", lambda: fetch_gate_spot_ohlcv(
            **{**common, "symbol": "BTC_USDT"}
        )),
        ("bitget", lambda: fetch_bitget_spot_history_ohlcv(**common)),
        ("kraken", lambda: fetch_kraken_spot_ohlcv(
            **{key: value for key, value in common.items() if key not in {"limit", "symbol"}},
            symbol="XBTUSDT",
        )),
        ("coinbase", lambda: fetch_coinbase_spot_ohlcv(
            **{**common, "symbol": "BTC-USD"}
        )),
        ("htx", lambda: fetch_htx_spot_ohlcv(
            **{key: value for key, value in common.items() if key not in {"limit", "symbol"}},
            symbol="btcusdt", size=10,
        )),
        ("bitfinex", lambda: fetch_bitfinex_spot_ohlcv(
            **{**common, "symbol": "tBTCUSD"}
        )),
        ("bingx", lambda: fetch_bingx_spot_ohlcv(
            **{
                **common,
                "symbol": "BTC-USDT",
                "start_time_ms": common["start_time_ms"] - 15 * 60_000,
                "end_time_ms": common["end_time_ms"] - 60_000,
                "limit": 20,
            }
        )),
    ]
    outcomes = []
    for index, (provider, call) in enumerate(probes):
        if index:
            time.sleep(1.0)
        try:
            outcomes.append(_check_result(provider, call(), now_ms=now_ms))
        except Exception as exc:
            outcomes.append({
                "provider": provider,
                "status": "FAILED",
                "reason": f"UNHANDLED_{type(exc).__name__}:{str(exc)[:240]}",
            })
    passed = sum(item["status"] == "PASS" for item in outcomes)
    blocked = sum(item["status"] == "GEO_BLOCKED" for item in outcomes)
    failed = sum(item["status"] == "FAILED" for item in outcomes)
    return {
        "probe": "primary_spot_historical_ohlcv",
        "overall_status": "PASS" if passed == len(outcomes) else "PARTIAL",
        "providers_passed": passed,
        "providers_geo_blocked": blocked,
        "providers_failed": failed,
        "providers": outcomes,
        "bingx_diagnostics": _run_bingx_diagnostics(now_ms),
        "bingx_adapter_historical_fallback": _run_bingx_adapter_history_probe(now_ms),
        "credentials_used": False,
        "websocket_connections": 0,
        "trading_actions": 0,
    }


if __name__ == "__main__":
    report = run_smoke_test()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    if report["providers_passed"] < 2:
        raise SystemExit(1)
