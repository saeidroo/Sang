from __future__ import annotations

import csv
import hashlib
import io
import math
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from backend.learning.storm_genesis_consensus import run_full_genesis_evidence


BASE = "https://data.binance.vision/"
SYMBOLS = ("BTCUSDT", "ETHUSDT")
MONTHS = ("2026-07", "2026-08", "2026-09", "2026-10")
START_MS = int(datetime(2026, 8, 1, 23, 59, 59, 999000,
                        tzinfo=timezone.utc).timestamp() * 1000)
END_MS = int(datetime(2026, 10, 31, 23, 59, 59, 999000,
                      tzinfo=timezone.utc).timestamp() * 1000)


def _download_month(symbol: str, month: str):
    encoded = urllib.parse.quote(symbol, safe="")
    name = f"{encoded}-1d-{month}.zip"
    key = f"data/spot/monthly/klines/{encoded}/1d/{name}"
    url = BASE + key
    request = urllib.request.Request(
        url, headers={"User-Agent": "StormGenesis-Lesson11-Correlation/1.0"}
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        archive_bytes = response.read()
        last_modified = response.headers.get("Last-Modified")
    assert last_modified, (symbol, month, "missing Last-Modified")
    checksum_request = urllib.request.Request(
        url + ".CHECKSUM",
        headers={"User-Agent": "StormGenesis-Lesson11-Correlation/1.0"},
    )
    with urllib.request.urlopen(checksum_request, timeout=45) as response:
        checksum_text = response.read().decode("utf-8").strip()
    expected = checksum_text.split()[0].lower()
    actual = hashlib.sha256(archive_bytes).hexdigest()
    assert actual == expected, (symbol, month, expected, actual)

    modified = parsedate_to_datetime(last_modified)
    if modified.tzinfo is None:
        modified = modified.replace(tzinfo=timezone.utc)
    available_at_ms = int(modified.timestamp() * 1000)

    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        csv_names = [item for item in archive.namelist() if item.endswith(".csv")]
        assert len(csv_names) == 1, (symbol, month, archive.namelist())
        with archive.open(csv_names[0]) as raw:
            rows = list(csv.reader(io.TextIOWrapper(raw, encoding="utf-8")))
    closes = {}
    for row in rows:
        assert len(row) >= 7, (symbol, month, row)
        close = float(row[4])
        close_time_raw = int(row[6])
        # Binance Spot archive timestamps are microseconds from 2025 onward.
        assert close_time_raw >= 1_000_000_000_000_000
        stamp_ms = close_time_raw // 1000
        assert math.isfinite(close) and close > 0
        assert stamp_ms not in closes, (symbol, month, stamp_ms)
        closes[stamp_ms] = close
    assert closes, (symbol, month, "empty monthly archive")
    return closes, available_at_ms, actual


def _return_series(symbol: str):
    closes = {}
    availability = {}
    hashes = {}
    for month in MONTHS:
        month_closes, available_at, digest = _download_month(symbol, month)
        hashes[month] = digest
        for stamp, close in month_closes.items():
            assert stamp not in closes, (symbol, month, stamp)
            closes[stamp] = close
            availability[stamp] = available_at
    series = []
    for stamp in sorted(closes):
        if stamp < START_MS or stamp > END_MS:
            continue
        previous_stamp = stamp - 86_400_000
        if previous_stamp not in closes:
            continue
        available_at = max(availability[stamp], availability[previous_stamp])
        series.append({
            "timestamp_ms": stamp,
            "available_at_ms": available_at,
            "return_value": closes[stamp] / closes[previous_stamp] - 1.0,
        })
    assert len(series) >= 90, (symbol, len(series))
    return series, hashes


def test_real_binance_btc_eth_daily_returns_replay_through_genesis_lesson11():
    btc_returns, btc_hashes = _return_series("BTCUSDT")
    eth_returns, eth_hashes = _return_series("ETHUSDT")
    btc_by_time = {row["timestamp_ms"] for row in btc_returns}
    eth_by_time = {row["timestamp_ms"] for row in eth_returns}
    assert btc_by_time == eth_by_time
    observed = max(
        max(row["available_at_ms"] for row in btc_returns),
        max(row["available_at_ms"] for row in eth_returns),
    ) + 1

    out = run_full_genesis_evidence({
        "observed_at_ms": observed,
        "advanced_payload": {
            "asset_returns": eth_returns,
            "benchmark_returns": btc_returns,
            "correlation_metadata": {
                "asset": {
                    "timeframe_ms": 86_400_000,
                    "quote_currency": "USDT",
                    "return_unit": "simple_return",
                },
                "benchmark": {
                    "timeframe_ms": 86_400_000,
                    "quote_currency": "USDT",
                    "return_unit": "simple_return",
                },
            },
            "correlation_windows": (30, 60, 90),
            "correlation_min_samples": 20,
            "correlation_max_age_ms": 86_400_000,
        },
    })
    lesson = out["lesson_11_to_15"]["lessons"]["11"]
    report = {
        "source": "Binance Vision monthly Spot 1d archives",
        "symbols": list(SYMBOLS),
        "months": list(MONTHS),
        "btc_archive_sha256": btc_hashes,
        "eth_archive_sha256": eth_hashes,
        "sample_count": lesson.get("sample_count"),
        "timestamp_start_ms": lesson.get("timestamp_start_ms"),
        "timestamp_end_ms": lesson.get("timestamp_end_ms"),
        "correlation": lesson.get("correlation"),
        "beta": lesson.get("beta"),
        "rolling": lesson.get("rolling"),
        "missing_join_count": lesson.get("missing_join_count"),
        "status": lesson.get("status"),
    }
    print("REAL_BINANCE_BTC_ETH_CORRELATION", report, flush=True)

    assert lesson["status"] == "available", report
    assert lesson["sample_count"] >= 90
    assert lesson["missing_join_count"] == 0
    assert -1.0 <= lesson["correlation"] <= 1.0
    assert lesson["beta"] is not None and math.isfinite(lesson["beta"])
    assert lesson["rolling"]["90"]["status"] == "available"
    assert lesson["score"] is None
    assert lesson["causality_claimed"] is False
    assert lesson["independence_claimed"] is False
    assert out["status"] == "shadow_only"
    assert out["read_only"] is True
    assert out["real_orders_enabled"] is False
    assert out["affects_radar_membership"] is False
    assert out["affects_radar_order"] is False
    assert out["affects_radar_rank"] is False
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
