"""Real ICPUSDT 1d historical replay through the integrated Genesis runner.

This is a daily-timeframe OHLCV replay, not an intraday liquidation-feed test.
Lesson 14 must abstain because daily candles do not contain liquidation events,
open-interest snapshots, or timestamped order-book liquidity snapshots.
"""
from __future__ import annotations

import csv
import io
import json
import os
import zipfile
from pathlib import Path

import pytest

from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

ARCHIVE_ENV = "STORM_GENESIS_ICP_DAILY_ARCHIVES"


def _read_um_klines(paths: list[Path]) -> list[dict]:
    bars = []
    for path in paths:
        with zipfile.ZipFile(path) as archive:
            csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
            if len(csv_names) != 1:
                raise AssertionError(f"{path.name}: expected one CSV, found {len(csv_names)}")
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
                    bars.append({
                        "open_time_ms": open_time,
                        "close_time_ms": close_time_inclusive + 1,
                        "open": row[1], "high": row[2], "low": row[3],
                        "close": row[4], "volume": row[5],
                        "quote_volume": row[7], "trade_count": row[8],
                        "taker_buy_base_volume": row[9],
                    })
    # Preserve provider order: sorting would conceal archive chronology defects.
    return bars


def _status(item):
    return item.get("status") if isinstance(item, dict) else "missing"


