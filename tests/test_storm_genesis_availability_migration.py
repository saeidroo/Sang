import csv
import sqlite3

import pytest

from backend.learning.storm_genesis_availability_migration import (
    attach_availability_from_csv,
    migrate_availability_columns,
)


def _make_db(path):
    with sqlite3.connect(path) as con:
        con.execute("""CREATE TABLE genesis_ohlcv (
            asset_id TEXT, symbol TEXT, timeframe TEXT, candle_ts REAL,
            source TEXT, venue TEXT, market_type TEXT, quote TEXT,
            open REAL, high REAL, low REAL, close REAL, volume REAL
        )""")
        con.execute("""INSERT INTO genesis_ohlcv
            (asset_id,symbol,timeframe,candle_ts,source,venue,market_type,quote)
            VALUES('bitcoin','BTCUSDT','1m',1420070400,
                   'binance_vision','BINANCE','spot','USDT')""")


def _make_csv(path, *, asset_id="bitcoin"):
    fields = ["asset_id", "symbol", "timestamp", "timeframe", "source", "venue",
              "market_type", "quote", "trade_count", "available_at", "availability_model", "buy_volume", "sell_volume", "buy_quantity", "sell_quantity", "buy_trade_count", "sell_trade_count", "quantity_unit"]
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerow({
            "asset_id": asset_id, "symbol": "BTCUSDT", "timestamp": 1420070400,
            "timeframe": "1m", "source": "binance_vision", "venue": "BINANCE",
            "market_type": "spot", "quote": "USDT", "trade_count": 100,
            "available_at": 1420070460, "availability_model": "exchange_candle_close_timestamp",
            "buy_volume": 4.5, "sell_volume": 8.0, "buy_quantity": 4.5, "sell_quantity": 8.0, "buy_trade_count": 40,
            "sell_trade_count": 60, "quantity_unit": "base_asset",
        })


def test_migration_is_additive_and_idempotent(tmp_path):
    db = tmp_path / "genesis.sqlite3"
    _make_db(db)
    first = migrate_availability_columns(db)
    second = migrate_availability_columns(db)
    assert set(first["columns_added"]) == {"trade_count", "available_at", "availability_model", "buy_volume", "sell_volume", "buy_quantity", "sell_quantity", "buy_trade_count", "sell_trade_count", "quantity_unit"}
    assert second["columns_added"] == []
    with sqlite3.connect(db) as con:
        columns = {row[1] for row in con.execute("PRAGMA table_info(genesis_ohlcv)")}
    assert {"trade_count", "available_at", "availability_model", "buy_volume", "sell_volume", "buy_quantity", "sell_quantity", "buy_trade_count", "sell_trade_count", "quantity_unit"} <= columns


def test_attaches_row_level_availability_to_exact_imported_candle(tmp_path):
    db, csv_path = tmp_path / "genesis.sqlite3", tmp_path / "normalized.csv"
    _make_db(db)
    _make_csv(csv_path)
    report = attach_availability_from_csv(db, csv_path)
    assert report["rows_attached"] == 1
    with sqlite3.connect(db) as con:
        row = con.execute(
            "SELECT trade_count, available_at, availability_model, buy_volume, sell_volume, buy_quantity, sell_quantity, buy_trade_count, sell_trade_count, quantity_unit FROM genesis_ohlcv"
        ).fetchone()
    assert row == (100, 1420070460.0, "exchange_candle_close_timestamp", 4.5, 8.0, 4.5, 8.0, 40, 60, "base_asset")


def test_unmatched_candle_fails_without_partial_updates(tmp_path):
    db, csv_path = tmp_path / "genesis.sqlite3", tmp_path / "normalized.csv"
    _make_db(db)
    _make_csv(csv_path, asset_id="unknown_asset")
    with pytest.raises(ValueError, match="expected_one_db_match_got_0"):
        attach_availability_from_csv(db, csv_path)
    with sqlite3.connect(db) as con:
        row = con.execute(
            "SELECT trade_count, available_at, availability_model, buy_volume, sell_volume, buy_quantity, sell_quantity, buy_trade_count, sell_trade_count, quantity_unit FROM genesis_ohlcv"
        ).fetchone()
    assert row == (None, None, None, None, None, None, None, None, None, None)


def test_rejects_availability_before_candle_time(tmp_path):
    db, csv_path = tmp_path / "genesis.sqlite3", tmp_path / "normalized.csv"
    _make_db(db)
    _make_csv(csv_path)
    text = csv_path.read_text(encoding="utf-8").replace("1420070460", "1420070399")
    csv_path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="invalid_availability_metadata"):
        attach_availability_from_csv(db, csv_path)


def test_rejects_mismatched_side_trade_counts_and_rolls_back(tmp_path):
    db, csv_path = tmp_path / "genesis.sqlite3", tmp_path / "normalized.csv"
    _make_db(db)
    _make_csv(csv_path)
    text = csv_path.read_text(encoding="utf-8").replace(",40,60,base_asset", ",40,59,base_asset")
    csv_path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="side_trade_count_mismatch"):
        attach_availability_from_csv(db, csv_path)
    with sqlite3.connect(db) as con:
        row = con.execute(
            "SELECT trade_count, available_at, buy_volume, sell_volume FROM genesis_ohlcv"
        ).fetchone()
    assert row == (None, None, None, None)


def test_empty_metadata_file_is_not_reported_as_success(tmp_path):
    db, csv_path = tmp_path / "genesis.sqlite3", tmp_path / "empty.csv"
    _make_db(db)
    _make_csv(csv_path)
    header = csv_path.read_text(encoding="utf-8").splitlines()[0]
    csv_path.write_text(header + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="normalized_csv_has_no_candles"):
        attach_availability_from_csv(db, csv_path)
