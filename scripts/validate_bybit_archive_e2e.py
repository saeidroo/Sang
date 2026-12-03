"""Validate one manually selected Bybit historical archive through Genesis.

This script is intentionally offline after the archive has been downloaded.
It never calls Bybit APIs, opens WebSockets, polls live data, or enables scoring.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sqlite3
import sys
from datetime import date, datetime, time as datetime_time, timedelta, timezone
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


def _load_binance_bookdepth_rows(path: str | Path) -> list[dict]:
    """Read the published Binance USD-M bookDepth CSV without reshaping its evidence."""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(str(source))
    with source.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"timestamp", "percentage", "depth", "notional"}
        if not required.issubset(set(reader.fieldnames or [])):
            raise ValueError("binance_bookdepth_required_columns_missing")
        rows = list(reader)
    if not rows:
        raise ValueError("binance_bookdepth_archive_empty")
    return rows


def _next_utc_day_end_ms(archive_date: str) -> int:
    """Conservative upper-bound proxy: daily archive available by next UTC day end."""
    day = date.fromisoformat(archive_date) + timedelta(days=1)
    boundary = datetime.combine(day, datetime_time.max, tzinfo=timezone.utc)
    return int(boundary.timestamp() * 1000)


def _validate_bookdepth_identity(
    *, bybit_symbol: str, bybit_quote: str,
    bookdepth_symbol: str, bookdepth_quote: str,
) -> None:
    """Prevent a depth archive for a different instrument/quote entering this run."""
    identities = {
        "bybit_symbol": str(bybit_symbol or "").strip().upper(),
        "bybit_quote": str(bybit_quote or "").strip().upper(),
        "bookdepth_symbol": str(bookdepth_symbol or "").strip().upper(),
        "bookdepth_quote": str(bookdepth_quote or "").strip().upper(),
    }
    if any(not value for value in identities.values()):
        raise ValueError("bookdepth_instrument_identity_fields_required")
    if identities["bybit_symbol"] != identities["bookdepth_symbol"]:
        raise ValueError("bookdepth_symbol_must_match_bybit_symbol")
    if identities["bybit_quote"] != identities["bookdepth_quote"]:
        raise ValueError("bookdepth_quote_must_match_bybit_quote")


def _attach_binance_bookdepth_evidence(
    payload: dict, rows: list[dict], *, symbol: str, quote: str,
    archive_available_at_ms: int, archive_sha256: str, archive_date: str,
) -> None:
    advanced = payload.setdefault("advanced_payload", {})
    if not isinstance(advanced, dict):
        raise ValueError("advanced_payload_must_be_object")
    advanced.update({
        "bookdepth_rows": rows,
        "bookdepth_instrument_id": symbol,
        "bookdepth_quote_currency": quote,
        "bookdepth_source_id": f"binance_vision_bookdepth:{symbol}:um:{archive_date}",
        "bookdepth_archive_available_at_ms": archive_available_at_ms,
        "bookdepth_band_pct": 1.0,
        "bookdepth_baseline_window": 120,
        "bookdepth_min_baseline_samples": 30,
        "bookdepth_persistence_count": 3,
        "bookdepth_depth_ratio_max": 0.60,
        "bookdepth_max_age_ms": 172_800_000,
        "bookdepth_max_gap_ms": 60_000,
    })
    history = payload.setdefault("history_input_metadata", {})
    if not isinstance(history, dict):
        raise ValueError("history_input_metadata_must_be_object")
    history["binance_bookdepth_archive"] = {
        "source_id": advanced["bookdepth_source_id"],
        "market": "futures/um",
        "symbol": symbol,
        "quote": quote,
        "archive_date": archive_date,
        "archive_sha256": archive_sha256,
        "row_count": len(rows),
        "archive_available_at_ms": archive_available_at_ms,
        "availability_model": "next_utc_day_end_conservative_publication_proxy",
        "raw_l2_price_levels_present": False,
        "spread_inferred": False,
    }


_LESSON_SUMMARY_FIELDS = (
    "status", "reason", "stance", "score", "directional_vote",
    "risk_context_only", "evidence_gate", "validation_gate",
    "validation_ready", "audit_ready", "source_id", "bar_count",
    "valid_bars", "gap_count", "lesson",
    "latest_buy_trade_count", "latest_sell_trade_count",
    "buy_sell_trade_count_coverage", "buy_trade_share",
    "buy_sell_trade_imbalance", "buy_sell_trade_count_component_status",
    "taker_sell_volume_source", "explicit_taker_sell_volume_coverage",
    "invalid_taker_sell_count", "invalid_side_volume_count",
    "invalid_side_trade_count_count", "book_depth_archive",
)


def _compact_lesson_result(item: dict | None) -> dict:
    if not isinstance(item, dict):
        return {"status": "not_evaluated"}
    summary = {key: item[key] for key in _LESSON_SUMMARY_FIELDS if key in item}
    return summary or {"status": "not_evaluated"}


def _compact_lesson_map(items: dict | None) -> dict:
    if not isinstance(items, dict):
        return {}
    return {
        str(key): _compact_lesson_result(value)
        for key, value in sorted(items.items(), key=lambda pair: str(pair[0]))
        if isinstance(value, dict)
    }


def _genesis_diagnostics(genesis: dict) -> dict:
    """Keep the real lesson execution trace and every score-blocking gate auditable."""
    foundation = genesis.get("lesson_1_to_5", {})
    context = genesis.get("lesson_6_to_10", {})
    advanced = genesis.get("lesson_11_to_15", {})
    extended = genesis.get("lesson_16_to_19", {})
    research = genesis.get("lesson_21_to_24", {})
    dynamics = genesis.get("lesson_26_to_29", {})
    lessons31_34 = genesis.get("lesson_31_to_34", {})
    lessons36_39 = genesis.get("lesson_36_to_39", {})
    lessons41_44 = genesis.get("lesson_41_to_44", {})
    lessons46_49 = genesis.get("lesson_46_to_49", {})
    lessons51_54 = genesis.get("lesson_51_to_54", {})
    lessons56_59 = genesis.get("lesson_56_to_59", {})
    lessons61_63 = genesis.get("lesson_61_to_63", {})
    consensus = genesis.get("consensus", {})
    foundation = foundation if isinstance(foundation, dict) else {}
    context = context if isinstance(context, dict) else {}
    advanced = advanced if isinstance(advanced, dict) else {}
    extended = extended if isinstance(extended, dict) else {}
    research = research if isinstance(research, dict) else {}
    dynamics = dynamics if isinstance(dynamics, dict) else {}
    lessons31_34 = lessons31_34 if isinstance(lessons31_34, dict) else {}
    lessons36_39 = lessons36_39 if isinstance(lessons36_39, dict) else {}
    lessons41_44 = lessons41_44 if isinstance(lessons41_44, dict) else {}
    lessons46_49 = lessons46_49 if isinstance(lessons46_49, dict) else {}
    lessons51_54 = lessons51_54 if isinstance(lessons51_54, dict) else {}
    lessons56_59 = lessons56_59 if isinstance(lessons56_59, dict) else {}
    lessons61_63 = lessons61_63 if isinstance(lessons61_63, dict) else {}
    consensus = consensus if isinstance(consensus, dict) else {}

    normalization = foundation.get("normalization", {})
    normalization_quality = normalization.get("quality", {}) if isinstance(normalization, dict) else {}
    volume = foundation.get("lesson_4_volume_quality", {})
    if not isinstance(volume, dict):
        volume = {}
    foundation_lessons = {
        "1": foundation.get("lesson_1_market_structure"),
        "2": foundation.get("lesson_2_candles"),
        "3": foundation.get("lesson_3_returns_risk"),
        "4": volume,
        "5": foundation.get("lesson_5_trend_structure"),
    }
    stage_maps = {
        "31_35": {**lessons31_34, "35": genesis.get("lesson_35_final_consensus", {})},
        "36_40": {**lessons36_39, "40": genesis.get("lesson_40_final_consensus", {})},
        "41_45": {**lessons41_44, "45": genesis.get("lesson_45_final_audit", {})},
        "46_50": {**lessons46_49, "50": genesis.get("lesson_50_final_audit", {})},
        "51_55": {**lessons51_54, "55": genesis.get("lesson_55_final_audit", {})},
        "56_60": {**lessons56_59, "60": genesis.get("lesson_60_stage_audit", {})},
        "61_64": {**lessons61_63, "64": genesis.get("lesson_64_news_bridge", {})},
    }
    consensus_lessons = consensus.get("lesson_statuses", {})
    compact_consensus_lessons = {
        str(key): {
            field: value[field]
            for field in ("status", "stance", "time_valid", "source_id", "observed_at_ms", "available_at_ms")
            if isinstance(value, dict) and field in value
        }
        for key, value in consensus_lessons.items()
        if isinstance(value, dict)
    } if isinstance(consensus_lessons, dict) else {}

    return {
        "diagnostics_version": "bybit-genesis-ingestion-diagnostics-v1",
        "engine_status": genesis.get("status"),
        "mode": genesis.get("mode"),
        "genesis_score": genesis.get("genesis_score"),
        "verdict": genesis.get("verdict"),
        "lesson_groups": {
            "01_05": {
                "runner_status": foundation.get("status"),
                "execution_status": foundation.get("execution_status"),
                "normalization": {
                    "status": normalization.get("status") if isinstance(normalization, dict) else None,
                    "input_count": normalization_quality.get("input_count"),
                    "accepted_count": normalization_quality.get("accepted_count"),
                    "gap_count": normalization_quality.get("gap_count"),
                    "interval_spacing_verified": normalization_quality.get("interval_spacing_verified"),
                    "rejected": normalization_quality.get("rejected"),
                },
                "lessons": {key: _compact_lesson_result(value) for key, value in foundation_lessons.items()},
                "lesson_4_volume_flow": {
                    field: volume.get(field)
                    for field in (
                        "latest_base_volume", "latest_trade_count",
                        "latest_taker_buy_base_volume", "latest_taker_sell_base_volume",
                        "latest_buy_trade_count", "latest_sell_trade_count",
                        "buy_sell_trade_count_coverage", "buy_trade_share",
                        "buy_sell_trade_imbalance", "buy_sell_trade_count_component_status",
                        "taker_sell_volume_source", "explicit_taker_sell_volume_coverage",
                        "invalid_taker_sell_count", "invalid_side_volume_count",
                        "invalid_side_trade_count_count",
                        "taker_buy_ratio", "taker_buy_imbalance",
                        "trade_count_component_status", "taker_flow_component_status",
                        "baseline_sample_count", "baseline_complete",
                    )
                    if field in volume
                },
            },
            "06_10": {
                "runner_status": context.get("status"),
                "lessons": _compact_lesson_map(context.get("lessons")),
            },
            "11_15": {
                "runner_status": advanced.get("status"),
                "lessons": _compact_lesson_map(advanced.get("lessons")),
            },
            "16_19": {
                "runner_status": extended.get("status"),
                "lessons": _compact_lesson_map(extended.get("lessons")),
            },
            "21_24": {
                "runner_status": research.get("status"),
                "lessons": _compact_lesson_map(research.get("lessons")),
            },
            "26_29": {
                "runner_status": dynamics.get("status"),
                "lessons": _compact_lesson_map(dynamics.get("lessons")),
            },
            "31_35": {"lessons": _compact_lesson_map(stage_maps["31_35"])},
            "36_40": {"lessons": _compact_lesson_map(stage_maps["36_40"])},
            "41_45": {"lessons": _compact_lesson_map(stage_maps["41_45"])},
            "46_50": {"lessons": _compact_lesson_map(stage_maps["46_50"])},
            "51_55": {"lessons": _compact_lesson_map(stage_maps["51_55"])},
            "56_60": {"lessons": _compact_lesson_map(stage_maps["56_60"])},
            "61_64": {"lessons": _compact_lesson_map(stage_maps["61_64"])},
        },
        "lesson_20_checkpoint": _compact_lesson_result(genesis.get("lesson_20_coordination_checkpoint")),
        "lesson_30_integration_audit": _compact_lesson_result(genesis.get("lesson_30_final_integration_audit")),
        "lesson_25_consensus_gate": {
            "status": consensus.get("status"),
            "decision_readiness": consensus.get("decision_readiness"),
            "coverage": consensus.get("coverage"),
            "reason_codes": consensus.get("reason_codes", []),
            "data_quality_gate": consensus.get("data_quality_gate"),
            "walk_forward_validation_gate": consensus.get("walk_forward_validation_gate"),
            "previous_day_learning_gate": consensus.get("previous_day_learning_gate"),
            "previous_day_candle_evidence": consensus.get("previous_day_candle_evidence"),
            "cross_lesson_overlap": consensus.get("cross_lesson_overlap"),
            "calibration": consensus.get("calibration"),
            "lesson_statuses": compact_consensus_lessons,
        },
        "later_stage_gates": {
            "lesson_30_integration_gate": genesis.get("lesson_30_integration_audit", {}).get("integration_gate")
                if isinstance(genesis.get("lesson_30_integration_audit"), dict) else genesis.get("lesson_30_integration_gate"),
            "lesson_35_vote": genesis.get("lesson_35_consensus_vote"),
            "lesson_35_vote_ready": genesis.get("lesson_35_vote_ready"),
            "lesson_40_vote": genesis.get("lesson_40_consensus_vote"),
            "lesson_40_vote_ready": genesis.get("lesson_40_vote_ready"),
            "lesson_45_audit_ready": genesis.get("lesson_45_audit_ready"),
            "lesson_50_audit_ready": genesis.get("lesson_50_audit_ready"),
            "lesson_55_audit_ready": genesis.get("lesson_55_audit_ready"),
            "lesson_60_vote": genesis.get("lesson_60_consensus_vote"),
            "lesson_60_vote_ready": genesis.get("lesson_60_vote_ready"),
            "lesson_64_full_curriculum_ready": genesis.get("lesson_64_full_curriculum_ready"),
        },
        "safety": {
            "real_orders_enabled": genesis.get("real_orders_enabled"),
            "affects_radar_membership": genesis.get("affects_radar_membership"),
            "affects_radar_order": genesis.get("affects_radar_order"),
            "affects_radar_rank": genesis.get("affects_radar_rank"),
        },
    }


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
                      COUNT(DISTINCT quantity_unit), MIN(quantity_unit), MAX(quantity_unit),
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
     quote_count, unit_count, unit_min, unit_max, null_volume_rows) = row
    if db_bars != aggregation_report["bars_written"]:
        raise RuntimeError("sqlite_bar_count_mismatch")
    if db_trades != aggregation_report["trades_accepted"]:
        raise RuntimeError("sqlite_trade_count_mismatch")
    if db_buys + db_sells != db_trades:
        raise RuntimeError("sqlite_side_trade_count_mismatch")
    if (source_count, venue_count, market_count, quote_count, unit_count) != (1, 1, 1, 1, 1):
        raise RuntimeError("sqlite_identity_mixing_detected")

    inverse = args.market_type == "inverse"
    expected_quantity_unit = "quote_contract_units" if inverse else "base_asset"
    if (unit_count != 1 or unit_min != expected_quantity_unit or unit_max != expected_quantity_unit):
        raise RuntimeError(f"sqlite_quantity_unit_mismatch:{unit_min}:{unit_max}")
    if inverse and null_volume_rows != db_bars:
        raise RuntimeError("inverse_volume_was_mislabeled")
    if not inverse and null_volume_rows:
        raise RuntimeError("base_volume_missing_for_spot_or_linear")
    if abs(db_buy_qty + db_sell_qty - _sum_csv(bars, "total_quantity")) > max(1e-8, db_trades * 1e-12):
        raise RuntimeError("sqlite_quantity_conservation_failure")

    bookdepth_rows = None
    bookdepth_archive_available_at_ms = None
    bookdepth_sha256 = None
    if args.bookdepth_csv:
        if args.market_type != "linear":
            raise ValueError("binance_usdm_bookdepth_only_attached_to_linear_bybit_runs")
        if not args.bookdepth_archive_available_at_ms:
            raise ValueError("bookdepth_archive_availability_cutoff_required")
        _validate_bookdepth_identity(
            bybit_symbol=args.symbol, bybit_quote=args.quote,
            bookdepth_symbol=args.bookdepth_symbol,
            bookdepth_quote=args.bookdepth_quote,
        )
        bookdepth_rows = _load_binance_bookdepth_rows(args.bookdepth_csv)
        bookdepth_archive_available_at_ms = int(args.bookdepth_archive_available_at_ms)
        expected_archive_cutoff = _next_utc_day_end_ms(args.date)
        if bookdepth_archive_available_at_ms != expected_archive_cutoff:
            raise ValueError("bookdepth_availability_must_use_conservative_next_day_end_proxy")
        if not Path(args.bookdepth_zip).is_file():
            raise FileNotFoundError(args.bookdepth_zip)
        bookdepth_sha256 = hashlib.sha256(Path(args.bookdepth_zip).read_bytes()).hexdigest()

    observed_at_ms = int((last_available + 1) * 1000)
    if bookdepth_archive_available_at_ms is not None:
        observed_at_ms = max(observed_at_ms, bookdepth_archive_available_at_ms)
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
        if bookdepth_rows is not None:
            _attach_binance_bookdepth_evidence(
                reader["payload"], bookdepth_rows,
                symbol=args.bookdepth_symbol, quote=args.bookdepth_quote,
                archive_available_at_ms=bookdepth_archive_available_at_ms,
                archive_sha256=bookdepth_sha256, archive_date=args.date,
            )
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
            "diagnostics": _genesis_diagnostics(genesis),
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
        "bookdepth_archive": ({
            "attached_to_lesson_13": bookdepth_rows is not None,
            "row_count": len(bookdepth_rows) if bookdepth_rows is not None else 0,
            "archive_available_at_ms": bookdepth_archive_available_at_ms,
            "availability_model": "next_utc_day_end_conservative_publication_proxy",
            "archive_sha256": bookdepth_sha256,
            "raw_l2_price_levels_present": False,
        } if bookdepth_rows is not None else {"attached_to_lesson_13": False, "status": "not_supplied"}),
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
            "quantity_unit": unit_min,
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
    parser.add_argument("--bookdepth-csv")
    parser.add_argument("--bookdepth-zip")
    parser.add_argument("--bookdepth-symbol", default="BTCUSDT")
    parser.add_argument("--bookdepth-quote", default="USDT")
    parser.add_argument("--bookdepth-archive-available-at-ms", type=int)
    args = parser.parse_args()
    if bool(args.bookdepth_csv) != bool(args.bookdepth_zip):
        parser.error("--bookdepth-csv and --bookdepth-zip must be supplied together")
    report = validate(args)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
