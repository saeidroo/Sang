"""Point-in-time BTC/ETH daily volatility-clustering replay.

Reuses Foundation-workflow archives already verified against official Binance
SHA-256 sidecars. Returns are recomputed from adjacent daily closes and
evaluated using only observations available by that day's as-of timestamp.
"""
from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import zipfile
from pathlib import Path

from backend.learning.storm_genesis_market_dynamics import analyze_volatility_clustering

DAY_MS = 86_400_000
SOURCE_ID = "binance_vision:spot:daily_klines"
SYMBOLS = ("BTCUSDT", "ETHUSDT")
YEARS = (2022, 2023, 2024)
LOOKBACK_RETURNS = 60


def _archive_path(symbol: str, year: int, month: int) -> Path:
    key = f"STORM_GENESIS_{symbol}_{year}_{month:02d}_ZIP"
    raw = os.environ.get(key)
    assert raw, f"{key} must be set by the checksum-verifying Foundation workflow"
    return Path(raw)


def _read_month(symbol: str, year: int, month: int) -> list[dict]:
    path = _archive_path(symbol, year, month)
    checksum = Path(str(path)+".CHECKSUM")
    assert path.is_file() and path.stat().st_size > 0
    assert checksum.is_file(), f"missing official checksum sidecar: {checksum}"
    match = re.search(r"\b([0-9a-fA-F]{64})\b", checksum.read_text(encoding="ascii"))
    assert match, f"invalid official checksum sidecar: {checksum}"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == match.group(1).lower()

    bars = []
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        assert len(names) == 1
        with archive.open(names[0]) as raw:
            reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8", newline=""))
            for row in reader:
                if len(row) < 7:
                    continue
                try:
                    opened = int(row[0])
                    closed = int(row[6])+1
                    op, high, low, close = map(float, row[1:5])
                except (ValueError, TypeError):
                    continue
                if opened >= 100_000_000_000_000:
                    opened //= 1000
                    closed //= 1000
                assert closed-opened == DAY_MS
                assert opened % DAY_MS == 0
                assert min(op, high, low, close) > 0
                assert high >= max(op, low, close)
                assert low <= min(op, close, high)
                bars.append({
                    "evidence_id": f"binance-vision:{symbol}:1d:{opened}",
                    "open_time_ms": opened, "close_time_ms": closed,
                    # CSV has no per-row first-seen timestamp; close is a proxy.
                    "available_at_ms": closed,
                    "close": close,
                })
    bars.sort(key=lambda row: row["open_time_ms"])
    assert bars, f"empty daily archive: {path.name}"
    assert len({row["open_time_ms"] for row in bars}) == len(bars)
    return bars


def _load_symbol(symbol: str) -> dict[int, list[dict]]:
    years = {}
    for year in YEARS:
        bars = []
        for month in range(1, 13):
            bars.extend(_read_month(symbol, year, month))
        bars.sort(key=lambda row: row["open_time_ms"])
        expected = 366 if year == 2024 else 365
        assert len(bars) == expected, f"{symbol}/{year}: {len(bars)} daily bars"
        assert all(
            right["open_time_ms"]-left["open_time_ms"] == DAY_MS
            for left, right in zip(bars, bars[1:])
        ), f"daily candle gap in {symbol}/{year}"
        years[year] = bars
    assert years[2022][-1]["close_time_ms"] == years[2023][0]["open_time_ms"]
    assert years[2023][-1]["close_time_ms"] == years[2024][0]["open_time_ms"]
    return years


def _return_observations(symbol: str, all_bars: list[dict]) -> list[dict]:
    instrument = f"BINANCE:SPOT:{symbol}"
    output = []
    for previous, current in zip(all_bars, all_bars[1:]):
        output.append({
            "source_id": SOURCE_ID,
            "instrument_id": instrument,
            "evidence_id": current["evidence_id"],
            "previous_close_time_ms": previous["close_time_ms"],
            "close_time_ms": current["close_time_ms"],
            "available_at_ms": current["available_at_ms"],
            "previous_close_price": previous["close"],
            "close_price": current["close"],
        })
    return output


def test_real_btc_eth_daily_volatility_persistence_walk_forward_replay():
    total_windows = 0
    for symbol in SYMBOLS:
        years = _load_symbol(symbol)
        all_bars = years[2022]+years[2023]+years[2024]
        observations = _return_observations(symbol, all_bars)
        evaluated = 0
        per_state = {}
        for daily_bar in years[2024]:
            as_of = daily_bar["close_time_ms"]
            history = [
                row for row in observations
                if row["close_time_ms"] <= as_of
                and row["available_at_ms"] <= as_of
            ][-LOOKBACK_RETURNS:]
            assert len(history) == LOOKBACK_RETURNS
            result = analyze_volatility_clustering(
                history, observed_at_ms=as_of,
                policy={
                    "source_id": SOURCE_ID,
                    "instrument_id": f"BINANCE:SPOT:{symbol}",
                    "interval_ms": DAY_MS,
                    "min_samples": LOOKBACK_RETURNS,
                    "max_age_ms": 2*DAY_MS,
                    "as_of_ms": as_of,
                    "high_persistence_threshold": 0.25,
                    "max_abs_return_pct": 100.0,
                },
            )
            assert result["status"] == "available", (symbol, daily_bar, result)
            assert result["instrument_id"] == f"BINANCE:SPOT:{symbol}"
            assert result["sample_count"] == LOOKBACK_RETURNS
            assert result["paired_sample_count"] == LOOKBACK_RETURNS-1
            assert result["last_close_time_ms"] == as_of
            assert result["available_at_ms"] <= as_of
            assert result["stance"] == "unknown"
            assert result["risk_context_only"] is True
            assert result["directional_vote_created"] is False
            assert result["forecast_generated"] is False
            assert result["score"] is None
            assert -1.0 <= result["lag1_abs_return_correlation"] <= 1.0
            state = result["volatility_persistence_state"]
            per_state[state] = per_state.get(state, 0)+1
            evaluated += 1
        assert evaluated == 366
        total_windows += evaluated
        print({
            "symbol": symbol,
            "training_history_years_available": [2022, 2023],
            "held_out_replay_year": 2024,
            "oos_daily_windows": evaluated,
            "lookback_returns_per_window": LOOKBACK_RETURNS,
            "state_counts": per_state,
            "directional_forecasts": 0,
        })
    assert total_windows == 732
