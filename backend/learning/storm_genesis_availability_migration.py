"""Additive SQLite migration for Genesis OHLCV availability and trade-count metadata."""
from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
from pathlib import Path


def migrate_availability_columns(db_path) -> dict:
    db = Path(db_path)
    if not db.is_file():
        raise FileNotFoundError(str(db))
    with sqlite3.connect(db) as con:
        exists = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='genesis_ohlcv'"
        ).fetchone()
        if not exists:
            raise ValueError("genesis_ohlcv_table_missing")
        columns = {row[1] for row in con.execute("PRAGMA table_info(genesis_ohlcv)")}
        added = []
        additions = (
            ("trade_count", "INTEGER"),
            ("available_at", "REAL"),
            ("availability_model", "TEXT"),
            ("buy_volume", "REAL"),
            ("sell_volume", "REAL"),
            ("buy_quantity", "REAL"),
            ("sell_quantity", "REAL"),
            ("buy_trade_count", "INTEGER"),
            ("sell_trade_count", "INTEGER"),
            ("quantity_unit", "TEXT"),
        )
        for name, sql_type in additions:
            if name not in columns:
                con.execute(f"ALTER TABLE genesis_ohlcv ADD COLUMN {name} {sql_type}")
                added.append(name)
        con.execute(
            "CREATE INDEX IF NOT EXISTS idx_genesis_ohlcv_available_at "
            "ON genesis_ohlcv(available_at)"
        )
    return {"db_path": str(db), "columns_added": added, "idempotent": True}


def attach_availability_from_csv(db_path, normalized_csv) -> dict:
    db, csv_path = Path(db_path), Path(normalized_csv)
    if not db.is_file():
        raise FileNotFoundError(str(db))
    if not csv_path.is_file():
        raise FileNotFoundError(str(csv_path))
    migration = migrate_availability_columns(db)
    required = {
        "asset_id", "symbol", "timestamp", "timeframe", "source", "venue",
        "market_type", "quote", "trade_count", "available_at", "availability_model",
        "buy_volume", "sell_volume", "buy_quantity", "sell_quantity", "buy_trade_count", "sell_trade_count", "quantity_unit",
    }
    rows = 0
    seen = set()
    with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ValueError("normalized_csv_missing_availability_contract")
        with sqlite3.connect(db) as con:
            con.execute("BEGIN")
            for line, row in enumerate(reader, 2):
                try:
                    candle_ts = float(row["timestamp"])
                    available_at = float(row["available_at"])
                    trade_count = int(row["trade_count"])
                    model = row["availability_model"].strip()
                    buy_volume = float(row["buy_volume"]) if (row.get("buy_volume") or "").strip() else None
                    sell_volume = float(row["sell_volume"]) if (row.get("sell_volume") or "").strip() else None
                    buy_quantity = float(row["buy_quantity"])
                    sell_quantity = float(row["sell_quantity"])
                    buy_count = int(row["buy_trade_count"])
                    sell_count = int(row["sell_trade_count"])
                    quantity_unit = (row.get("quantity_unit") or "").strip()
                    if ((buy_volume is not None and (not math.isfinite(buy_volume) or buy_volume < 0))
                            or (sell_volume is not None and (not math.isfinite(sell_volume) or sell_volume < 0))
                            or not math.isfinite(buy_quantity) or not math.isfinite(sell_quantity)
                            or buy_quantity < 0 or sell_quantity < 0
                            or buy_count < 0 or sell_count < 0 or not quantity_unit):
                        raise ValueError("invalid_side_volume_metadata")
                    if not math.isfinite(candle_ts) or not math.isfinite(available_at):
                        raise ValueError("non_finite_timestamp")
                    if trade_count < 0 or str(trade_count) != row["trade_count"].strip():
                        raise ValueError("invalid_trade_count")
                    if available_at < candle_ts or not model:
                        raise ValueError("invalid_availability_metadata")
                    key = (
                        row["asset_id"].strip(), row["symbol"].strip().upper(),
                        row["timeframe"].strip(), candle_ts, row["source"].strip(),
                        row["venue"].strip(), row["market_type"].strip().lower(),
                        row["quote"].strip().upper(),
                    )
                    if not all(key):
                        raise ValueError("empty_identity_field")
                    if key in seen:
                        raise ValueError("duplicate_normalized_candle")
                    seen.add(key)
                    cursor = con.execute(
                        """UPDATE genesis_ohlcv
                           SET trade_count=?, available_at=?, availability_model=?,
                               buy_volume=?, sell_volume=?, buy_quantity=?, sell_quantity=?,
                               buy_trade_count=?, sell_trade_count=?,
                               quantity_unit=?
                           WHERE asset_id=? AND symbol=? AND timeframe=? AND candle_ts=?
                             AND source=? AND venue=? AND market_type=? AND quote=?""",
                        (trade_count, available_at, model, buy_volume, sell_volume,
                         buy_quantity, sell_quantity, buy_count, sell_count, quantity_unit, *key),
                    )
                    if cursor.rowcount != 1:
                        raise ValueError(f"expected_one_db_match_got_{cursor.rowcount}")
                    rows += 1
                except (ValueError, TypeError, KeyError) as exc:
                    con.rollback()
                    raise ValueError(f"line_{line}:{exc}") from exc
    return {
        "db_path": str(db), "csv_path": str(csv_path),
        "rows_attached": rows, "migration": migration,
        "point_in_time_metadata_persisted": True,
    }


def main():
    parser = argparse.ArgumentParser(description="Attach normalized Genesis candle availability metadata")
    parser.add_argument("--db", required=True)
    parser.add_argument("--csv", required=True)
    args = parser.parse_args()
    print(json.dumps(attach_availability_from_csv(args.db, args.csv), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
