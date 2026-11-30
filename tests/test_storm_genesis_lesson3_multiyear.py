"""Three-year chronological historical risk robustness audit for Lesson 3.

Uses only fixed Binance Spot daily archives verified by their official SHA-256 files.
This is not a strategy backtest or a predictive-performance claim.
"""
import calendar
import csv
import math
import os
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_foundation import analyze_return_risk

DAY_MS = 86_400_000
MONTHS = [(year, month) for year in (2022, 2023, 2024) for month in range(1, 13)]


def _load_three_year_history(symbol):
    bars = []
    for year, month in MONTHS:
        key = f"STORM_GENESIS_{symbol}_{year}_{month:02d}_ZIP"
        archive_path = os.environ.get(key)
        if not archive_path:
            pytest.skip(f"verified multi-year historical archive supplied by CI: {key}")
        archive = Path(archive_path)
        assert archive.is_file(), f"missing archive: {archive}"
        with zipfile.ZipFile(archive) as bundle:
            csv_names = [name for name in bundle.namelist() if name.lower().endswith(".csv")]
            assert len(csv_names) == 1
            with bundle.open(csv_names[0]) as raw:
                rows = list(csv.reader(line.decode("utf-8") for line in raw))
        expected_rows = calendar.monthrange(year, month)[1]
        assert len(rows) == expected_rows, f"{year}-{month:02d}"
        for row in rows:
            assert len(row) == 12
            bars.append({
                "open_time_ms": int(row[0]),
                "close_observation_time_ms": int(row[6]) + 1,  # inclusive -> exclusive.
                "close": float(row[4]),
            })

    bars.sort(key=lambda item: item["open_time_ms"])
    assert len(bars) == 1096  # 2024 is a leap year.
    assert all(
        current["open_time_ms"] - previous["open_time_ms"] == DAY_MS
        for previous, current in zip(bars, bars[1:])
    )
    assert len({bar["open_time_ms"] for bar in bars}) == len(bars)
    assert all(
        bar["close_observation_time_ms"] == bar["open_time_ms"] + DAY_MS
        for bar in bars
    )
    return bars


@pytest.mark.parametrize("symbol", ["BTCUSDT", "ETHUSDT"])
def test_lesson_3_three_year_expanding_walk_forward_has_no_future_data_leakage(symbol):
    bars = _load_three_year_history(symbol)
    closes = [bar["close"] for bar in bars]
    stamps = [bar["close_observation_time_ms"] for bar in bars]

    # Each fold uses an expanding past-only training set and a disjoint
    # 90-return forward observation window. No holdout value enters risk inputs.
    fold_train_ends = [365, 545, 725, 905]
    summaries = []
    for fold_index, train_end in enumerate(fold_train_ends, start=1):
        train_closes = closes[:train_end]
        train_stamps = stamps[:train_end]
        cutoff = train_stamps[-1]
        risk = analyze_return_risk(
            train_closes,
            timestamps_ms=train_stamps,
            expected_interval_ms=DAY_MS,
            observed_at_ms=cutoff,
            confidence=0.95,
            min_returns=100,
        )
        assert risk["status"] == "available", f"fold {fold_index}: {risk}"
        assert risk["sample_size"] == train_end - 1
        assert risk["expected_interval_ms"] == DAY_MS
        assert risk["first_timestamp_ms"] == train_stamps[0]
        assert risk["last_timestamp_ms"] == train_stamps[-1]
        assert risk["last_timestamp_ms"] < stamps[train_end]
        assert risk["observation_time_ms"] == cutoff
        assert risk["timestamp_order_verified"] is True
        assert risk["timestamp_spacing_verified"] is True
        assert risk["point_in_time_verified"] is True
        assert risk["timestamp_semantics"] == "price_observation_time_ms"
        assert risk["last_timestamp_ms"] == risk["observation_time_ms"] == cutoff
        assert risk["numeric_warnings"] == []
        assert risk["score"] is None
        assert risk["trade_instruction"] is None

        holdout = closes[train_end - 1:train_end + 90]
        holdout_returns = [
            holdout[index] / holdout[index - 1] - 1.0
            for index in range(1, len(holdout))
        ]
        assert len(holdout_returns) == 90
        assert all(math.isfinite(value) for value in holdout_returns)
        summaries.append({
            "fold": fold_index,
            "training_candles": train_end,
            "training_returns": risk["sample_size"],
            "holdout_returns": len(holdout_returns),
            "cutoff_ms": cutoff,
            "holdout_mean": math.fsum(holdout_returns) / len(holdout_returns),
        })

    assert len(summaries) == 4
    assert all(
        summaries[index]["cutoff_ms"] < summaries[index + 1]["cutoff_ms"]
        for index in range(len(summaries) - 1)
    )
    assert [item["training_candles"] for item in summaries] == fold_train_ends


@pytest.mark.parametrize("symbol", ["BTCUSDT", "ETHUSDT"])
def test_lesson_3_three_year_fold_risk_is_invariant_to_future_archive_mutation(symbol):
    bars = _load_three_year_history(symbol)
    cutoff_index = 545
    prefix = bars[:cutoff_index]
    future = bars[cutoff_index:]

    def risk_from_prefix():
        return analyze_return_risk(
            [item["close"] for item in prefix],
            timestamps_ms=[item["close_observation_time_ms"] for item in prefix],
            expected_interval_ms=DAY_MS,
            observed_at_ms=prefix[-1]["close_observation_time_ms"],
            confidence=0.95,
            min_returns=100,
        )

    before = risk_from_prefix()
    for item in future:
        item["close"] *= 1.37
    after = risk_from_prefix()

    for key in (
        "status", "sample_size", "cumulative_return", "mean_return",
        "volatility_sample", "downside_deviation", "max_drawdown",
        "historical_var_loss", "historical_cvar_loss", "cvar_tail_mass",
        "first_timestamp_ms", "last_timestamp_ms", "observation_time_ms",
    ):
        assert after[key] == before[key], key
    assert after["score"] is None
    assert after["trade_instruction"] is None
