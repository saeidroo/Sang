"""Real BTCUSDT cross-venue L2 replay through Genesis Lesson 22.

This historical integration downloads same-hour raw Parquet order books from
independent Spot venues. Each file must be bootstrapped by a snapshot and pass
its own native sequence rule before a top-of-book quote is admitted.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json

import pytest

pytest.importorskip("pyarrow")

from backend.learning.storm_genesis_historical_sources import (
    fetch_historical_cross_venue_orderbooks,
)
from backend.learning.storm_genesis_orderbook_replay import (
    replay_cross_venue_orderbook_file,
)
from backend.learning.storm_genesis_consensus import run_full_genesis_evidence


SYMBOL = "BTCUSDT"
INSTRUMENT_ID = "BTCUSDT:SPOT"
OBSERVED_AT_MS = int(datetime(2026, 10, 5, 19, 18, tzinfo=timezone.utc).timestamp() * 1000)
HISTORICAL_DATE = "2026-10-05"
HISTORICAL_HOUR = 19


def _cross_venue_policy() -> dict:
    return {
        "min_venues": 2,
        "max_age_ms": 240_000,
        "max_snapshot_skew_ms": 240_000,
        "max_mid_dispersion_bps": 200.0,
        "max_spread_bps": 100.0,
        "max_mark_index_deviation_bps": 50.0,
    }


def test_real_btcusdt_spot_l2_replay_reaches_genesis_lesson22_consensus():
    downloaded = fetch_historical_cross_venue_orderbooks(
        SYMBOL,
        "spot",
        HISTORICAL_DATE,
        HISTORICAL_HOUR,
        venue_order=("binance", "bybit", "okx", "bitget"),
        venue_symbol_map={"okx": "BTC-USDT"},
        min_venues=2,
    )
    print("LESSON22_DOWNLOAD_ATTEMPTS=" + json.dumps(downloaded["provider_attempts"], sort_keys=True))
    assert downloaded["downloaded_venue_count"] >= 2, downloaded["provider_attempts"]

    quotes = []
    replay_reports = []
    for archive in downloaded["files"]:
        replay = replay_cross_venue_orderbook_file(
            archive,
            symbol=archive["file_symbol"],
            instrument_id=INSTRUMENT_ID,
            quote_currency="USDT",
            observed_at_ms=OBSERVED_AT_MS,
            max_age_ms=240_000,
        )
        replay_reports.append({
            "venue_id": archive["venue_id"],
            "status": replay["status"],
            "reason": replay.get("reason"),
            "sequence_integrity": replay.get("sequence_integrity"),
            "replay": replay.get("replay"),
        })
        if replay["status"] == "available" and replay["sequence_integrity"] is True:
            quotes.append(replay["quote"])

    print("LESSON22_REPLAY_REPORTS=" + json.dumps(replay_reports, sort_keys=True))
    assert len(quotes) >= 2, replay_reports
    assert len({row["venue_id"] for row in quotes}) == len(quotes)
    assert all(row["instrument_type"] == "spot" for row in quotes)
    assert all(row["instrument_id"] == INSTRUMENT_ID for row in quotes)
    assert all(row["available_at_ms"] <= OBSERVED_AT_MS for row in quotes)

    research_payload = {
        "lesson_22_payload": {
            "snapshots": quotes,
            "policy": _cross_venue_policy(),
        }
    }
    output = run_full_genesis_evidence({
        "observed_at_ms": OBSERVED_AT_MS,
        "candidate_id": INSTRUMENT_ID,
        "research_payload": research_payload,
    })

    lesson22 = output["lesson_21_to_24"]["lessons"]["22"]
    registry_lesson22 = output["consensus"]["lesson_statuses"]["22"]
    assert lesson22["status"] == "available", {
        "lesson22": lesson22,
        "download_attempts": downloaded["provider_attempts"],
        "replay_reports": replay_reports,
    }
    assert lesson22["instrument_type"] == "spot"
    assert lesson22["venue_count"] >= 2
    assert len(lesson22["source_ids"]) >= 2
    assert lesson22["mark_index_required"] is False
    assert lesson22["mark_index_coverage"] == 0
    assert registry_lesson22["status"] == "available"
    assert registry_lesson22["time_valid"] is True
    assert registry_lesson22["source_identity_valid"] is True
    assert lesson22["evidence_ids"]
    assert registry_lesson22["evidence_count"] == len(lesson22["evidence_ids"])
    assert registry_lesson22["evidence_count"] >= 2
    assert output["mode"] == "SHADOW_ONLY"
    assert output["real_orders_enabled"] is False
    assert output["affects_radar_membership"] is False
    assert output["affects_radar_order"] is False
    assert output["affects_radar_rank"] is False
    assert lesson22["score"] is None
    assert output["genesis_score"] is None
    assert output["verdict"] == "UNKNOWN"
