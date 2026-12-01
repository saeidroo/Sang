"""Checksum-verified Binance Spot daily archive replay for Genesis Lesson 27.

The test derives returns from actual archived closes; it does not fabricate
observations or evaluate trading profitability.
"""
from __future__ import annotations

import calendar
import csv
import math
import os
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_market_dynamics import analyze_volatility_clustering

DAY_MS = 86_400_000
MONTHS = [(year, month) for year in (2022, 2023, 2024)
          for month in range(1, 13)]


def _load_archived_returns(symbol: str):
    closes = []
    for year, month in MONTHS:
        prefix = f"STORM_GENESIS_{symbol}_{year}_{month:02d}"
        archive_path = os.environ.get(prefix + "_ZIP")
        available_raw = os.environ.get(prefix + "_AVAILABLE_AT_MS")
        if not archive_path or not available_raw:
            pytest.skip(f"checksum-verified Binance archive missing: {prefix}")
        archive = Path(archive_path)
        assert archive.is_file(), f"missing archive: {archive}"
        archive_available = int(available_raw)
        with zipfile.ZipFile(archive) as bundle:
            csv_names = [name for name in bundle.namelist()
                         if name.lower().endswith(".csv")]
            assert len(csv_names) == 1
            with bundle.open(csv_names[0]) as raw:
                rows = list(csv.reader(line.decode("utf-8") for line in raw))
        expected = calendar.monthrange(year, month)[1]
        assert len(rows) == expected, f"{symbol} {year}-{month:02d}"
        for row in rows:
            assert len(row) == 12
            opened = int(row[0])
            closed = int(row[6]) + 1  # Binance Spot close timestamp is inclusive.
            close = float(row[4])
            assert closed - opened == DAY_MS
            assert math.isfinite(close) and close > 0
            assert archive_available >= closed
            closes.append({
                "close_time_ms": closed,
                "available_at_ms": archive_available,
                "close": close,
            })

    closes.sort(key=lambda item: item["close_time_ms"])
    assert len(closes) == 1_096
    assert len({row["close_time_ms"] for row in closes}) == len(closes)
    assert all(
        b["close_time_ms"] - a["close_time_ms"] == DAY_MS
        for a, b in zip(closes, closes[1:])
    )
    returns = []
    for previous, current in zip(closes, closes[1:]):
        returns.append({
            "close_time_ms": current["close_time_ms"],
            "available_at_ms": max(
                previous["available_at_ms"], current["available_at_ms"]
            ),
            "return_pct": (current["close"] / previous["close"] - 1.0) * 100.0,
            "source_id": "binance-vision-spot-daily-klines",
            "instrument_id": symbol,
            "evidence_id": (
                f"binance-vision:{symbol}:1d:{current['close_time_ms']}"
            ),
        })
    return returns


@pytest.mark.parametrize("symbol", ["BTCUSDT", "ETHUSDT"])
def test_lesson27_real_three_year_binance_daily_returns_are_point_in_time(symbol):
    rows = _load_archived_returns(symbol)
    observed_at = max(row["available_at_ms"] for row in rows)
    policy = {
        "source_id": "binance-vision-spot-daily-klines",
        "instrument_id": symbol,
        "interval_ms": DAY_MS,
        "min_samples": 200,
        "max_age_ms": 5 * 365 * DAY_MS,
        "high_persistence_threshold": 0.10,
    }
    result = analyze_volatility_clustering(
        rows, observed_at_ms=observed_at, policy=policy
    )

    assert result["status"] == "available", result
    print("LESSON27_REAL_ARCHIVE_RESULT", {
        "symbol": symbol,
        "sample_count": result["sample_count"],
        "lag1_abs_return_correlation": result["lag1_abs_return_correlation"],
        "volatility_persistence_state": result["volatility_persistence_state"],
        "high_volatility_risk_flag": result["high_volatility_risk_flag"],
        "row_identity_verified": result["row_identity_verified"],
    }, flush=True)
    assert result["lesson"] == 27
    assert result["sample_count"] == 1_095
    assert result["source_id"] == policy["source_id"]
    assert result["instrument_id"] == symbol
    assert result["row_identity_verified"] is True
    assert result["available_at_ms"] <= observed_at
    assert len(result["evidence_ids"]) == result["sample_count"]
    assert result["volatility_persistence_state"] in {
        "high_volatility_clustering", "low_or_mixed_persistence", "not_measurable"
    }
    correlation = result["lag1_abs_return_correlation"]
    assert correlation is None or (
        math.isfinite(correlation) and -1.0 <= correlation <= 1.0
    )
    assert result["stance"] == "neutral"
    assert result["directional_interpretation"] is False
    assert result["risk_context_only"] is True
    assert result["forecast_generated"] is False
    assert result["score"] is None
    assert result["read_only"] is True
    assert result["real_orders_enabled"] is False

    # A historical prefix must remain evaluable without access to later bars.
    cutoff = int(len(rows) * 0.70)
    prefix = rows[:cutoff]
    prefix_observed_at = max(row["available_at_ms"] for row in prefix)
    prefix_result = analyze_volatility_clustering(
        prefix, observed_at_ms=prefix_observed_at, policy=policy
    )
    assert prefix_result["status"] == "available", prefix_result
    assert prefix_result["sample_count"] == len(prefix)
    assert prefix_result["evidence_ids"] == [
        row["evidence_id"] for row in prefix
    ]