def test_real_icpusdt_daily_archive_through_genesis_lessons_1_to_20():
    raw_paths = os.environ.get(ARCHIVE_ENV)
    if not raw_paths:
        pytest.skip(f"{ARCHIVE_ENV} is not configured")
    archive_paths = [Path(value) for value in raw_paths.split(os.pathsep) if value]
    assert len(archive_paths) == 12, f"expected 12 monthly archives, got {len(archive_paths)}"
    for archive_path in archive_paths:
        assert archive_path.is_file() and archive_path.stat().st_size > 0

    bars = _read_um_klines(archive_paths)
    interval_ms = 86_400_000
    assert len(bars) == 365, f"expected all 365 daily ICPUSDT bars, got {len(bars)}"
    assert bars[0]["open_time_ms"] == 1761955200000, "first daily session is missing or shifted"
    assert bars[-1]["open_time_ms"] == 1793404800000, "last daily session is missing or shifted"
    assert all(row["open_time_ms"] % interval_ms == 0 for row in bars)
    assert all(
        bars[i]["open_time_ms"] < bars[i + 1]["open_time_ms"]
        for i in range(len(bars) - 1)
    )
    assert all(
        bars[i + 1]["open_time_ms"] - bars[i]["open_time_ms"] == interval_ms
        for i in range(len(bars) - 1)
    ), "daily archive has missing or duplicate UTC sessions"

    observed_at_ms = max(row["close_time_ms"] for row in bars) + 1
    output = run_full_genesis_evidence({
        "observed_at_ms": observed_at_ms,
        "foundation_payload": {
            "bars": bars,
            "interval_ms": interval_ms,
            "minimum_returns": 100,
            "volume_baseline_window": 20,
            "close_time_semantics": "exclusive",
        },
        "context_payload": {"instrument_id": "ICPUSDT"},
        # Daily OHLCV is not a substitute for liquidation, OI or L2 event streams.
        # No derivatives or order-book evidence is fabricated.
        "advanced_payload": {
            "instrument_id": "ICPUSDT",
            "quote_currency": "USDT",
            # No correlation streams are supplied in this daily-only replay.
            # Valid matching metadata ensures the result is insufficient_data,
            # not a false incompatible_market_metadata configuration failure.
            "correlation_metadata": {
                "asset": {
                    "timeframe_ms": interval_ms,
                    "quote_currency": "USDT",
                    "return_unit": "simple_return",
                },
                "benchmark": {
                    "timeframe_ms": interval_ms,
                    "quote_currency": "USDT",
                    "return_unit": "simple_return",
                },
            },
            # Valid policies isolate absent market feeds from invalid configuration.
            "depth_levels": 20,
            "liquidity_stress_policy": {
                "spread_ratio_min": 2.0,
                "depth_ratio_max": 0.5,
            },
            "cascade_policy": {
                "liquidation_robust_z_min": 3.0,
                "spread_ratio_min": 2.0,
                "depth_ratio_max": 0.5,
            },
        },
    })

    foundation = output["lesson_1_to_5"]
    context = output["lesson_6_to_10"]
    advanced = output["lesson_11_to_15"]
    extended = output["lesson_16_to_19"]
    checkpoint20 = output["lesson_20_coordination_checkpoint"]
    statuses = {
        "1": ("not_supplied" if foundation.get("lesson_1_market_structure") is None
              else _status(foundation.get("lesson_1_market_structure"))),
        "2": _status(foundation.get("lesson_2_candles")),
        "3": _status(foundation.get("lesson_3_returns_risk")),
        "4": _status(foundation.get("lesson_4_volume_quality")),
        "5": _status(foundation.get("lesson_5_trend_structure")),
    }
    context_lessons = context.get("lessons", {})
    advanced_lessons = advanced.get("lessons", {})
    statuses.update({str(i): _status(context_lessons.get(str(i))) for i in range(6, 11)})
    statuses.update({str(i): _status(advanced_lessons.get(str(i))) for i in range(11, 16)})
    extended_lessons = extended.get("lessons", {})
    statuses.update({str(i): _status(extended_lessons.get(str(i))) for i in range(16, 20)})

    lesson13 = advanced_lessons.get("13")
    lesson12 = advanced_lessons.get("12")
    lesson14 = advanced_lessons.get("14")
    lesson14_score = lesson14.get("score") if isinstance(lesson14, dict) else None
    report = {
        "symbol": "ICPUSDT",
        "venue": "Binance USD-M",
        "timeframe": "1d",
        "archive_months": len(archive_paths),
        "archive_bars": len(bars),
        "first_open_time_ms": bars[0]["open_time_ms"],
        "last_open_time_ms": bars[-1]["open_time_ms"],
        "daily_gap_count": 0,
        "lesson_statuses_1_to_19": statuses,
        "lesson14_score": lesson14_score,
        "lesson20_checkpoint_status": checkpoint20.get("status") if isinstance(checkpoint20, dict) else None,
        "lesson12_status": lesson12.get("status") if isinstance(lesson12, dict) else None,
        "lesson12_component_coverage": lesson12.get("component_coverage") if isinstance(lesson12, dict) else None,
        "lesson20_is_voting": checkpoint20.get("independent_vote") if isinstance(checkpoint20, dict) else None,
        "score_eligible_lesson_count": (output.get("lesson_score_aggregation") or {}).get("eligible_lesson_count"),
        "genesis_score": output.get("genesis_score"),
        "verdict": output.get("verdict"),
        "mode": output.get("mode"),
        "real_orders_enabled": output.get("real_orders_enabled"),
        "radar_membership_changed": output.get("affects_radar_membership"),
        "radar_order_changed": output.get("affects_radar_order"),
        "radar_rank_changed": output.get("affects_radar_rank"),
    }
    print("ICPUSDT_GENESIS_DAILY_HISTORICAL_REPORT=" + json.dumps(report, sort_keys=True))

    assert output["mode"] == "SHADOW_ONLY"
    assert output["real_orders_enabled"] is False
    assert output["affects_radar_membership"] is False
    assert output["affects_radar_order"] is False
    assert output["affects_radar_rank"] is False
    # No derivatives/L2 event evidence means Lesson 14 must abstain, not score from candles.
    assert lesson14_score is None
    assert statuses["1"] == "not_supplied"
    assert statuses["13"] == "insufficient_data"
    assert lesson13.get("score") is None
    assert statuses["14"] == "partial"
    assert _status(lesson14) not in {"available", "ok"}
    assert output["genesis_score"] is None
    assert output["verdict"] == "UNKNOWN"
    assert len(statuses) == 19
    # Missing external feeds abstain; the coordinator is a non-voting checkpoint.
    assert all(statuses[str(i)] == "not_evaluated" for i in range(16, 20))
    assert isinstance(checkpoint20, dict)
    assert checkpoint20.get("lesson") == 20
    assert checkpoint20.get("status") == "available"
    assert checkpoint20.get("independent_vote") is False
    assert checkpoint20.get("score") is None
    # Missing L2, derivatives and full-universe data must abstain explicitly.
    assert statuses["8"] == "insufficient_data"
    assert statuses["9"] == "insufficient_data"
    assert statuses["10"] == "insufficient_universe"
    assert statuses["11"] == "insufficient_data"
    # Lesson 12 must reuse real Lesson 5/6/10 outputs, not require a duplicate caller copy.
    assert isinstance(lesson12, dict)
    assert lesson12["source_lessons"] == [5, 6, 10, 11]
    assert lesson12["component_statuses"]["structure"]["timestamp_ms"] == observed_at_ms
    assert lesson12["component_statuses"]["volatility"]["timestamp_ms"] == observed_at_ms
    assert lesson12["component_coverage"]["required"] == 3
    assert statuses["2"] in {"available", "ok"}
    assert statuses["3"] in {"available", "ok"}
    assert statuses["4"] in {"available", "ok", "partial"}
