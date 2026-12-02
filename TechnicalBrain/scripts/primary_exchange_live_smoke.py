"""Controlled read-only OHLCV smoke test for three primary Spot providers."""
from __future__ import annotations

import json
import time

from technical_brain.adapters.binance import fetch_binance_spot_ohlcv
from technical_brain.adapters.bybit import fetch_bybit_ohlcv
from technical_brain.adapters.okx import fetch_okx_history_ohlcv


def _check_result(provider: str, result, *, now_ms: int) -> dict:
    if result.request is None:
        raise RuntimeError(f"{provider}:NO_ANALYSIS_REQUEST:{getattr(result, 'errors', ())}")
    candles = result.request.candles
    if not candles:
        raise RuntimeError(f"{provider}:NO_CLOSED_CANDLES")
    times = [c.open_time_ms for c in candles]
    if times != sorted(set(times)):
        raise RuntimeError(f"{provider}:CANDLE_TIMESTAMPS_NOT_STRICTLY_ASCENDING")
    latest = candles[-1]
    age_ms = now_ms - latest.close_time_ms
    if age_ms < 0:
        raise RuntimeError(f"{provider}:LATEST_CANDLE_CLOSE_IN_FUTURE")
    if age_ms > 300_000:
        raise RuntimeError(f"{provider}:LATEST_CLOSED_CANDLE_STALE:{age_ms}ms")
    return {
        "provider": provider,
        "market_type": result.market_type,
        "symbol": result.symbol,
        "timeframe": result.timeframe,
        "accepted_candles": len(candles),
        "latest_candle_age_ms": age_ms,
        "pages": result.pages,
        "credentials_used": False,
        "trading_actions": 0,
    }


def run_smoke_test() -> dict:
    now_ms = int(time.time() * 1000)
    start_ms = now_ms - 5 * 60_000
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
    results = []
    results.append(_check_result(
        "binance",
        fetch_binance_spot_ohlcv(**common),
        now_ms=now_ms,
    ))
    bybit_args = {**common, "timeframe": "1"}
    results.append(_check_result(
        "bybit",
        fetch_bybit_ohlcv(**bybit_args, category="spot"),
        now_ms=now_ms,
    ))
    okx_args = {**common, "symbol": "BTC-USDT"}
    results.append(_check_result(
        "okx",
        fetch_okx_history_ohlcv(**okx_args, market_type="spot"),
        now_ms=now_ms,
    ))
    return {
        "probe": "primary_spot_historical_ohlcv",
        "network_requests": "bounded public REST only; no WebSocket",
        "providers_passed": len(results),
        "providers": results,
    }


if __name__ == "__main__":
    try:
        print(json.dumps(run_smoke_test(), ensure_ascii=False, sort_keys=True))
    except Exception as exc:
        print(json.dumps({"probe": "primary_spot_historical_ohlcv",
                          "status": "FAILED", "reason": str(exc)},
                         ensure_ascii=False, sort_keys=True))
        raise SystemExit(1)
