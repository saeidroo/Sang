"""Chronological historical walk-forward integrity checks for Lesson 3.

This is a descriptive risk-input audit, not a trading strategy or predictive test.
All source candles are fixed Binance historical archive rows downloaded by CI.
"""
import csv
import math
import os
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_foundation import analyze_return_risk

DAY_MS = 86_400_000
MONTHS = [
    ("2024-01", 31),
    ("2024-02", 29),
    ("2024-03", 31),
    ("2024-04", 30),
    ("2024-05", 31),
    ("2024-06", 30),
]


def _load_archived_months():
    bars = []
    for month, expected_count in MONTHS:
        env_key = f"STORM_GENESIS_BTCUSDT_{month.replace('-', '_')}_ZIP"
        archive_path = os.environ.get(env_key)
        if not archive_path:
            pytest.skip(f"verified historical archive is supplied by CI: {env_key}")
        archive = Path(archive_path)
        assert archive.is_file(), f"missing historical archive: {archive}"
        with zipfile.ZipFile(archive) as bundle:
            csv_names = [name for name in bundle.namelist() if name.lower().endswith(".csv")]
            assert len(csv_names) == 1
            with bundle.open(csv_names[0]) as raw:
                rows = list(csv.reader(line.decode("utf-8") for line in raw))
        assert len(rows) == expected_count
        for row in rows:
            assert len(row) >= 12
            bars.append({
                "open_time_ms": int(row[0]),
                "close": float(row[4]),
                "close_observation_time_ms": int(row[6]) + 1,  # Binance close time is inclusive.
            })
    bars.sort(key=lambda bar: bar["open_time_ms"])
    assert len(bars) == 182
    assert all(
        current["open_time_ms"] - previous["open_time_ms"] == DAY_MS
        for previous, current in zip(bars, bars[1:])
    )
    return bars


def test_lesson_3_expanding_window_walk_forward_is_chronological_and_point_in_time():
    bars = _load_archived_months()
    closes = [bar["close"] for bar in bars]
    timestamps = [bar["close_observation_time_ms"] for bar in bars]

    # Four non-overlapping 30-day forward windows; each risk estimate sees only
    # the expanding historical prefix available before that window begins.
    fold_ends = [60, 90, 120, 150]
    fold_results = []
    for fold_number, train_end in enumerate(fold_ends, start=1):
        train_closes = closes[:train_end]
        train_timestamps = timestamps[:train_end]
        observation_cutoff = train_timestamps[-1]
        result = analyze_return_risk(
            train_closes,
            timestamps_ms=train_timestamps,
            expected_interval_ms=DAY_MS,
            observed_at_ms=observation_cutoff,
            confidence=0.95,
            min_returns=30,
        )
        assert result["status"] == "available", f"fold {fold_number}"
        assert result["sample_size"] == train_end - 1
        assert result["expected_interval_ms"] == DAY_MS
        assert result["last_timestamp_ms"] == train_timestamps[-1]
        assert result["timestamp_semantics"] == "price_observation_time_ms"
        assert result["observation_time_ms"] == observation_cutoff
        assert result["last_timestamp_ms"] < timestamps[train_end]
        assert result["point_in_time_verified"] is True
        assert result["timestamp_spacing_verified"] is True
        assert result["score"] is None
        assert result["trade_instruction"] is None

        # Forward outcomes are calculated only after the risk estimate and are
        # retained as descriptive observations, never fed back into that estimate.
        holdout_closes = closes[train_end - 1:train_end + 30]
        holdout_returns = [
            holdout_closes[i] / holdout_closes[i - 1] - 1.0
            for i in range(1, len(holdout_closes))
        ]
        assert len(holdout_returns) == 30
        assert all(math.isfinite(value) for value in holdout_returns)
        fold_results.append({
            "fold": fold_number,
            "train_observations": train_end,
            "train_returns": result["sample_size"],
            "holdout_returns": len(holdout_returns),
            "train_cutoff_ms": observation_cutoff,
            "holdout_mean_return": math.fsum(holdout_returns) / len(holdout_returns),
        })

    assert len(fold_results) == 4
    assert all(
        fold_results[i]["train_cutoff_ms"] < fold_results[i + 1]["train_cutoff_ms"]
        for i in range(len(fold_results) - 1)
    )


def test_lesson_3_walk_forward_prior_fold_is_independent_of_later_market_data():
    bars = _load_archived_months()
    cutoff = 90
    prefix = bars[:cutoff]
    future = bars[cutoff:]

    def evaluate_prefix():
        return analyze_return_risk(
            [bar["close"] for bar in prefix],
            timestamps_ms=[bar["close_observation_time_ms"] for bar in prefix],
            expected_interval_ms=DAY_MS,
            observed_at_ms=prefix[-1]["close_observation_time_ms"],
            confidence=0.95,
            min_returns=30,
        )

    original = evaluate_prefix()
    # Mutate only bars strictly after the historical cutoff. The first fold's
    # risk result is recomputed from its immutable prefix and must remain identical.
    for bar in future:
        bar["close"] = bar["close"] * 1.75
    repeated = evaluate_prefix()
    assert repeated["status"] == original["status"]
    assert repeated["sample_size"] == original["sample_size"]
    assert repeated["mean_return"] == original["mean_return"]
    assert repeated["historical_var_loss"] == original["historical_var_loss"]
    assert repeated["historical_cvar_loss"] == original["historical_cvar_loss"]
    assert repeated["last_timestamp_ms"] == original["last_timestamp_ms"]
    assert repeated["score"] is None
    assert repeated["trade_instruction"] is None
