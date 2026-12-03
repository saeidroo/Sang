"""Checksum-verified historical Binance USD-M bookDepth replay for Lesson 13.

Only the archived 2024-03-01 BTCUSDT file is used. No live market endpoints
or fabricated spread values are involved.
"""
import csv
import hashlib
import os
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_advanced import analyze_binance_bookdepth_depth_stress

DAY_MS = 86_400_000


def _load_archive_rows():
    archive_path = os.environ.get("STORM_GENESIS_BTCUSDT_BOOKDEPTH_2024_03_01_ZIP")
    available_raw = os.environ.get("STORM_GENESIS_BOOKDEPTH_AVAILABLE_AT_MS")
    if not archive_path or not available_raw:
        pytest.skip("checksum-verified Binance bookDepth archive and publication metadata are supplied by CI")
    archive = Path(archive_path)
    assert archive.is_file() and archive.stat().st_size > 0
    available_at_ms = int(available_raw)
    with zipfile.ZipFile(archive) as bundle:
        names = [name for name in bundle.namelist() if name.lower().endswith(".csv")]
        assert len(names) == 1
        with bundle.open(names[0]) as raw:
            rows = list(csv.DictReader(line.decode("utf-8") for line in raw))
    assert rows
    assert {"timestamp", "percentage", "depth", "notional"}.issubset(rows[0])
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    return rows, available_at_ms, digest


def test_lesson13_replays_checksum_verified_binance_bookdepth_archive_point_in_time():
    rows, available_at_ms, digest = _load_archive_rows()
    # The archive Last-Modified is used as conservative availability metadata.
    # Evaluate only after the file was published, never at a market timestamp
    # earlier than the archive could have been retrieved.
    observed_at_ms = available_at_ms + 60_000
    source_id = (
        "binance-vision:futures/um/daily/bookDepth/BTCUSDT/"
        f"BTCUSDT-bookDepth-2024-03-01.zip#sha256={digest}"
    )
    out = analyze_binance_bookdepth_depth_stress(
        rows,
        observed_at_ms=observed_at_ms,
        instrument_id="BTCUSDT",
        quote_currency="USDT",
        source_id=source_id,
        archive_available_at_ms=available_at_ms,
        band_pct=1.0,
        baseline_window=120,
        min_baseline_samples=30,
        persistence_count=3,
        depth_ratio_max=0.60,
        max_age_ms=3*DAY_MS,
        max_gap_ms=120_000,
    )
    assert out["status"] == "available", out
    assert out["depth_snapshot_count"] >= 2800
    assert out["evaluation_count"] > 0
    assert out["source_id"] == source_id
    assert out["archive_available_at_ms"] <= observed_at_ms
    assert out["rejected"] == {
        "malformed": 0, "invalid": 0, "future": 0, "stale": 0,
        "missing_band_pair": 0, "duplicate_band": 0, "sequence_gaps": 0,
    }
    assert out["band_pct"] == 1.0
    assert out["band_semantics"] == (
        "Binance percentage-band depth/notional; not raw L2 price levels"
    )
    assert out["spread_bps"] is None
    assert out["spread_status"] == "not_present_in_binance_bookdepth_archive"
    assert out["combined_spread_depth_stress"] == "unknown"
    assert out["score"] is None
    assert out["directional_vote"] is False


def test_lesson13_bookdepth_archive_is_unavailable_before_its_publication_time():
    rows, available_at_ms, digest = _load_archive_rows()
    out = analyze_binance_bookdepth_depth_stress(
        rows,
        observed_at_ms=available_at_ms-1,
        instrument_id="BTCUSDT",
        quote_currency="USDT",
        source_id=f"binance-vision:BTCUSDT:bookDepth#sha256={digest}",
        archive_available_at_ms=available_at_ms,
        max_age_ms=3*DAY_MS,
    )
    assert out["status"] == "invalid_request"
    assert out["score"] is None
    assert out["spread_bps"] is None
