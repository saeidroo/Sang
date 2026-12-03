import csv
import hashlib
import io
import os
import zipfile

import pytest

from backend.learning.storm_genesis_lessons_31_35 import analyze_downside_tail_risk


def test_lesson32_checksum_verified_binance_btcusdt_daily_returns():
    archive_path = os.environ.get("STORM_GENESIS_L32_BTCUSDT_1D_ZIP")
    available_raw = os.environ.get("STORM_GENESIS_L32_BTCUSDT_1D_AVAILABLE_AT_MS")
    if not archive_path or not available_raw:
        pytest.skip("historical Binance archive not configured")
    available_at = int(available_raw)
    with zipfile.ZipFile(archive_path) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        assert len(names) == 1
        with archive.open(names[0]) as raw:
            rows = list(csv.reader(io.TextIOWrapper(raw, encoding="utf-8")))
    candles = []
    for row in rows:
        if len(row) < 7:
            continue
        open_time = int(row[0])
        close_time = open_time + 86_400_000
        raw_close_time = int(row[6])
        assert raw_close_time + 1 == close_time
        close_price = float(row[4])
        assert close_price > 0
        candles.append((open_time, close_time, close_price))
    assert len(candles) >= 28
    assert len({item[0] for item in candles}) == len(candles)
    assert candles == sorted(candles, key=lambda item: item[0])
    for previous, current in zip(candles, candles[1:]):
        assert current[0] - previous[0] == 86_400_000
    observations = []
    for index in range(1, len(candles)):
        _, close_time, close = candles[index]
        previous_close = candles[index-1][2]
        assert close > 0 and previous_close > 0
        observations.append({
            "close_time_ms": close_time,
            "available_at_ms": max(close_time, available_at),
            "return_pct": (close / previous_close - 1.0) * 100.0,
            "source_id": "binance-vision-checksum-verified-archive",
            "instrument_id": "BTC-USDT",
            "evidence_id": f"binance:BTCUSDT:1d:return:{close_time}",
        })
    with open(archive_path, "rb") as archive_file:
        digest = hashlib.sha256(archive_file.read()).hexdigest()
    policy = {
        "source_id": "binance-vision-checksum-verified-archive",
        "instrument_id": "BTC-USDT",
        "available_at_ms": available_at,
        "max_age_ms": 45 * 86_400_000,
        "min_samples": 20,
        "confidence_level": 0.95,
        "max_expected_shortfall_pct": 5.0,
    }
    result = analyze_downside_tail_risk(
        observations, observed_at_ms=available_at + 1, policy=policy
    )
    assert result["status"] == "available", result
    assert result["sample_count"] == len(observations)
    assert result["historical_only"] is True
    assert result["forecast_generated"] is False
    assert result["risk_context_only"] is True
    assert result["directional_vote"] is False
    assert result["stance"] == "neutral"
    assert result["quantile_method"] == "empirical_nearest_rank_left_tail"
    assert result["evidence_identity_mode"] == "explicit"
    assert result["derived_evidence_id_count"] == 0
    assert result["score"] is None
    assert result["real_orders_enabled"] is False
    print("LESSON32_HISTORICAL_REPLAY", {
        "archive": os.path.basename(archive_path),
        "sha256": digest,
        "sample_count": result["sample_count"],
        "available_at_ms": available_at,
        "confidence_level": result["confidence_level"],
        "historical_var_pct": result["historical_var_pct"],
        "historical_expected_shortfall_pct": result["historical_expected_shortfall_pct"],
        "tail_observation_count": result["tail_observation_count"],
        "risk_state": result["risk_state"],
    })
