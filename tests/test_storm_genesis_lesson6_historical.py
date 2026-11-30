"""Historical Binance archive tests for Storm Genesis Lesson 6.

The CI workflow downloads fixed monthly archives and verifies their official
SHA-256 sidecars before these tests read them. No live market feed is used.
"""
import calendar
import csv
import math
import os
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_context import analyze_volatility_regime

DAY_MS = 86_400_000
HOUR_MS = 3_600_000
FIFTEEN_MIN_MS = 15 * 60 * 1000

CASES = [
    (symbol, "1d", DAY_MS, [(2023, month) for month in range(1, 13)])
    for symbol in ("BTCUSDT", "ETHUSDT")
] + [
    (symbol, "1h", HOUR_MS, [(2022, 5), (2022, 6)])
    for symbol in ("BTCUSDT", "ETHUSDT")
] + [
    (symbol, "15m", FIFTEEN_MIN_MS, [(2022, 5), (2022, 6)])
    for symbol in ("BTCUSDT", "ETHUSDT")
]


def _archive_env_key(symbol, interval, year, month):
    if interval == "1d":
        return f"STORM_GENESIS_{symbol}_{year}_{month:02d}_ZIP"
    suffix = "1H" if interval == "1h" else "15M"
    return f"STORM_GENESIS_{symbol}_{suffix}_{year}_{month:02d}_ZIP"


def _load_archive_bars(symbol, interval, interval_ms, months):
    bars = []
    bars_per_day = 1 if interval == "1d" else (24 if interval == "1h" else 96)

    for year, month in months:
        key = _archive_env_key(symbol, interval, year, month)
        archive_path = os.environ.get(key)
        if not archive_path:
            pytest.skip(f"checksum-verified historical archive supplied by CI: {key}")
        archive = Path(archive_path)
        assert archive.is_file(), f"missing archive: {archive}"

        with zipfile.ZipFile(archive) as bundle:
            csv_names = [
                name for name in bundle.namelist()
                if name.lower().endswith(".csv")
            ]
            assert len(csv_names) == 1
            with bundle.open(csv_names[0]) as raw:
                rows = list(csv.reader(line.decode("utf-8") for line in raw))

        expected_count = calendar.monthrange(year, month)[1] * bars_per_day
        assert len(rows) == expected_count, f"{symbol} {interval} {year}-{month:02d}"
        for row in rows:
            assert len(row) == 12
            open_time = int(row[0])
            close_time = int(row[6]) + 1  # Binance archive close time is inclusive.
            assert close_time - open_time == interval_ms
            bars.append({
                "close_time_ms": close_time,
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "volume": float(row[5]),
            })

    bars.sort(key=lambda item: item["close_time_ms"])
    assert bars
    assert len({bar["close_time_ms"] for bar in bars}) == len(bars)
    assert all(
        current["close_time_ms"] - previous["close_time_ms"] == interval_ms
        for previous, current in zip(bars, bars[1:])
    )
    return bars


@pytest.mark.parametrize(("symbol", "interval", "interval_ms", "months"), CASES)
def test_lesson6_historical_volatility_is_point_in_time_and_interval_verified(
    symbol, interval, interval_ms, months
):
    bars = _load_archive_bars(symbol, interval, interval_ms, months)
    observed_at = bars[-1]["close_time_ms"]

    result = analyze_volatility_regime(
        bars,
        observed_at_ms=observed_at,
        expected_interval_ms=interval_ms,
    )

    assert result["status"] == "available", result
    assert result["lesson"] == 6
    assert result["sample_size"] == len(bars)
    assert result["quality"]["accepted_count"] == len(bars)
    assert result["quality"]["future_rows_excluded"] == 0
    assert result["quality"]["rejected"] == {
        "malformed": 0, "invalid_ohlc": 0, "invalid_volume": 0
    }
    assert result["quality"]["interval_spacing_verified"] is True
    assert result["quality"]["timestamps_strictly_increasing"] is True
    assert result["expected_interval_ms"] if "expected_interval_ms" in result else interval_ms
    assert result["atr"] is not None and math.isfinite(result["atr"])
    assert result["atr"] > 0
    assert result["atr_pct"] is not None and math.isfinite(result["atr_pct"])
    assert result["realized_volatility"] is not None
    assert math.isfinite(result["realized_volatility"])
    assert result["realized_volatility_annualized"] is False
    assert result["atr_method"] == "simple_moving_average_true_range"
    assert result["rolling_reference_count"] == 60
    assert result["regime"] in {"low", "normal", "high"}
    assert result["regime_q25"] <= result["regime_q75"]
    assert result["score"] is None
    assert result["directional_implication"] == "none"


def test_lesson6_future_archive_append_does_not_change_past_regime_evidence():
    bars = _load_archive_bars(
        "BTCUSDT", "1d", DAY_MS, [(2023, month) for month in range(1, 13)]
    )
    cutoff_index = int(len(bars) * 0.70)
    prefix = bars[:cutoff_index]
    cutoff_time = prefix[-1]["close_time_ms"]

    before = analyze_volatility_regime(
        prefix, observed_at_ms=cutoff_time, expected_interval_ms=DAY_MS
    )
    assert before["status"] == "available"

    appended_future = [dict(bar) for bar in bars]
    for bar in appended_future[cutoff_index:]:
        bar["high"] *= 1.4
        bar["low"] *= 0.7

    after = analyze_volatility_regime(
        appended_future, observed_at_ms=cutoff_time, expected_interval_ms=DAY_MS
    )
    assert after["status"] == "available"
    for key in (
        "sample_size", "atr", "atr_pct", "realized_volatility",
        "rolling_reference_count", "regime_q25", "regime_q75", "regime",
    ):
        assert after[key] == before[key], key
    assert after["quality"]["future_rows_excluded"] == len(bars) - cutoff_index
    assert after["score"] is None
    assert after["directional_implication"] == "none"
