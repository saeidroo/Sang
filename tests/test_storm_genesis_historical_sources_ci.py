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
)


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
