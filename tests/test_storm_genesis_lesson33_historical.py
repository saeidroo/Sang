import csv
import gzip
import hashlib
import io
import os
import zipfile
from datetime import datetime, timezone
from statistics import median

import pytest

from backend.learning.storm_genesis_lessons_31_35 import analyze_stablecoin_peg_integrity


def _timestamp_ms(value):
    raw = str(value).strip()
    try:
        numeric = float(raw)
        return int(numeric if numeric > 10**12 else numeric * 1000)
    except ValueError:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp() * 1000)


def _binance_hourly_medians(path):
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        assert len(names) == 1
        with archive.open(names[0]) as raw:
            rows = list(csv.reader(io.TextIOWrapper(raw, encoding="utf-8")))
    buckets = {}
    for row in rows:
        if len(row) < 6:
            continue
        try:
            price, timestamp = float(row[1]), int(row[5])
        except (TypeError, ValueError):
            continue
        if price > 0 and 1_709_251_200_000 <= timestamp < 1_709_337_600_000:
            buckets.setdefault(timestamp // 3_600_000, []).append(price)
    return {hour: median(values) for hour, values in buckets.items()}


def _bybit_hourly_medians(path):
    buckets = {}
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames and {"timestamp", "price"}.issubset(set(reader.fieldnames))
        for row in reader:
            try:
                timestamp = _timestamp_ms(row["timestamp"])
                price = float(row["price"])
            except (TypeError, ValueError, OverflowError):
                continue
            if price > 0 and 1_709_251_200_000 <= timestamp < 1_709_337_600_000:
                buckets.setdefault(timestamp // 3_600_000, []).append(price)
    return {hour: median(values) for hour, values in buckets.items()}


def test_lesson33_binance_bybit_historical_usdc_usdt_peg_replay():
    binance_path = os.environ.get("STORM_GENESIS_L33_BINANCE_ZIP")
    bybit_path = os.environ.get("STORM_GENESIS_L33_BYBIT_GZ")
    binance_available = os.environ.get("STORM_GENESIS_L33_BINANCE_AVAILABLE_AT_MS")
    bybit_available = os.environ.get("STORM_GENESIS_L33_BYBIT_AVAILABLE_AT_MS")
    if not all((binance_path, bybit_path, binance_available, bybit_available)):
        pytest.skip("historical Binance/Bybit USDCUSDT archives not configured")

    binance_available_ms = int(binance_available)
    bybit_available_ms = int(bybit_available)
    observed_at_ms = max(binance_available_ms, bybit_available_ms) + 1
    binance = _binance_hourly_medians(binance_path)
    bybit = _bybit_hourly_medians(bybit_path)
    assert len(binance) >= 12, f"insufficient Binance hourly coverage: {len(binance)}"
    assert len(bybit) >= 12, f"insufficient Bybit hourly coverage: {len(bybit)}"

    observations = []
    for venue, source, values, available in (
        ("binance-spot", "binance-vision-aggtrades", binance, binance_available_ms),
        ("bybit-spot", "bybit-public-spot-trades", bybit, bybit_available_ms),
    ):
        for hour, price in sorted(values.items()):
            snapshot = (hour + 1) * 3_600_000
            observations.append({
                "source_id": source,
                "venue_id": venue,
                "asset_id": "USDC",
                "quote_currency": "USDT",
                "snapshot_time_ms": snapshot,
                "available_at_ms": available,
                "price": price,
                "evidence_id": f"{source}:USDCUSDT:hour:{hour}",
            })

    policy = {
        "asset_id": "USDC",
        "peg_currency": "USDT",
        "target_price": 1.0,
        "max_deviation_bps": 100.0,
        "max_dispersion_bps": 100.0,
        "available_at_ms": observed_at_ms - 1,
        # The exchange archive Last-Modified timestamps bound availability;
        # the 48-hour window covers this historical replay, not live trading.
        "max_age_ms": 48 * 3_600_000,
        "min_sources": 2,
        "min_venues": 2,
    }
    result = analyze_stablecoin_peg_integrity(
        observations, observed_at_ms=observed_at_ms, policy=policy
    )
    assert result["status"] == "available", result
    assert result["asset_id"] == "USDC"
    assert result["peg_currency"] == "USDT"
    assert result["source_count"] == 2
    assert result["venue_count"] == 2
    assert result["distinct_source_id_count"] == 2
    assert result["source_independence"] == "not_verified"
    assert result["independence_cryptographically_verified"] is False
    assert result["evidence_identity_mode"] == "explicit"
    assert result["derived_evidence_id_count"] == 0
    assert result["risk_context_only"] is True
    assert result["directional_vote"] is False
    assert result["stance"] == "neutral"
    assert result["score"] is None
    assert result["real_orders_enabled"] is False

    digests = {}
    for label, path in (("binance", binance_path), ("bybit", bybit_path)):
        with open(path, "rb") as stream:
            digests[label] = hashlib.sha256(stream.read()).hexdigest()
    # Binance is verified against its publisher-provided CHECKSUM in CI.
    # Bybit has no companion checksum for this public daily file, so pin the
    # first independently retrieved archive digest to make future replays stable.
    assert digests["bybit"] == "aaaeb0312bac7bfc5e8a87ec04fcb68f7e960af2a6c92a2c64b6cd1191a77c65"
    print("LESSON33_HISTORICAL_REPLAY", {
        "date_utc": "2024-03-01",
        "symbol": "USDCUSDT",
        "binance_hour_buckets": len(binance),
        "bybit_hour_buckets": len(bybit),
        "observation_count": len(observations),
        "median_price": result["median_price"],
        "deviation_bps": result["deviation_bps"],
        "cross_source_dispersion_bps": result["cross_source_dispersion_bps"],
        "source_independence": result["source_independence"],
        "sha256": digests,
        "available_at_ms": observed_at_ms,
        "note": "retrospective archive replay; not live freshness or prediction validation",
    })
