"""SQLite migration and point-in-time metadata attachment for Genesis OHLCV.

Run only after the existing V23.0.334 importer has inserted the normalized CSV rows.
The migration is additive and idempotent; it does not fetch data or create a new DB.
"""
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
        if "available_at" not in columns:
            con.execute("ALTER TABLE genesis_ohlcv ADD COLUMN available_at REAL")
            added.append("available_at")
        if "availability_model" not in columns:
            con.execute("ALTER TABLE genesis_ohlcv ADD COLUMN availability_model TEXT")
            added.append("availability_model")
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
    }
    rows = 0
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
                    model = row["availability_model"].strip()
                    if not math.isfinite(candle_ts) or not math.isfinite(available_at):
                        raise ValueError("non_finite_timestamp")
                    trade_count = int(row["trade_count"])\n                    if trade_count < 0 or str(trade_count) != row["trade_count"].strip():\n                        raise ValueError("invalid_trade_count")\n                    if available_at < candle_ts or not model:
                        raise ValueError("invalid_availability_metadata")
                    key = (
                        row["asset_id"].strip(), row["symbol"].strip().upper(),
                        row["timeframe"].strip(), candle_ts, row["source"].strip(),
                        row["venue"].strip(), row["market_type"].strip().lower(),
                        row["quote"].strip().upper(),
                    )
                    if not all(key):
                        raise ValueError("empty_identity_field")
                    cursor = con.execute(
                        """UPDATE genesis_ohlcv
                           SET available_at=?, availability_model=?
                           WHERE asset_id=? AND symbol=? AND timeframe=? AND candle_ts=?
                             AND source=? AND venue=? AND market_type=? AND quote=?""",
                        (trade_count, available_at, model, *key),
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
