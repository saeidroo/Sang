"""Checksum-verified historical archive validation for Lesson 7 support/resistance.

The Foundation workflow supplies Binance Spot archives and verifies official
SHA-256 sidecars before pytest reads them. No live feed is used.
"""
import calendar
import csv
import os
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_context import build_support_resistance_zones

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


def _load_archived_bars(symbol, interval, interval_ms, months):
    bars = []
    bars_per_day = 1 if interval == "1d" else (24 if interval == "1h" else 96)
    for year, month in months:
        key = _archive_env_key(symbol, interval, year, month)
        archive_path = os.environ.get(key)
        if not archive_path:
            pytest.skip(f"checksum-verified archive supplied by CI: {key}")
        archive = Path(archive_path)
        assert archive.is_file(), f"missing archive: {archive}"
        with zipfile.ZipFile(archive) as bundle:
            names = [name for name in bundle.namelist() if name.lower().endswith(".csv")]
            assert len(names) == 1
            with bundle.open(names[0]) as raw:
                rows = list(csv.reader(line.decode("utf-8") for line in raw))
        expected_count = calendar.monthrange(year, month)[1] * bars_per_day
        assert len(rows) == expected_count, f"{symbol} {interval} {year}-{month:02d}"
        for row in rows:
            assert len(row) == 12
            open_time = int(row[0])
            close_time = int(row[6]) + 1
            assert close_time - open_time == interval_ms
            bars.append({
                "close_time_ms": close_time,
                "open": float(row[1]), "high": float(row[2]),
                "low": float(row[3]), "close": float(row[4]),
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
def test_lesson7_historical_zones_are_interval_verified_and_point_in_time(
    symbol, interval, interval_ms, months
):
    bars = _load_archived_bars(symbol, interval, interval_ms, months)
    observed_at = bars[-1]["close_time_ms"]
    result = build_support_resistance_zones(
        bars, observed_at_ms=observed_at, expected_interval_ms=interval_ms
    )
    assert result["status"] == "available", result
    assert result["lesson"] == 7
    assert result["pivot_count"] > 0
    assert result["quality"]["accepted_count"] == len(bars)
    assert result["quality"]["future_rows_excluded"] == 0
    assert result["quality"]["interval_spacing_verified"] is True
    assert result["quality"]["timestamps_strictly_increasing"] is True
    assert result["quality"]["expected_interval_ms"] == interval_ms
    assert result["stop_locations_observed"] is False
    assert result["score"] is None
    for zone in result["zones"]:
        assert zone["kind"] in {"support", "resistance"}
        assert 0 < zone["lower"] <= zone["mid"] <= zone["upper"]
        assert zone["touch_count"] == len(zone["pivot_times_ms"])
        assert zone["cluster_width_pct"] <= 0.003 + 1e-12
        assert zone["last_confirmed_at_ms"] <= observed_at


def test_lesson7_future_mutation_cannot_change_zones_at_past_cutoff():
    bars = _load_archived_bars(
        "BTCUSDT", "1d", DAY_MS, [(2023, month) for month in range(1, 13)]
    )
    cutoff = int(len(bars) * 0.70)
    prefix = bars[:cutoff]
    observed_at = prefix[-1]["close_time_ms"]
    before = build_support_resistance_zones(
        prefix, observed_at_ms=observed_at, expected_interval_ms=DAY_MS
    )
    assert before["status"] == "available"

    mutated = [dict(bar) for bar in bars]
    for bar in mutated[cutoff:]:
        bar["high"] *= 1.4
        bar["low"] *= 0.7
    after = build_support_resistance_zones(
        mutated, observed_at_ms=observed_at, expected_interval_ms=DAY_MS
    )
    assert after["status"] == "available"
    assert after["zones"] == before["zones"]
    assert after["pivot_count"] == before["pivot_count"]
    assert after["quality"]["future_rows_excluded"] == len(bars) - cutoff
    assert after["score"] is None
