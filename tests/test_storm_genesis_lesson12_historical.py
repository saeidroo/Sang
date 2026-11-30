"""Point-in-time historical replay for Storm Genesis Lesson 12.

Uses only checksum-verified Binance Spot BTCUSDT/ETHUSDT daily archives
downloaded by storm-genesis-foundation-tests.yml. No live feed is used.
"""
import calendar
import csv
import math
import os
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_advanced import (
    analyze_market_correlation,
    synthesize_market_regime,
)
from backend.learning.storm_genesis_context import (
    analyze_market_breadth,
    analyze_volatility_regime,
)
from backend.learning.storm_genesis_foundation import detect_swings

DAY_MS = 86_400_000


def _load_daily_bars(symbol):
    bars = []
    for year, month in [(2023, item) for item in range(1, 13)]:
        key = f"STORM_GENESIS_{symbol}_2023_{month:02d}_ZIP"
        archive_path = os.environ.get(key)
        if not archive_path:
            pytest.skip(f"checksum-verified historical archive supplied by CI: {key}")
        archive = Path(archive_path)
        assert archive.is_file(), f"missing archive: {archive}"
        with zipfile.ZipFile(archive) as bundle:
            names = [name for name in bundle.namelist() if name.lower().endswith(".csv")]
            assert len(names) == 1
            with bundle.open(names[0]) as raw:
                rows = list(csv.reader(line.decode("utf-8") for line in raw))
        assert len(rows) == calendar.monthrange(year, month)[1]
        for row in rows:
            assert len(row) == 12
            open_time = int(row[0])
            close_time = int(row[6]) + 1  # Binance archive close timestamp is inclusive.
            assert close_time - open_time == DAY_MS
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
    assert len(bars) == 365
    assert len({row["open_time_ms"] for row in bars}) == len(bars)
    assert all(
        current["open_time_ms"] - previous["open_time_ms"] == DAY_MS
        for previous, current in zip(bars, bars[1:])
    )
    return bars


def _returns(bars):
    return [
        {
            "timestamp_ms": current["close_time_ms"],
            "available_at_ms": current["close_time_ms"],
            "return_value": math.log(current["close"] / previous["close"]),
        }
        for previous, current in zip(bars, bars[1:])
    ]


def _snapshot_breadth(btc_bars, eth_bars, snapshot_time):
    selected = []
    for symbol, bars in (("BTCUSDT", btc_bars), ("ETHUSDT", eth_bars)):
        assert bars[-1]["close_time_ms"] == snapshot_time
        pct = (bars[-1]["close"] / bars[-2]["close"] - 1.0) * 100.0
        selected.append({
            "symbol": symbol,
            "return_pct": pct,
            "timestamp_ms": snapshot_time,
            "available_at_ms": snapshot_time,
            "is_listed": True,
        })
    return analyze_market_breadth(
        selected,
        observed_at_ms=snapshot_time,
        btc_symbol="BTCUSDT",
        universe_metadata={
            "is_complete": True,
            "expected_member_count": 2,
            "snapshot_timestamp_ms": snapshot_time,
            "available_at_ms": snapshot_time,
            "universe_id": "binance-spot-btc-eth-2023-daily-validation",
            "source": "binance-public-monthly-archive",
        },
    )


def test_lesson12_historical_btc_eth_archive_replay_is_point_in_time_and_non_voting():
    btc = _load_daily_bars("BTCUSDT")
    eth = _load_daily_bars("ETHUSDT")
    assert btc[-1]["close_time_ms"] == eth[-1]["close_time_ms"]

    btc_returns = _returns(btc)
    eth_returns = _returns(eth)
    correlation_metadata = {
        "asset": {
            "timeframe_ms": DAY_MS,
            "quote_currency": "USDT",
            "return_unit": "log_return",
        },
        "benchmark": {
            "timeframe_ms": DAY_MS,
            "quote_currency": "USDT",
            "return_unit": "log_return",
        },
    }

    # Re-evaluate two historical cutoffs. No bar after each cutoff is passed
    # into any upstream lesson or into the synchronization function.
    cutoffs = (int(len(btc) * 0.70), len(btc))
    previous_result = None
    for cutoff in cutoffs:
        btc_prefix = btc[:cutoff]
        eth_prefix = eth[:cutoff]
        observed = btc_prefix[-1]["close_time_ms"]
        assert eth_prefix[-1]["close_time_ms"] == observed

        structure = detect_swings(
            btc_prefix,
            expected_interval_ms=DAY_MS,
            observed_at_ms=observed,
        )
        volatility = analyze_volatility_regime(
            btc_prefix,
            observed_at_ms=observed,
            expected_interval_ms=DAY_MS,
        )
        breadth = _snapshot_breadth(btc_prefix, eth_prefix, observed)
        correlation = analyze_market_correlation(
            _returns(eth_prefix),
            _returns(btc_prefix),
            observed_at_ms=observed,
            asset_metadata=correlation_metadata["asset"],
            benchmark_metadata=correlation_metadata["benchmark"],
            windows=(30, 90, 180),
            min_samples=30,
            max_age_ms=DAY_MS,
        )

        assert structure["status"] == "available", structure
        assert structure["lookahead_safe"] is True
        assert structure["interval_integrity"] is True
        assert volatility["status"] == "available", volatility
        assert breadth["status"] == "available", breadth
        assert breadth["universe_complete"] is True
        assert correlation["status"] == "available", correlation

        result = synthesize_market_regime(
            structure,
            volatility,
            breadth,
            observed_at_ms=observed,
            correlation_evidence=correlation,
            max_evidence_age_ms=DAY_MS,
        )
        assert result["status"] == "available", result
        assert result["market_regime"] in (
            "aligned_bullish", "aligned_bearish", "divergent",
            "fragmented", "unknown",
        )
        assert result["score"] is None
        assert result["directional_vote"] is False
        assert result["correlation_context_is_directional_vote"] is False
        assert result["component_coverage"] == {"available": 3, "required": 3}
        assert result["source_lessons"] == [5, 6, 10, 11]
        previous_result = result

    assert previous_result is not None
