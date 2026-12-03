"""Additive SQLite migration for Genesis OHLCV availability and trade-count metadata."""
from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
from pathlib import Path


def _integer_field(row, name):
    raw = (row.get(name) or "").strip()
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid_{name}") from exc
    if value < 0 or str(value) != raw:
        raise ValueError(f"invalid_{name}")
    return value


def _finite_field(row, name):
    try:
        value = float(row[name])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid_{name}") from exc
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"invalid_{name}")
    return value


def _close(left, right):
    return math.isclose(left, right, rel_tol=1e-10, abs_tol=1e-12)


def migrate_availability_columns(db_path) -> dict:
    db = Path(db_path)
    if not db.is_file():
        raise FileNotFoundError(str(db))
    with sqlite3.connect(db) as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='genesis_ohlcv'"
        ).fetchone()
        if not exists:
            raise ValueError("genesis_ohlcv_table_missing")
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(genesis_ohlcv)")
        }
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
                connection.execute(
                    f"ALTER TABLE genesis_ohlcv ADD COLUMN {name} {sql_type}"
                )
                added.append(name)
        connection.execute(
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
        "market_type", "quote", "trade_count", "available_at",
        "availability_model", "buy_volume", "sell_volume", "buy_quantity",
        "sell_quantity", "buy_trade_count", "sell_trade_count", "quantity_unit",
    }
    rows = 0
    seen = set()
    with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ValueError("normalized_csv_missing_availability_contract")
        with sqlite3.connect(db) as connection:
            connection.execute("BEGIN")
            for line, row in enumerate(reader, 2):
                try:
                    candle_ts = float(row["timestamp"])
                    available_at = float(row["available_at"])
                    if not math.isfinite(candle_ts) or not math.isfinite(available_at):
                        raise ValueError("non_finite_timestamp")

                    trade_count = _integer_field(row, "trade_count")
                    buy_count = _integer_field(row, "buy_trade_count")
                    sell_count = _integer_field(row, "sell_trade_count")
                    if trade_count <= 0 or trade_count != buy_count + sell_count:
                        raise ValueError("side_trade_count_mismatch")

                    model = row["availability_model"].strip()
                    if available_at < candle_ts or not model:
                        raise ValueError("invalid_availability_metadata")

                    buy_volume = (
                        _finite_field(row, "buy_volume")
                        if (row.get("buy_volume") or "").strip() else None
                    )
                    sell_volume = (
                        _finite_field(row, "sell_volume")
                        if (row.get("sell_volume") or "").strip() else None
                    )
                    buy_quantity = _finite_field(row, "buy_quantity")
                    sell_quantity = _finite_field(row, "sell_quantity")
                    quantity_unit = (row.get("quantity_unit") or "").strip()
                    market_type = row["market_type"].strip().lower()

                    if market_type not in {"spot", "linear", "inverse"}:
                        raise ValueError("unsupported_market_type")
                    if market_type in {"spot", "linear"}:
                        if quantity_unit != "base_asset":
                            raise ValueError("market_quantity_unit_mismatch")
                        if buy_volume is None or sell_volume is None:
                            raise ValueError("side_volume_required_for_base_asset")
                        if not _close(buy_volume, buy_quantity) or not _close(
                            sell_volume, sell_quantity
                        ):
                            raise ValueError("side_volume_quantity_mismatch")
                        if "volume" in row and (row.get("volume") or "").strip():
                            total_volume = _finite_field(row, "volume")
                            if not _close(total_volume, buy_volume + sell_volume):
                                raise ValueError("total_volume_mismatch")
                    else:
                        if quantity_unit != "quote_contract_units":
                            raise ValueError("market_quantity_unit_mismatch")
                        if buy_volume is not None or sell_volume is not None:
                            raise ValueError("inverse_base_volume_must_be_null")
                        if "volume" in row and (row.get("volume") or "").strip():
                            raise ValueError("inverse_volume_must_be_null")

                    if "total_quantity" in row and (row.get("total_quantity") or "").strip():
                        total_quantity = _finite_field(row, "total_quantity")
                        if not _close(total_quantity, buy_quantity + sell_quantity):
                            raise ValueError("total_quantity_mismatch")

                    key = (
                        row["asset_id"].strip(), row["symbol"].strip().upper(),
                        row["timeframe"].strip(), candle_ts, row["source"].strip(),
                        row["venue"].strip(), market_type, row["quote"].strip().upper(),
                    )
                    if not all(key):
                        raise ValueError("empty_identity_field")
                    if key in seen:
                        raise ValueError("duplicate_normalized_candle")
                    seen.add(key)

                    cursor = connection.execute(
                        """UPDATE genesis_ohlcv
                           SET trade_count=?, available_at=?, availability_model=?,
                               buy_volume=?, sell_volume=?, buy_quantity=?, sell_quantity=?,
                               buy_trade_count=?, sell_trade_count=?, quantity_unit=?
                           WHERE asset_id=? AND symbol=? AND timeframe=? AND candle_ts=?
                             AND source=? AND venue=? AND market_type=? AND quote=?""",
                        (
                            trade_count, available_at, model, buy_volume, sell_volume,
                            buy_quantity, sell_quantity, buy_count, sell_count,
                            quantity_unit, *key,
                        ),
                    )
                    if cursor.rowcount != 1:
                        raise ValueError(f"expected_one_db_match_got_{cursor.rowcount}")
                    rows += 1
                except (ValueError, TypeError, KeyError) as exc:
                    connection.rollback()
                    raise ValueError(f"line_{line}:{exc}") from exc

            if rows == 0:
                connection.rollback()
                raise ValueError("normalized_csv_has_no_candles")

    return {
        "db_path": str(db), "csv_path": str(csv_path),
        "rows_attached": rows, "migration": migration,
        "point_in_time_metadata_persisted": True,
        "receive_time_available": False,
    }


def main():
    parser = argparse.ArgumentParser(
        description="Attach normalized Genesis candle availability metadata"
    )
    parser.add_argument("--db", required=True)
    parser.add_argument("--csv", required=True)
    args = parser.parse_args()
    print(json.dumps(
        attach_availability_from_csv(args.db, args.csv),
        ensure_ascii=False, indent=2,
    ))


if __name__ == "__main__":
    main()
