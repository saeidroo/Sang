"""Validate one manually selected Bybit historical archive through Genesis.

This script is intentionally offline after the archive has been downloaded.
It never calls Bybit APIs, opens WebSockets, polls live data, or enables scoring.
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from pathlib import Path

# Make direct execution (python scripts/...) resolve the repository packages.
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.learning.storm_genesis_archive_adapters import normalize_bybit_public_trades
from backend.learning.storm_genesis_bybit_aggregation import aggregate_bybit_trades_to_bars
from backend.learning.storm_genesis_import import import_csv
from backend.learning.storm_genesis_availability_migration import attach_availability_from_csv
from backend.learning.storm_genesis_history_reader import load_historical_lesson_payload
from backend.learning.storm_genesis_consensus import run_full_genesis_evidence


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _sum_csv(path: Path, field: str) -> float:
    total = 0.0
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            raw = (row.get(field) or "").strip()
            if raw:
                total += float(raw)
    return total


def validate(args) -> dict:
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    raw = Path(args.input)
    if not raw.is_file():
        raise FileNotFoundError(str(raw))

    normalized = output / "bybit.normalized_trades.csv"
    bars = output / "bybit.1m.bars.csv"
    db = output / "genesis_history.sqlite3"

    normalized_report = normalize_bybit_public_trades(
        raw, normalized, asset_id=args.asset_id, symbol=args.symbol,
        quote=args.quote, market_type=args.market_type, start_date=args.date,
    )
    if normalized_report["rows_written"] <= 0 or normalized_report["rows_rejected"]:
        raise RuntimeError(
            "normalization_not_clean: "
            f"written={normalized_report['rows_written']} "
            f"rejected={normalized_report['rows_rejected']}"
        )
    if normalized_report["live_network_used"] or normalized_report["receive_time_available"]:
        raise RuntimeError("unexpected_live_or_receive_time_claim")

    aggregation_report = aggregate_bybit_trades_to_bars(
        normalized, bars, timeframe="1m",
        expected_market_type=args.market_type, start_date=args.date,
    )
    if aggregation_report["trades_accepted"] != normalized_report["rows_written"]:
        raise RuntimeError("normalized_to_aggregated_trade_count_mismatch")
    if aggregation_report["trades_rejected"] or aggregation_report["bars_written"] <= 0:
        raise RuntimeError("aggregation_not_clean")

    import_report = import_csv(
        bars, db_path=db, source="bybit_public_trade_archive",
        timeframe="1m", market_type=args.market_type, venue="BYBIT", quote=args.quote,
    )
    if import_report["rows_rejected"] or import_report["rows_inserted"] != aggregation_report["bars_written"]:
        raise RuntimeError("sqlite_import_count_mismatch")

    migration_report = attach_availability_from_csv(db, bars)
    if migration_report["rows_attached"] != aggregation_report["bars_written"]:
        raise RuntimeError("sqlite_metadata_attachment_count_mismatch")
    if migration_report.get("receive_time_available") is not False:
        raise RuntimeError("receive_time_must_remain_unavailable")

    with sqlite3.connect(db) as connection:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        row = connection.execute(
            """SELECT COUNT(*), COALESCE(SUM(trade_count),0),
                      COALESCE(SUM(buy_trade_count),0),
                      COALESCE(SUM(sell_trade_count),0),
                      COALESCE(SUM(buy_quantity),0),
                      COALESCE(SUM(sell_quantity),0),
                      MIN(candle_ts), MAX(available_at),
                      COUNT(DISTINCT source), COUNT(DISTINCT venue),
                      COUNT(DISTINCT market_type), COUNT(DISTINCT quote),
                      COUNT(DISTINCT quantity_unit),
                      SUM(CASE WHEN volume IS NULL THEN 1 ELSE 0 END)
               FROM genesis_ohlcv
               WHERE asset_id=? AND timeframe='1m' AND source=?
                 AND venue='BYBIT' AND market_type=? AND quote=?""",
            (args.asset_id, "bybit_public_trade_archive", args.market_type, args.quote),
        ).fetchone()
    if integrity != "ok":
        raise RuntimeError(f"sqlite_integrity_failure:{integrity}")
    (db_bars, db_trades, db_buys, db_sells, db_buy_qty, db_sell_qty,
     first_candle, last_available, source_count, venue_count, market_count,
     quote_count, unit_count, null_volume_rows) = row
    if db_bars != aggregation_report["bars_written"]:
        raise RuntimeError("sqlite_bar_count_mismatch")
    if db_trades != aggregation_report["trades_accepted"]:
        raise RuntimeError("sqlite_trade_count_mismatch")
    if db_buys + db_sells != db_trades:
        raise RuntimeError("sqlite_side_trade_count_mismatch")
    if (source_count, venue_count, market_count, quote_count, unit_count) != (1, 1, 1, 1, 1):
        raise RuntimeError("sqlite_identity_mixing_detected")

    inverse = args.market_type == "inverse"
    if inverse and null_volume_rows != db_bars:
        raise RuntimeError("inverse_volume_was_mislabeled")
    if not inverse and null_volume_rows:
        raise RuntimeError("base_volume_missing_for_spot_or_linear")
    if abs(db_buy_qty + db_sell_qty - _sum_csv(bars, "total_quantity")) > max(1e-8, db_trades * 1e-12):
        raise RuntimeError("sqlite_quantity_conservation_failure")

    observed_at_ms = int((last_available + 1) * 1000)
    reader = load_historical_lesson_payload(
        db, asset_id=args.asset_id, timeframe="1m",
        observed_at_ms=observed_at_ms, quote=args.quote,
        market_type=args.market_type, source="bybit_public_trade_archive",
        venue="BYBIT", minimum_returns=100,
    )
    engine_report = {
        "executed": False,
        "reason": "history_reader_not_available",
        "genesis_score": None,
        "verdict": "UNKNOWN",
    }
    if reader["status"] == "available" and reader.get("lesson_execution_allowed"):
        genesis = run_full_genesis_evidence(reader["payload"])
        required_guards = {
            "genesis_score": None,
            "verdict": "UNKNOWN",
            "real_orders_enabled": False,
            "affects_radar_membership": False,
            "affects_radar_order": False,
            "affects_radar_rank": False,
        }
        for key, expected in required_guards.items():
            if genesis.get(key) is not expected:
                raise RuntimeError(f"genesis_shadow_guard_failed:{key}")
        if genesis.get("mode") != "SHADOW_ONLY":
            raise RuntimeError("genesis_shadow_mode_not_preserved")
        engine_report = {
            "executed": True,
            "status": genesis.get("status"),
            "mode": genesis.get("mode"),
            "genesis_score": genesis.get("genesis_score"),
            "verdict": genesis.get("verdict"),
            "real_orders_enabled": genesis.get("real_orders_enabled"),
            "affects_radar_membership": genesis.get("affects_radar_membership"),
            "affects_radar_order": genesis.get("affects_radar_order"),
            "affects_radar_rank": genesis.get("affects_radar_rank"),
        }
    else:
        engine_report["reason"] = (
            f"reader_status={reader.get('status')}; "
            f"gaps={reader.get('gap_count')}; "
            f"rejected={reader.get('rejected_rows')}; "
            f"missing_availability={reader.get('rows_missing_availability')}"
        )

    report = {
        "status": "archive_ingested_and_verified",
        "input_archive": raw.name,
        "input_sha256": normalized_report["input_sha256"],
        "asset_id": args.asset_id,
        "symbol": args.symbol,
        "quote": args.quote,
        "market_type": args.market_type,
        "date": args.date,
        "normalized": normalized_report,
        "aggregation": aggregation_report,
        "sqlite_import": import_report,
        "metadata_migration": migration_report,
        "sqlite_integrity": integrity,
        "sqlite_readback": {
            "bars": db_bars,
            "trades": db_trades,
            "buy_trades": db_buys,
            "sell_trades": db_sells,
            "buy_quantity": db_buy_qty,
            "sell_quantity": db_sell_qty,
            "first_candle_ts": first_candle,
            "last_available_at": last_available,
            "single_source_venue_market_quote_unit": True,
            "inverse_null_base_volume_rows": null_volume_rows,
        },
        "history_reader": {
            "status": reader.get("status"),
            "bar_count": reader.get("bar_count"),
            "gap_count": reader.get("gap_count"),
            "rejected_rows": reader.get("rejected_rows"),
            "rows_missing_availability": reader.get("rows_missing_availability"),
            "lesson_execution_allowed": reader.get("lesson_execution_allowed"),
        },
        "genesis_engine": engine_report,
        "live_network_used": False,
        "receive_time_available": False,
        "radar_mutations": False,
        "real_orders_enabled": False,
    }
    _write_json(output / "bybit-genesis-e2e-report.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--asset-id", required=True)
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--quote", required=True)
    parser.add_argument("--market-type", required=True, choices=("spot", "linear", "inverse"))
    parser.add_argument("--date", required=True)
    args = parser.parse_args()
    report = validate(args)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
