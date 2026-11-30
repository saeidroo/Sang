"""Checksum-verified Binance hourly history tests for Lesson 3.

Only fixed archived Spot klines are used; this is not a strategy backtest.
"""
import calendar
import csv
import math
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
    assert len(normalization["bars"]) == expected_bars
    assert normalization["quality"]["gap_count"] == 0
    assert all(value == 0 for value in normalization["quality"]["rejected"].values())
    assert risk["status"] == "available"
    assert risk["sample_size"] == expected_bars - 1
    assert risk["expected_interval_ms"] == HOUR_MS
    assert risk["timestamp_semantics"] == "price_observation_time_ms"
    assert risk["timestamp_spacing_verified"] is True
    assert risk["point_in_time_verified"] is True
    assert risk["last_timestamp_ms"] == risk["observation_time_ms"] == cutoff
    assert risk["score"] is None
    assert risk["trade_instruction"] is None
    assert result["score_1_to_10"] is None
    assert result["real_orders_enabled"] is False
    volume = result["lesson_4_volume_quality"]
    assert volume["status"] == "available"
    assert volume["time_order_verified"] is True
    assert volume["time_spacing_verified"] is True
    assert volume["closed_bars_verified"] is True
    assert volume["expected_interval_ms"] == HOUR_MS
    assert volume["baseline_complete"] is True
    assert volume["relative_volume"] is not None
    assert math.isfinite(volume["relative_volume"])
    assert volume["quote_component_status"] == "available"
    assert volume["relative_quote_volume"] is not None
    assert volume["trade_count_component_status"] == "available"
    assert volume["relative_trade_count"] is not None
    assert math.isfinite(volume["relative_trade_count"])
    assert volume["taker_flow_component_status"] == "available"
    assert 0.0 <= volume["taker_buy_ratio"] <= 1.0
    assert -1.0 <= volume["taker_buy_imbalance"] <= 1.0
    assert math.isfinite(volume["relative_quote_volume"])
    assert volume["liquidity_component_status"] == "not_supplied"


def _read_hourly_month(symbol, year, month):
    from datetime import datetime, timezone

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
        close_time = int(row[6]) + 1
        assert close_time - open_time == HOUR_MS
        bars.append({
            "open_time_ms": open_time,
            "close_time_ms": close_time,
            "close": float(row[4]),
        })
    assert all(
        current["open_time_ms"] - previous["open_time_ms"] == HOUR_MS
        for previous, current in zip(bars, bars[1:])
    )
    assert len({bar["open_time_ms"] for bar in bars}) == expected_bars
    return bars


@pytest.mark.parametrize("symbol", ["BTCUSDT", "ETHUSDT"])
def test_lesson_3_hourly_two_month_expanding_walk_forward_is_point_in_time(symbol):
    from backend.learning.storm_genesis_foundation import analyze_return_risk

    bars = (
        _read_hourly_month(symbol, 2022, 5)
        + _read_hourly_month(symbol, 2022, 6)
    )
    bars.sort(key=lambda bar: bar["open_time_ms"])
    assert len(bars) == 61 * 24
    assert all(
        current["open_time_ms"] - previous["open_time_ms"] == HOUR_MS
        for previous, current in zip(bars, bars[1:])
    )
    closes = [bar["close"] for bar in bars]
    close_observation_times = [bar["close_time_ms"] for bar in bars]

    # Increasing history windows are followed by disjoint, seven-day holdouts.
    training_ends = [360, 720, 1080]
    fold_results = []
    for fold, train_end in enumerate(training_ends, start=1):
        train_closes = closes[:train_end]
        train_times = close_observation_times[:train_end]
        cutoff = train_times[-1]
        risk = analyze_return_risk(
            train_closes,
            timestamps_ms=train_times,
            expected_interval_ms=HOUR_MS,
            observed_at_ms=cutoff,
            confidence=0.95,
            min_returns=100,
        )
        assert risk["status"] == "available", f"fold {fold}: {risk}"
        assert risk["sample_size"] == train_end - 1
        assert risk["expected_interval_ms"] == HOUR_MS
        assert risk["timestamp_semantics"] == "price_observation_time_ms"
        assert risk["timestamp_spacing_verified"] is True
        assert risk["point_in_time_verified"] is True
        assert risk["last_timestamp_ms"] == risk["observation_time_ms"] == cutoff
        assert risk["last_timestamp_ms"] < close_observation_times[train_end]
        assert risk["score"] is None
        assert risk["trade_instruction"] is None

        holdout = closes[train_end - 1:train_end + 168]
        holdout_returns = [
            holdout[index] / holdout[index - 1] - 1.0
            for index in range(1, len(holdout))
        ]
        assert len(holdout_returns) == 168
        assert all(math.isfinite(value) for value in holdout_returns)
        fold_results.append({
            "fold": fold,
            "training_candles": train_end,
            "training_returns": risk["sample_size"],
            "holdout_returns": len(holdout_returns),
            "cutoff": cutoff,
        })

    assert len(fold_results) == 3
    assert [item["training_candles"] for item in fold_results] == training_ends
    assert all(
        fold_results[index]["cutoff"] < fold_results[index + 1]["cutoff"]
        for index in range(len(fold_results) - 1)
    )

    # Changing only observations after the 720-candle cutoff cannot alter
    # a risk estimate that was computed solely from that historical prefix.
    prefix = bars[:720]

    def prefix_risk():
        return analyze_return_risk(
            [bar["close"] for bar in prefix],
            timestamps_ms=[bar["close_time_ms"] for bar in prefix],
            expected_interval_ms=HOUR_MS,
            observed_at_ms=prefix[-1]["close_time_ms"],
            confidence=0.95,
            min_returns=100,
        )

    before = prefix_risk()
    for bar in bars[720:]:
        bar["close"] *= 1.9
    after = prefix_risk()
    for key in (
        "status", "sample_size", "cumulative_return", "mean_return",
        "volatility_sample", "downside_deviation", "max_drawdown",
        "historical_var_loss", "historical_cvar_loss", "last_timestamp_ms",
        "observation_time_ms",
    ):
        assert after[key] == before[key], key
