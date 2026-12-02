import csv
import hashlib
import io
import os
import zipfile

import pytest

from backend.learning.storm_genesis_lessons_31_35 import analyze_auction_value


def _archive_case(zip_env: str, available_env: str, interval_ms: int):
    archive_path = os.environ.get(zip_env)
    available_raw = os.environ.get(available_env)
    if not archive_path or not available_raw:
        pytest.skip(f"historical archive not configured: {zip_env}")
    available_at = int(available_raw)
    with zipfile.ZipFile(archive_path) as archive:
        csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        assert len(csv_names) == 1, f"expected one CSV in {archive_path}"
        with archive.open(csv_names[0]) as raw:
            text = io.TextIOWrapper(raw, encoding="utf-8")
            rows = list(csv.reader(text))
    bars = []
    for row in rows:
        if len(row) < 7:
            continue
        open_time = int(row[0])
        raw_close_time = int(row[6])
        # Binance close_time is inclusive. Normalize to an end-exclusive boundary.
        close_exclusive = open_time + interval_ms
        assert raw_close_time < close_exclusive
        assert raw_close_time >= open_time
        bars.append({
            "open_time_ms": open_time,
            "close_time_ms": close_exclusive,
            "available_at_ms": max(raw_close_time + 1, available_at),
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
            "volume": float(row[5]),
            "source_id": "binance-vision-checksum-verified-archive",
            "instrument_id": "BTC-USDT",
            "evidence_id": f"binance:BTCUSDT:{interval_ms}:{open_time}",
        })
    assert bars
    digest = hashlib.sha256(open(archive_path, "rb").read()).hexdigest()
    observed_at = available_at + 1
    policy = {
        "source_id": "binance-vision-checksum-verified-archive",
        "instrument_id": "BTC-USDT",
        "interval_ms": interval_ms,
        "available_at_ms": available_at,
        "max_age_ms": 45 * 24 * 60 * 60 * 1000,
        "min_bars": 10,
        "candidate_side": "long",
        "min_vwap_deviation_pct": 0.25,
    }
    result = analyze_auction_value(bars, observed_at_ms=observed_at, policy=policy)
    assert result["status"] == "available", result
    assert result["bar_count"] == len(bars)
    assert result["session_vwap"] > 0
    assert result["volume_weighted_sigma"] >= 0
    assert result["available_at_ms"] == available_at
    assert result["score"] is None
    assert result["no_forecast"] is True
    assert result["source_snapshot_cryptographically_authenticated"] is False
    print("LESSON31_HISTORICAL_REPLAY", {
        "archive": os.path.basename(archive_path),
        "sha256": digest,
        "bars": len(bars),
        "interval_ms": interval_ms,
        "available_at_ms": available_at,
        "session_vwap": result["session_vwap"],
        "volume_weighted_sigma": result["volume_weighted_sigma"],
        "last_close": result["last_close"],
        "deviation_pct": result["vwap_deviation_pct"],
        "side_aligned_deviation_pct": result["side_aligned_deviation_pct"],
        "stance": result["stance"],
    })
    return {
        "archive": os.path.basename(archive_path),
        "sha256": digest,
        "bar_count": len(bars),
        "interval_ms": interval_ms,
        "available_at_ms": available_at,
        "session_vwap": result["session_vwap"],
        "last_close": result["last_close"],
        "deviation_pct": result["vwap_deviation_pct"],
        "stance": result["stance"],
    }


def test_lesson31_checksum_verified_binance_btcusdt_daily_archive():
    result = _archive_case(
        "STORM_GENESIS_L31_BTCUSDT_1D_ZIP",
        "STORM_GENESIS_L31_BTCUSDT_1D_AVAILABLE_AT_MS",
        86_400_000,
    )
    assert result["bar_count"] >= 28


def test_lesson31_checksum_verified_binance_btcusdt_hourly_archive():
    result = _archive_case(
        "STORM_GENESIS_L31_BTCUSDT_1H_ZIP",
        "STORM_GENESIS_L31_BTCUSDT_1H_AVAILABLE_AT_MS",
        3_600_000,
    )
    assert result["bar_count"] >= 600
