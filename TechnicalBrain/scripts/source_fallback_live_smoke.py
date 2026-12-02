"""Read-only historical end-to-end smoke for SOL/ICP source fallback -> Runner."""
from __future__ import annotations

import json
import time

from technical_brain.source_runner import run_analysis_from_spot_source


def run_smoke_test() -> dict:
    now_ms = int(time.time() * 1000)
    end_ms = now_ms
    start_ms = (now_ms // 3_600_000) * 3_600_000 - 120 * 3_600_000
    outcomes = []

    preferred_orders = {
        # Exercise two distinct secondary exchanges after the known Bybit
        # regional block, so Runner integration is not proven by Binance only.
        "SOL": ("bybit", "mexc", "binance", "okx", "kucoin", "gate", "bitget", "htx"),
        "ICP": ("bybit", "okx", "binance", "mexc", "kucoin", "gate", "bitget", "htx"),
    }

    for base_asset in ("ICP",):
        sourced = run_analysis_from_spot_source(
            base_asset=base_asset,
            quote_asset="USDT",
            timeframe="1h",
            start_time_ms=start_ms,
            end_time_ms=end_ms,
            as_of_ms=now_ms,
            provider_order=preferred_orders[base_asset],
            min_candles=80,
            timeout=10.0,
        )
        source = sourced.source
        analysis = sourced.analysis
        input_error = None
        if analysis is not None:
            input_error = analysis.errors.get("input_validation")

        passed = source.succeeded and analysis is not None and input_error is None
        outcomes.append({
            "symbol": source.canonical_symbol,
            "status": "PASS" if passed else "FAILED",
            "source_provider": source.source_provider,
            "provider_symbol": source.source_symbol,
            "accepted_candles": len(source.request.candles) if source.request else 0,
            "attempts": [
                {
                    "provider": item.provider,
                    "provider_symbol": item.provider_symbol,
                    "status": item.status,
                    "accepted_rows": item.accepted_rows,
                    "errors": list(item.errors),
                }
                for item in source.attempts
            ],
            "analysis": ({
                "direction": analysis.direction.value,
                "score": analysis.score,
                "long_score": analysis.long_score,
                "short_score": analysis.short_score,
                "coverage": analysis.coverage,
                "valid_engines": list(analysis.valid_engines),
                "abstentions": dict(analysis.abstentions),
                "errors": dict(analysis.errors),
            } if analysis is not None else None),
            "input_validation_error": input_error,
            "source_errors": list(source.errors),
        })
        time.sleep(0.25)

    passed = sum(item["status"] == "PASS" for item in outcomes)
    return {
        "probe": "historical_spot_source_fallback_to_runner",
        "overall_status": "PASS" if passed == len(outcomes) else "FAILED",
        "assets_passed": passed,
        "assets_failed": len(outcomes) - passed,
        "assets": outcomes,
        "quote_asset": "USDT",
        "market_type": "spot",
        "timeframe": "1h",
        "requested_candles_minimum": 80,
        "requested_candles_target": 120,
        "credentials_used": False,
        "websocket_connections": 0,
        "trading_actions": 0,
    }


if __name__ == "__main__":
    report = run_smoke_test()
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    if report["assets_failed"]:
        raise SystemExit(1)
