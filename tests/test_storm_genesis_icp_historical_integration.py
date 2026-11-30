"""Real ICPUSDT historical replay through the integrated Genesis runner (lessons 1-15)."""
from __future__ import annotations

import csv
import io
import json
import os
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

ARCHIVE_ENV = "STORM_GENESIS_ICP_ARCHIVE"


def _read_um_klines(path: Path) -> list[dict]:
    bars = []
    with zipfile.ZipFile(path) as archive:
        csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(csv_names) != 1:
            raise AssertionError(f"expected one CSV, found {len(csv_names)}")
        with archive.open(csv_names[0]) as raw:
            stream = io.TextIOWrapper(raw, encoding="utf-8", newline="")
            for row in csv.reader(stream):
                if len(row) < 11:
                    continue
                try:
                    open_time = int(row[0])
                    close_time_inclusive = int(row[6])
                except (TypeError, ValueError):
                    continue
                # Binance close time is inclusive; normalize once to exclusive
                # so all three runners receive the same canonical interval contract.
                bars.append({
                    "open_time_ms": open_time,
                    "close_time_ms": close_time_inclusive + 1,
                    "open": row[1], "high": row[2], "low": row[3],
                    "close": row[4], "volume": row[5],
                    "quote_volume": row[7], "trade_count": row[8],
                    "taker_buy_base_volume": row[9],
                })
    return bars


def _status(item):
    return item.get("status") if isinstance(item, dict) else "missing"


def test_real_icpusdt_archive_through_genesis_lessons_1_to_15():
    raw_path = os.environ.get(ARCHIVE_ENV)
    if not raw_path:
        pytest.skip(f"{ARCHIVE_ENV} is not configured")
    archive_path = Path(raw_path)
    assert archive_path.is_file() and archive_path.stat().st_size > 0

    bars = _read_um_klines(archive_path)
    assert len(bars) == 1440, f"expected 1440 ICPUSDT 1m bars, got {len(bars)}"
    assert all(
        bars[i]["open_time_ms"] < bars[i + 1]["open_time_ms"]
        for i in range(len(bars) - 1)
    )
    assert all(
        bars[i + 1]["open_time_ms"] - bars[i]["open_time_ms"] == 60_000
        for i in range(len(bars) - 1)
    )
    observed_at_ms = max(row["close_time_ms"] for row in bars) + 1

    output = run_full_genesis_evidence({
        "observed_at_ms": observed_at_ms,
        "foundation_payload": {
            "bars": bars,
            "interval_ms": 60_000,
            "minimum_returns": 100,
            "volume_baseline_window": 20,
            "close_time_semantics": "exclusive",
        },
        # Context and advanced runners inherit the same closed OHLCV evidence.
        # No order-book, trades, derivatives, previous-day training, peer-universe,
        # or news data are fabricated; modules requiring them must abstain.
        "context_payload": {"instrument_id": "ICPUSDT"},
        "advanced_payload": {"instrument_id": "ICPUSDT"},
    })

    foundation = output["lesson_1_to_5"]
    context = output["lesson_6_to_10"]
    advanced = output["lesson_11_to_15"]
    statuses = {
        "1": _status(foundation.get("lesson_1_market_structure")),
        "2": _status(foundation.get("lesson_2_candles")),
        "3": _status(foundation.get("lesson_3_returns_risk")),
        "4": _status(foundation.get("lesson_4_volume_quality")),
        "5": _status(foundation.get("lesson_5_trend_structure")),
    }
    context_lessons = context.get("lessons", {})
    advanced_lessons = advanced.get("lessons", {})
    statuses.update({str(i): _status(context_lessons.get(str(i))) for i in range(6, 11)})
    statuses.update({str(i): _status(advanced_lessons.get(str(i))) for i in range(11, 16)})

    report = {
        "symbol": "ICPUSDT",
        "venue": "Binance USD-M",
        "timeframe": "1m",
        "archive_bars": len(bars),
        "archive_gap_count": 0,
        "observed_at_ms": observed_at_ms,
        "lesson_statuses_1_to_15": statuses,
        "genesis_score": output.get("genesis_score"),
        "verdict": output.get("verdict"),
        "mode": output.get("mode"),
        "real_orders_enabled": output.get("real_orders_enabled"),
        "radar_membership_changed": output.get("affects_radar_membership"),
        "radar_order_changed": output.get("affects_radar_order"),
        "radar_rank_changed": output.get("affects_radar_rank"),
    }
    print("ICPUSDT_GENESIS_HISTORICAL_REPORT=" + json.dumps(report, sort_keys=True))

    assert output["mode"] == "SHADOW_ONLY"
    assert output["real_orders_enabled"] is False
    assert output["affects_radar_membership"] is False
    assert output["affects_radar_order"] is False
    assert output["affects_radar_rank"] is False
    # Calibration is intentionally inactive: never invent a numeric coin score.
    assert output["genesis_score"] is None
    assert output["verdict"] == "UNKNOWN"
    # Historical archive structure does not prove point-in-time provider availability.
    # Lesson 15 must remain time-unverified until an authentic availability timestamp is supplied.
    consensus = output["consensus"]
    lesson15_consensus = consensus["lesson_statuses"]["15"]
    assert lesson15_consensus["time_valid"] is False
    assert lesson15_consensus["available_at_ms"] is None
    assert 15 in consensus["coverage"]["time_unverified_lessons"]
    assert "LESSON_EVIDENCE_TIME_OR_AVAILABILITY_UNVERIFIED" in consensus["reason_codes"]
    assert len(statuses) == 15
    assert statuses["2"] in {"available", "ok"}
    assert statuses["3"] in {"available", "ok"}
    assert statuses["4"] in {"available", "ok", "partial"}
    assert statuses["15"] in {"available", "ok", "partial"}
