"""Historical archive validation for Lesson 5 confirmed swings.

Only checksum-verified Binance Spot archive files supplied by the CI workflow
are used. These tests validate swing confirmation timing and prefix invariance;
they are not a trading-strategy or predictive-performance test.
"""
import calendar
import csv
import os
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_foundation import detect_swings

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
            pytest.skip(f"verified historical archive supplied by CI: {key}")
        archive = Path(archive_path)
        assert archive.is_file(), f"missing archive: {archive}"
        with zipfile.ZipFile(archive) as bundle:
            csv_names = [name for name in bundle.namelist() if name.lower().endswith(".csv")]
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
                "open_time_ms": open_time,
                "close_time_ms": close_time,
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "volume": float(row[5]),
            })

    bars.sort(key=lambda item: item["open_time_ms"])
    assert len(bars) > 10
    assert len({bar["open_time_ms"] for bar in bars}) == len(bars)
    assert all(
        current["open_time_ms"] - previous["open_time_ms"] == interval_ms
        for previous, current in zip(bars, bars[1:])
    )
    assert all(
        bar["close_time_ms"] - bar["open_time_ms"] == interval_ms
        for bar in bars
    )
    return bars


@pytest.mark.parametrize(("symbol", "interval", "interval_ms", "months"), CASES)
def test_lesson5_historical_swings_are_confirmed_and_prefix_invariant(
    symbol, interval, interval_ms, months
):
    bars = _load_archived_bars(symbol, interval, interval_ms, months)
    observation_time = bars[-1]["close_time_ms"]
    full = detect_swings(
        bars,
        expected_interval_ms=interval_ms,
        observed_at_ms=observation_time,
    )

    assert full["status"] == "available", full
    assert full["interval_integrity"] is True
    assert full["lookahead_safe"] is True
    assert full["expected_interval_ms"] == interval_ms
    assert full["bars_evaluated"] == len(bars)
    assert full["swings"], f"no confirmed swings in {symbol} {interval} archive"
    assert full["score"] is None

    for swing in full["swings"]:
        assert swing["confirmed_at_ms"] > swing["pivot_open_time_ms"]
        assert swing["confirmed_at_ms"] <= observation_time
        assert swing["confirmation_delay_bars"] == 2

    # A decision at the cutoff may only use a prefix ending at that cutoff.
    # Mutating every later candle must not alter any swing already confirmed
    # by the prefix end.
    cutoff_index = int(len(bars) * 0.70)
    prefix = bars[:cutoff_index]
    cutoff_time = prefix[-1]["close_time_ms"]
    prefix_result = detect_swings(
        prefix,
        expected_interval_ms=interval_ms,
        observed_at_ms=cutoff_time,
    )
    assert prefix_result["status"] == "available", prefix_result

    changed_future = [dict(bar) for bar in bars]
    for bar in changed_future[cutoff_index:]:
        bar["high"] = max(bar["high"], bar["open"], bar["close"]) * 1.35
        bar["low"] = min(bar["low"], bar["open"], bar["close"]) * 0.65

    changed_result = detect_swings(
        changed_future,
        expected_interval_ms=interval_ms,
        observed_at_ms=changed_future[-1]["close_time_ms"],
    )
    assert changed_result["status"] == "available", changed_result
    prefix_swings = [
        swing for swing in prefix_result["swings"]
        if swing["confirmed_at_ms"] <= cutoff_time
    ]
    future_mutated_confirmed_swings = [
        swing for swing in changed_result["swings"]
        if swing["confirmed_at_ms"] <= cutoff_time
    ]
    assert future_mutated_confirmed_swings == prefix_swings
