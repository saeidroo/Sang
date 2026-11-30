"""Checksum-verified Binance hourly history tests for Lesson 3.

Only fixed archived Spot klines are used; this is not a strategy backtest.
"""
import calendar
import csv
import os
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_foundation import run_foundation

HOUR_MS = 3_600_000
CASES = [
    (symbol, year, month)
    for symbol in ("BTCUSDT", "ETHUSDT")
    for year, month in ((2022, 6), (2024, 3))
]


@pytest.mark.parametrize(("symbol", "year", "month"), CASES)
def test_lesson_3_hourly_binance_archive_is_complete_and_point_in_time(symbol, year, month):
    env_key = f"STORM_GENESIS_{symbol}_1H_{year}_{month:02d}_ZIP"
    archive_path = os.environ.get(env_key)
    if not archive_path:
        pytest.skip(f"verified hourly Binance archive supplied by CI: {env_key}")
    archive = Path(archive_path)
    assert archive.is_file(), f"missing archive: {archive}"

    with zipfile.ZipFile(archive) as bundle:
        csv_names = [name for name in bundle.namelist() if name.lower().endswith(".csv")]
        assert len(csv_names) == 1
        with bundle.open(csv_names[0]) as raw:
            rows = list(csv.reader(line.decode("utf-8") for line in raw))

    expected_bars = calendar.monthrange(year, month)[1] * 24
    assert len(rows) == expected_bars
    bars = []
    for row in rows:
        assert len(row) == 12
        open_time = int(row[0])
        close_observation_time = int(row[6]) + 1  # Binance close timestamp is inclusive.
        assert close_observation_time - open_time == HOUR_MS
        bars.append({
            "open_time_ms": open_time,
            "close_time_ms": close_observation_time,
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
            "volume": float(row[5]),
            "quote_volume": float(row[7]),
            "trade_count": int(row[8]),
            "taker_buy_base_volume": float(row[9]),
        })

    assert all(
        current["open_time_ms"] - previous["open_time_ms"] == HOUR_MS
        for previous, current in zip(bars, bars[1:])
    )
    assert len({bar["open_time_ms"] for bar in bars}) == expected_bars
    cutoff = bars[-1]["close_time_ms"]

    result = run_foundation({
        "bars": bars,
        "observed_at_ms": cutoff,
        "interval_ms": HOUR_MS,
        "minimum_returns": 100,
    })
    normalization = result["normalization"]
    risk = result["lesson_3_returns_risk"]

    assert normalization["status"] == "available"
    assert normalization["candle_count"] == expected_bars
    assert normalization["quality"]["gap_count"] == 0
    assert all(value == 0 for value in normalization["quality"]["rejected"].values())
    assert risk["status"] == "available"
    assert risk["sample_size"] == expected_bars - 1
    assert risk["timestamp_semantics"] == "price_observation_time_ms"
    assert risk["timestamp_spacing_verified"] is True
    assert risk["point_in_time_verified"] is True
    assert risk["last_timestamp_ms"] == risk["observation_time_ms"] == cutoff
    assert risk["score"] is None
    assert risk["trade_instruction"] is None
    assert result["score_1_to_10"] is None
    assert result["real_orders_enabled"] is False
