"""Import licensed historical crypto OHLCV CSV files into the Genesis archive."""
from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

START_TS = 1420070400
DEFAULT_DB = (
    Path(__file__).resolve().parents[2]
    / "data" / "historical" / "storm_genesis_history.sqlite3"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS genesis_assets(
 asset_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, name TEXT, first_seen_ts REAL,
 last_seen_ts REAL, delisted INTEGER NOT NULL DEFAULT 0, metadata_source TEXT,
 updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS genesis_ohlcv(
 id INTEGER PRIMARY KEY AUTOINCREMENT, asset_id TEXT NOT NULL, symbol TEXT NOT NULL,
 timeframe TEXT NOT NULL, candle_ts REAL NOT NULL, open REAL NOT NULL, high REAL NOT NULL,
 low REAL NOT NULL, close REAL NOT NULL, volume REAL, market_cap REAL,
 source TEXT NOT NULL, venue TEXT NOT NULL DEFAULT 'AGGREGATED',
 market_type TEXT NOT NULL DEFAULT 'spot', quote TEXT NOT NULL DEFAULT 'USD',
 imported_at REAL NOT NULL,
 UNIQUE(asset_id,timeframe,candle_ts,source,venue,market_type,quote)
);
CREATE INDEX IF NOT EXISTS idx_genesis_ohlcv_asset_tf_ts
 ON genesis_ohlcv(asset_id,timeframe,candle_ts);
CREATE TABLE IF NOT EXISTS genesis_universe_snapshots(
 snapshot_date TEXT NOT NULL, asset_id TEXT NOT NULL, symbol TEXT NOT NULL,
 rank INTEGER, market_cap REAL, is_listed INTEGER NOT NULL DEFAULT 1,
 source TEXT NOT NULL, imported_at REAL NOT NULL,
 PRIMARY KEY(snapshot_date,asset_id,source)
);
CREATE TABLE IF NOT EXISTS genesis_import_audit(
 id INTEGER PRIMARY KEY AUTOINCREMENT, file_name TEXT NOT NULL, source TEXT NOT NULL,
 imported_at REAL NOT NULL, rows_read INTEGER NOT NULL, rows_inserted INTEGER NOT NULL,
 rows_skipped_before_2015 INTEGER NOT NULL, rows_rejected INTEGER NOT NULL,
 first_candle_ts REAL, last_candle_ts REAL, report_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS genesis_data_issues(
 id INTEGER PRIMARY KEY AUTOINCREMENT, file_name TEXT NOT NULL, row_number INTEGER,
 source TEXT, issue TEXT NOT NULL, details TEXT, observed_at REAL NOT NULL
);
"""


def _ts(value):
    value = str(value).strip()
    try:
        number = float(value)
        if math.isfinite(number):
            return number / 1000 if number > 10_000_000_000 else number
    except ValueError:
        pass
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _num(row, key, required=True):
    value = row.get(key)
    if value in (None, ""):
        if required:
            raise ValueError(f"missing_{key}")
        return None
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"invalid_{key}")
    return number


def init_db(db_path=DEFAULT_DB):
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.executescript(SCHEMA)
    return path


def import_csv(
    csv_path, *, db_path=DEFAULT_DB, source=None, market_type="spot",
    venue="AGGREGATED", quote="USD", timeframe="1d",
):
    csv_path = Path(csv_path)
    if timeframe not in {"1m", "5m", "15m", "1h", "1d"}:
        raise ValueError("unsupported_timeframe")
    if market_type not in {"spot", "linear", "inverse"}:
        raise ValueError("unsupported_market_type")
    db = init_db(db_path)
    now = time.time()
    read = inserted = old = rejected = 0
    timestamps = []

    with csv_path.open("r", encoding="utf-8-sig", newline="") as stream, \
            sqlite3.connect(db) as connection:
        reader = csv.DictReader(stream)
        required = {"asset_id", "symbol", "timestamp", "open", "high", "low", "close"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ValueError("CSV must include: " + ", ".join(sorted(required)))
        for line, row in enumerate(reader, 2):
            read += 1
            row_source = (source or row.get("source") or "").strip()
            try:
                if not row_source:
                    raise ValueError("source_required")
                asset_id = row["asset_id"].strip()
                symbol = row["symbol"].strip().upper()
                if not asset_id or not symbol:
                    raise ValueError("asset_id_or_symbol_missing")
                timestamp = _ts(row["timestamp"])
                if timestamp < START_TS:
                    old += 1
                    continue
                open_price, high, low, close = (
                    _num(row, key) for key in ("open", "high", "low", "close")
                )
                volume = _num(row, "volume", False)
                market_cap = _num(row, "market_cap", False)
                if (min(open_price, high, low, close) <= 0
                        or high < max(open_price, close, low)
                        or low > min(open_price, close, high)
                        or (volume is not None and volume < 0)):
                    raise ValueError("invalid_ohlc_or_volume")
                row_quote = (row.get("quote") or quote).strip().upper()
                row_market = (row.get("market_type") or market_type).strip().lower()
                row_venue = (row.get("venue") or venue).strip()
                if row_market not in {"spot", "linear", "inverse"}:
                    raise ValueError("invalid_market_type")

                connection.execute(
                    """INSERT INTO genesis_ohlcv
                    (asset_id,symbol,timeframe,candle_ts,open,high,low,close,volume,
                     market_cap,source,venue,market_type,quote,imported_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(asset_id,timeframe,candle_ts,source,venue,market_type,quote)
                    DO UPDATE SET open=excluded.open,high=excluded.high,low=excluded.low,
                      close=excluded.close,volume=excluded.volume,market_cap=excluded.market_cap,
                      imported_at=excluded.imported_at""",
                    (asset_id, symbol, timeframe, timestamp, open_price, high, low,
                     close, volume, market_cap, row_source, row_venue, row_market,
                     row_quote, now),
                )
                delisted = str(row.get("delisted", "")).strip().lower() in {
                    "1", "true", "yes", "y"
                }
                connection.execute(
                    """INSERT INTO genesis_assets
                    (asset_id,symbol,first_seen_ts,last_seen_ts,metadata_source,updated_at)
                    VALUES(?,?,?,?,?,?)
                    ON CONFLICT(asset_id) DO UPDATE SET
                      first_seen_ts=MIN(genesis_assets.first_seen_ts,excluded.first_seen_ts),
                      last_seen_ts=MAX(genesis_assets.last_seen_ts,excluded.last_seen_ts),
                      updated_at=excluded.updated_at""",
                    (asset_id, symbol, timestamp, timestamp, row_source, now),
                )
                if delisted:
                    connection.execute(
                        "UPDATE genesis_assets SET delisted=1,updated_at=? WHERE asset_id=?",
                        (now, asset_id),
                    )
                snapshot_date = (row.get("snapshot_date") or "").strip()
                if snapshot_date:
                    rank_value = int(row["rank"]) if row.get("rank") not in (None, "") else None
                    listed = str(row.get("is_listed", "1")).strip().lower() not in {
                        "0", "false", "no", "n"
                    }
                    connection.execute(
                        """INSERT INTO genesis_universe_snapshots
                        (snapshot_date,asset_id,symbol,rank,market_cap,is_listed,source,imported_at)
                        VALUES(?,?,?,?,?,?,?,?)
                        ON CONFLICT(snapshot_date,asset_id,source) DO UPDATE SET
                          rank=excluded.rank,market_cap=excluded.market_cap,
                          is_listed=excluded.is_listed,imported_at=excluded.imported_at""",
                        (snapshot_date, asset_id, symbol, rank_value, market_cap,
                         int(listed), row_source, now),
                    )
                inserted += 1
                timestamps.append(timestamp)
            except Exception as exc:
                rejected += 1
                connection.execute(
                    """INSERT INTO genesis_data_issues
                    (file_name,row_number,source,issue,details,observed_at)
                    VALUES(?,?,?,?,?,?)""",
                    (csv_path.name, line, row_source or None, str(exc),
                     json.dumps(row, ensure_ascii=False), now),
                )

        report = {
            "file": csv_path.name, "source": source or "per-row",
            "timeframe": timeframe, "market_type": market_type,
            "venue": venue, "quote": quote, "start_date": "2015-01-01",
            "rows_read": read, "rows_inserted": inserted,
            "rows_before_2015_skipped": old, "rows_rejected": rejected,
            "first_timestamp": min(timestamps) if timestamps else None,
            "last_timestamp": max(timestamps) if timestamps else None,
        }
        connection.execute(
            """INSERT INTO genesis_import_audit
            (file_name,source,imported_at,rows_read,rows_inserted,
             rows_skipped_before_2015,rows_rejected,first_candle_ts,last_candle_ts,report_json)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (csv_path.name, source or "per-row", now, read, inserted, old, rejected,
             report["first_timestamp"], report["last_timestamp"],
             json.dumps(report, ensure_ascii=False)),
        )
    return report


def main():
    parser = argparse.ArgumentParser(
        description="Import 2015+ historical OHLCV into Storm Genesis"
    )
    parser.add_argument("csv")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--source", required=True)
    parser.add_argument("--timeframe", choices=["1m", "5m", "15m", "1h", "1d"], default="1d")
    parser.add_argument("--market-type", choices=["spot", "linear", "inverse"], default="spot")
    parser.add_argument("--venue", default="AGGREGATED")
    parser.add_argument("--quote", default="USD")
    args = parser.parse_args()
    report = import_csv(
        args.csv, db_path=args.db, source=args.source, market_type=args.market_type,
        venue=args.venue, quote=args.quote, timeframe=args.timeframe,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
