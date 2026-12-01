"""Real BTCUSDT multi-timeframe replay for Genesis Lesson 21.

The archive rows are historical Binance Spot klines. Their close timestamp is
inclusive in the ZIP and is normalized to an exclusive boundary. The archive
does not provide original first-seen timestamps, so this test labels bar close
as an explicit availability proxy; it does not claim tick-level publication
latency or a profitable trading signal.
"""
from __future__ import annotations

import csv
import os
import zipfile
from pathlib import Path

from backend.learning.storm_genesis_historical_sources import (
    build_genesis_historical_payload,
    replay_genesis_historical_payload,
)
from backend.learning.storm_genesis_research import analyze_multi_timeframe_structure


OBSERVED_AT_MS = 1_711_929_600_000  # 2024-04-01 00:00:00 UTC
SYMBOL = "BTCUSDT"
INSTRUMENT = "BINANCE:BTCUSDT:SPOT"
TIMEFRAMES = {
    "15m": ("STORM_GENESIS_L21_BTCUSDT_15M_ZIP", 900_000),
    "1h": ("STORM_GENESIS_L21_BTCUSDT_1H_ZIP", 3_600_000),
    "4h": ("STORM_GENESIS_L21_BTCUSDT_4H_ZIP", 14_400_000),
}


def _timestamp_ms(value: str) -> int:
    stamp = int(value)
    return stamp // 1000 if stamp >= 100_000_000_000_000 else stamp


def _read_binance_zip(path: Path, interval_ms: int) -> list[dict]:
    assert path.is_file() and path.stat().st_size > 0, f"missing archive: {path}"
    with zipfile.ZipFile(path) as archive:
        csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        assert len(csv_names) == 1, f"expected one CSV in {path.name}"
        with archive.open(csv_names[0]) as stream:
            import io
            rows = csv.reader(io.TextIOWrapper(stream, encoding="utf-8", newline=""))
            bars = []
            for raw in rows:
                if len(raw) < 11:
                    continue
                try:
                    open_ms = _timestamp_ms(raw[0])
                    close_inclusive_ms = _timestamp_ms(raw[6])
                    op, high, low, close, volume = map(float, raw[1:6])
                except (TypeError, ValueError):
                    continue
                close_exclusive_ms = close_inclusive_ms + 1
                if close_exclusive_ms > OBSERVED_AT_MS:
                    continue
                assert close_exclusive_ms - open_ms == interval_ms
                bars.append({
                    "open_time_ms": open_ms,
                    "close_time_ms": close_exclusive_ms,
                    # Explicit historical simulation proxy, not first-seen proof.
                    "available_at_ms": close_exclusive_ms,
                    "open": op, "high": high, "low": low,
                    "close": close, "volume": volume,
                })
    bars.sort(key=lambda row: row["open_time_ms"])
    assert len(bars) >= 9
    assert len({row["open_time_ms"] for row in bars}) == len(bars)
    assert all(
        current["open_time_ms"] - previous["open_time_ms"] == interval_ms
        for previous, current in zip(bars, bars[1:])
    ), f"historical {interval_ms}ms series contains an interval gap"
    assert all(row["close_time_ms"] <= OBSERVED_AT_MS for row in bars)
    return bars


def _load_timeframes() -> list[dict]:
    frames = []
    for timeframe, (env_key, interval_ms) in TIMEFRAMES.items():
        archive_path = os.environ.get(env_key)
        assert archive_path, f"{env_key} must point to the checksum-verified archive"
        bars = _read_binance_zip(Path(archive_path), interval_ms)
        frames.append({
            "timeframe_id": timeframe,
            "instrument_id": INSTRUMENT,
            "quote_currency": "USDT",
            "venue_id": "binance",
            "instrument_type": "spot",
            "availability_semantics": "bar_close_time_proxy",
            "source_id": f"binance_vision:spot:{SYMBOL}:{timeframe}",
            "interval_ms": interval_ms,
            "observed_at_ms": OBSERVED_AT_MS,
            "available_at_ms": OBSERVED_AT_MS,
            "bars": bars,
        })
    return frames


def _policy() -> dict:
    return {
        "left_bars": 2,
        "right_bars": 2,
        "max_bar_age_ms": 8 * 60 * 60 * 1000,
        "min_timeframes": 3,
        "candidate_side": "long",
    }


def test_real_btcusdt_archive_runs_lesson21_and_reaches_genesis_consensus():
    frames = _load_timeframes()
    lesson = analyze_multi_timeframe_structure(
        frames, observed_at_ms=OBSERVED_AT_MS, policy=_policy()
    )
    assert lesson["status"] == "available"
    assert lesson["valid_timeframe_count"] == 3
    assert lesson["required_timeframe_count"] == 3
    assert lesson["lookahead_safe"] is True
    assert lesson["venue_id"] == "binance"
    assert lesson["instrument_type"] == "spot"
    assert set(lesson["source_ids"]) == {
        f"binance_vision:spot:{SYMBOL}:15m",
        f"binance_vision:spot:{SYMBOL}:1h",
        f"binance_vision:spot:{SYMBOL}:4h",
    }
    assert lesson["score"] is None
    for row in lesson["timeframes"]:
        assert row["status"] == "available"
        assert row["latest_close_time_ms"] <= OBSERVED_AT_MS
        assert row["confirmed_swing_high"]["confirmed_at_ms"] <= OBSERVED_AT_MS
        assert row["confirmed_swing_low"]["confirmed_at_ms"] <= OBSERVED_AT_MS

    # Use the existing historical payload builder and full Genesis runner;
    # Lesson 21 must reach the consensus registry without a second caller copy.
    primary = frames[0]
    research_payload = {
        "lesson_21_payload": {"timeframes": frames, "policy": _policy()}
    }
    payload = build_genesis_historical_payload(
        symbol=SYMBOL,
        instrument_id=INSTRUMENT,
        interval_ms=primary["interval_ms"],
        observed_at_ms=OBSERVED_AT_MS,
        bars=primary["bars"],
        source_id=primary["source_id"],
        close_time_semantics="exclusive",
        research_payload=research_payload,
    )
    output = replay_genesis_historical_payload(payload)
    connected = output["lesson_21_to_24"]["lessons"]["21"]
    registry_entry = output["consensus"]["lesson_statuses"]["21"]

    assert connected["status"] == "available"
    assert connected["evidence_ids"] == lesson["evidence_ids"]
    assert registry_entry["status"] == "available"
    assert registry_entry["time_valid"] is True
    assert registry_entry["source_identity_valid"] is True
    assert output["mode"] == "SHADOW_ONLY"
    assert output["real_orders_enabled"] is False
    assert output["affects_radar_membership"] is False
    assert output["affects_radar_order"] is False
    assert output["affects_radar_rank"] is False
    # Lesson 21 emits directional evidence, not an uncalibrated 1-10 market score.
    assert connected["score"] is None
    assert output["genesis_score"] is None
    assert output["verdict"] == "UNKNOWN"
