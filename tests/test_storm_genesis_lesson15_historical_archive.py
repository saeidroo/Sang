"""Replay official Binance USD-M 1m klines through the Lesson 15 data-integrity gate."""
from __future__ import annotations

import csv
import os
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_advanced import analyze_data_integrity


ARCHIVE_ENV = "STORM_GENESIS_L15_ARCHIVE"


def _read_um_klines(path: Path) -> list[dict]:
    bars = []
    with zipfile.ZipFile(path) as archive:
        csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(csv_names) != 1:
            raise AssertionError(f"expected exactly one CSV in archive, found {len(csv_names)}")
        with archive.open(csv_names[0]) as raw:
            import io
            stream = io.TextIOWrapper(raw, encoding="utf-8", newline="")
            for row in csv.reader(stream):
                if not row or len(row) < 11:
                    continue
                try:
                    open_time = int(row[0])
                    close_time_inclusive = int(row[6])
                except (TypeError, ValueError):
                    # USD-M archive may contain a header row.
                    continue
                bars.append({
                    "open_time_ms": open_time,
                    "close_time_ms": close_time_inclusive,
                    "open": row[1],
                    "high": row[2],
                    "low": row[3],
                    "close": row[4],
                    "volume": row[5],
                    "quote_volume": row[7],
                    "trade_count": row[8],
                    "taker_buy_base_volume": row[9],
                })
    return bars


def test_lesson15_replays_checksum_verified_binance_um_btcusdt_day():
    raw_path = os.environ.get(ARCHIVE_ENV)
    if not raw_path:
        pytest.skip(f"{ARCHIVE_ENV} is not configured")
    archive_path = Path(raw_path)
    assert archive_path.is_file() and archive_path.stat().st_size > 0

    bars = _read_um_klines(archive_path)
    assert len(bars) == 1440, "expected a complete 24-hour 1m BTCUSDT archive"
    observed_at_ms = max(int(row["close_time_ms"]) + 1 for row in bars)

    out = analyze_data_integrity(
        bars,
        observed_at_ms=observed_at_ms,
        expected_interval_ms=60_000,
        close_time_semantics="inclusive",
        target_interval_ms=300_000,
        source_id="binance-vision-usdm-daily-archive",
        instrument_id="BTCUSDT",
    )

    assert out["status"] == "available"
    assert out["normalization_gate"] == "pass"
    assert out["resampling_status"] == "available"
    assert out["resampling_gate"] == "pass"
    assert out["evidence_gate"] == "pass"
    assert out["coverage"]["input_count"] == 1440
    assert out["coverage"]["accepted_count"] == 1440
    assert out["coverage"]["gap_count"] == 0
    assert out["coverage"]["no_synthetic_fill"] is True
    assert out["synthetic_bars_created"] is False
    assert out["provider_authenticity_verified"] is False
    assert out["provenance_status"] == "caller_declared_not_independently_authenticated"
    assert len(out["resampling"]["bars"]) == 288
    assert out["resampling"]["quality"]["incomplete_buckets_dropped"] == 0
    assert out["score"] is None
