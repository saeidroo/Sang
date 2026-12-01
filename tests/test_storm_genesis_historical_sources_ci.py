"""Network smoke replay using fixed, old ETH history only (no live candles)."""
from __future__ import annotations

import os

import pytest

from backend.learning.storm_genesis_historical_sources import (
    HistoricalSourceError,
    HistoricalWindow,
    download_binance_vision_monthly_klines,
    fetch_bybit_historical_klines,
    fetch_okx_historical_candles,
    fetch_coinmetrics_community_onchain_metrics,
    fetch_blockchain_com_charts_onchain_metrics,
    build_lesson23_historical_payload,
)
from backend.learning.storm_genesis_research import run_lessons_21_to_24


pytestmark = pytest.mark.skipif(
    os.getenv("STORM_GENESIS_RUN_HISTORICAL_NETWORK_TESTS") != "1",
    reason="fixed historical network replay is enabled only in its dedicated CI workflow",
)

# A closed, deliberately old month: 2024-03-01 00:00 UTC to 2024-04-01 00:00 UTC.
WINDOW = HistoricalWindow(
    start_ms=1_709_251_200_000,
    end_ms=1_711_929_600_000,
    observed_at_ms=1_711_929_600_000,
)


def test_ethusdt_binance_vision_official_archive_sha256():
    result = download_binance_vision_monthly_klines(
        "ETHUSDT", "1d", "2024-03", market="spot",
    )
    assert result["provider"] == "binance_vision"
    assert len(result["archive_sha256"]) == 64
    assert len(result["rows"]) >= 28
    assert all(WINDOW.contains(row["open_time_ms"]) for row in result["rows"])


def test_ethusdt_bybit_historical_api_fixed_window():
    try:
        result = fetch_bybit_historical_klines(
            "ETHUSDT", "D", WINDOW, category="spot",
        )
    except HistoricalSourceError as exc:
        # Bybit documents regional IP restrictions (HTTP 403). Do not attempt
        # alternate-region domains or bypass the restriction; other historical
        # sources (Binance Vision and OKX) remain independently tested.
        if "HTTPError: HTTP Error 403" in str(exc):
            pytest.skip("Bybit historical API is region-blocked for this CI runner (403); no geo-restriction bypass")
        raise
    assert result["provider"] == "bybit_v5_historical"
    assert result["rows"]
    assert all(WINDOW.contains(row["open_time_ms"]) for row in result["rows"])
    assert all(row["close_time_ms"] <= WINDOW.observed_at_ms for row in result["rows"])


def test_ethusdt_okx_historical_api_fixed_window():
    result = fetch_okx_historical_candles("ETH-USDT", "1Dutc", WINDOW)
    assert result["provider"] == "okx_v5_historical"
    assert result["rows"]
    assert all(row["confirm"] == "1" for row in result["rows"])
    assert all(WINDOW.contains(row["open_time_ms"]) for row in result["rows"])


def test_btc_coinmetrics_community_onchain_metrics_fixed_historical_window():
    # Historical-only March 2024 window. Two-day publication buffer prevents
    # same-day metrics from being treated as known before provider publication.
    window = HistoricalWindow(
        start_ms=1_709_251_200_000,
        end_ms=1_711_929_600_000,
        observed_at_ms=1_712_102_400_000,
    )
    policy = {
        "required_metrics": [
            "AdrActCnt", "TxCnt", "unique_addresses_used",
            "confirmed_transactions_per_day",
        ],
        "current_period_count": 10,
        "baseline_period_count": 10,
        "min_samples_per_window": 10,
        "max_age_ms": 40 * 86_400_000,
        "positive_change_pct": 10.0,
        "negative_change_pct": 10.0,
    }
    lesson_payload = build_lesson23_historical_payload(
        "btc", "bitcoin", window,
        coinmetrics_metrics=["AdrActCnt", "TxCnt"],
        coinmetrics_units={
            "AdrActCnt": "addresses_per_day",
            "TxCnt": "transactions_per_day",
        },
        blockchain_metrics=[
            "unique_addresses_used", "confirmed_transactions_per_day",
        ],
        policy=policy,
        publication_lag_ms=86_400_000,
    )
    assert lesson_payload["historical_only"] is True
    assert lesson_payload["live_stream_used"] is False
    assert lesson_payload["source_errors"] == {}
    assert set(lesson_payload["source_reports"]) == {
        "coinmetrics_community", "blockchain_com_charts",
    }
    assert len(lesson_payload["observations"]) >= 4 * 28

    brain = run_lessons_21_to_24(
        {"lesson_23_payload": lesson_payload}, observed_at_ms=window.observed_at_ms,
    )
    lesson23 = brain["lessons"]["23"]
    assert lesson23["status"] == "available"
    assert lesson23["metric_period_alignment_valid"] is True
    assert lesson23["source_ids"] == [
        "blockchain_com_charts", "coinmetrics_community",
    ]
    assert lesson23["asset_id"] == "btc"
    assert lesson23["chain_id"] == "bitcoin"
    assert lesson23["score"] is None  # no unvalidated market-score mapping


def test_eth_coinmetrics_community_onchain_metrics_fixed_historical_window():
    # ETH is checked independently: Blockchain.com is BTC-only and must not
    # be silently used as a fallback for Ethereum.
    window = HistoricalWindow(
        start_ms=1_709_251_200_000,
        end_ms=1_711_929_600_000,
        observed_at_ms=1_712_102_400_000,
    )
    policy = {
        "required_metrics": ["AdrActCnt", "TxCnt"],
        "current_period_count": 10,
        "baseline_period_count": 10,
        "min_samples_per_window": 10,
        "max_age_ms": 40 * 86_400_000,
        "positive_change_pct": 10.0,
        "negative_change_pct": 10.0,
    }
    lesson_payload = build_lesson23_historical_payload(
        "eth", "ethereum", window,
        coinmetrics_metrics=["AdrActCnt", "TxCnt"],
        coinmetrics_units={
            "AdrActCnt": "addresses_per_day",
            "TxCnt": "transactions_per_day",
        },
        policy=policy,
        publication_lag_ms=86_400_000,
    )
    assert lesson_payload["historical_only"] is True
    assert lesson_payload["live_stream_used"] is False
    assert lesson_payload["source_errors"] == {}
    assert set(lesson_payload["source_reports"]) == {"coinmetrics_community"}
    assert len(lesson_payload["observations"]) >= 2 * 28

    brain = run_lessons_21_to_24(
        {"lesson_23_payload": lesson_payload}, observed_at_ms=window.observed_at_ms,
    )
    lesson23 = brain["lessons"]["23"]
    assert lesson23["status"] == "available"
    assert lesson23["metric_period_alignment_valid"] is True
    assert lesson23["source_ids"] == ["coinmetrics_community"]
    assert lesson23["asset_id"] == "eth"
    assert lesson23["chain_id"] == "ethereum"
    assert lesson23["score"] is None  # no validated market-score mapping
