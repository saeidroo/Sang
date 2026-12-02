"""Synthetic end-to-end contract test for the offline Bybit -> Genesis pipeline."""
import csv
import gzip
import sqlite3
import math

from backend.learning.storm_genesis_archive_adapters import normalize_bybit_public_trades
from backend.learning.storm_genesis_bybit_aggregation import aggregate_bybit_trades_to_bars
from backend.learning.storm_genesis_import import import_csv
from backend.learning.storm_genesis_availability_migration import attach_availability_from_csv
from scripts.validate_bybit_archive_e2e import _genesis_diagnostics


DERIVATIVE_HEADERS = [
    "timestamp", "symbol", "side", "size", "price", "tickDirection",
    "trdMatchID", "grossValue", "homeNotional", "foreignNotional", "RPI",
]


def _write_derivative_archive(path, symbol, records):
    with gzip.open(path, "wt", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=DERIVATIVE_HEADERS)
        writer.writeheader()
        for row in records:
            writer.writerow({
                "timestamp": row[0],
                "symbol": symbol,
                "side": row[1],
                "size": row[2],
                "price": row[3],
                "tickDirection": "PlusTick",
                "trdMatchID": row[4],
                "grossValue": "",
                "homeNotional": "",
                "foreignNotional": "",
                "RPI": 0,
            })


def _run_pipeline(tmp_path, *, market_type, symbol, quote, records):
    raw = tmp_path / f"{symbol}.csv.gz"
    normalized = tmp_path / f"{symbol}.trades.csv"
    bars = tmp_path / f"{symbol}.1m.csv"
    db = tmp_path / f"{symbol}.genesis.sqlite3"
    _write_derivative_archive(raw, symbol, records)

    normalized_report = normalize_bybit_public_trades(
        raw, normalized, asset_id="bitcoin", symbol=symbol,
        quote=quote, market_type=market_type,
    )
    assert normalized_report["rows_read"] == len(records)
    assert normalized_report["rows_written"] == len(records)
    assert normalized_report["rows_rejected"] == 0
    assert normalized_report["receive_time_available"] is False
    assert normalized_report["live_network_used"] is False

    aggregation_report = aggregate_bybit_trades_to_bars(
        normalized, bars, timeframe="1m", expected_market_type=market_type,
    )
    assert aggregation_report["trades_accepted"] == len(records)
    assert aggregation_report["trades_rejected"] == 0
    assert aggregation_report["bars_written"] == 1
    assert aggregation_report["pipeline_ready"] is True

    import_report = import_csv(
        bars, db_path=db, source="bybit_public_trade_archive",
        timeframe="1m", market_type=market_type, venue="BYBIT", quote=quote,
    )
    assert import_report["rows_inserted"] == 1
    assert import_report["rows_rejected"] == 0

    metadata_report = attach_availability_from_csv(db, bars)
    assert metadata_report["rows_attached"] == 1
    assert metadata_report["receive_time_available"] is False

    with sqlite3.connect(db) as connection:
        row = connection.execute(
            """SELECT candle_ts, open, high, low, close, volume, source, venue,
                      market_type, quote, trade_count, available_at,
                      availability_model, buy_volume, sell_volume,
                      buy_quantity, sell_quantity, buy_trade_count,
                      sell_trade_count, quantity_unit
               FROM genesis_ohlcv"""
        ).fetchone()
    assert row is not None
    return row


def test_bybit_linear_archive_reaches_genesis_sqlite_with_counts_and_base_volumes(tmp_path):
    row = _run_pipeline(
        tmp_path, market_type="linear", symbol="BTCUSDT", quote="USDT",
        records=[
            ("1590710399.365", "Buy", "0.5", "9572.0", "linear-1"),
            ("1590710399.875", "Sell", "0.25", "9573.0", "linear-2"),
            ("1590710399.950", "Buy", "0.1", "9571.0", "linear-3"),
        ],
    )
    (
        candle_ts, open_price, high, low, close, volume, source, venue,
        market_type, quote, trade_count, available_at, availability_model,
        buy_volume, sell_volume, buy_quantity, sell_quantity, buy_count,
        sell_count, quantity_unit,
    ) = row
    assert candle_ts == 1590710340
    assert (open_price, high, low, close) == (9572.0, 9573.0, 9571.0, 9571.0)
    assert volume == 0.85
    assert (source, venue, market_type, quote) == (
        "bybit_public_trade_archive", "BYBIT", "linear", "USDT"
    )
    assert trade_count == 3
    assert available_at == 1590710400
    assert availability_model == "bar_close_from_execution_timestamp_proxy"
    assert (buy_volume, sell_volume) == (0.6, 0.25)
    assert (buy_quantity, sell_quantity) == (0.6, 0.25)
    assert (buy_count, sell_count) == (2, 1)
    assert quantity_unit == "base_asset"


def test_bybit_inverse_archive_keeps_contract_units_and_nulls_base_volume(tmp_path):
    row = _run_pipeline(
        tmp_path, market_type="inverse", symbol="BTCUSD", quote="USD",
        records=[
            ("1590710399.365", "Buy", "100", "9572.0", "inverse-1"),
            ("1590710399.875", "Sell", "50", "9573.0", "inverse-2"),
        ],
    )
    assert row[5] is None  # genesis_ohlcv.volume must not imply BTC/base volume
    assert row[10] == 2
    assert row[13] is None and row[14] is None
    assert row[15] == 100
    assert row[16] == 50
    assert row[17] == 1 and row[18] == 1
    assert row[19] == "quote_contract_units"


def test_bybit_spot_archive_ms_timestamps_reach_genesis_with_base_volumes(tmp_path):
    raw = tmp_path / "BTCUSDT_spot.csv.gz"
    normalized = tmp_path / "BTCUSDT_spot.trades.csv"
    bars = tmp_path / "BTCUSDT_spot.1m.csv"
    db = tmp_path / "BTCUSDT_spot.genesis.sqlite3"
    with gzip.open(raw, "wt", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=["id", "timestamp", "price", "volume", "side", "rpi"]
        )
        writer.writeheader()
        writer.writerows([
            {"id": "spot-1", "timestamp": 1668038400123, "price": 16000,
             "volume": 0.01, "side": "buy", "rpi": 0},
            {"id": "spot-2", "timestamp": 1668038401123, "price": 16001,
             "volume": 0.02, "side": "sell", "rpi": 1},
        ])

    normalized_report = normalize_bybit_public_trades(
        raw, normalized, asset_id="bitcoin", symbol="BTCUSDT",
        quote="USDT", market_type="spot",
    )
    assert normalized_report["timestamp_unit_in_source"] == "milliseconds"
    assert normalized_report["rows_written"] == 2

    aggregation_report = aggregate_bybit_trades_to_bars(
        normalized, bars, timeframe="1m", expected_market_type="spot",
    )
    assert aggregation_report["trades_accepted"] == 2
    assert aggregation_report["bars_written"] == 1

    import_report = import_csv(
        bars, db_path=db, source="bybit_public_trade_archive",
        timeframe="1m", market_type="spot", venue="BYBIT", quote="USDT",
    )
    assert import_report["rows_inserted"] == 1
    assert import_report["rows_rejected"] == 0
    metadata_report = attach_availability_from_csv(db, bars)
    assert metadata_report["rows_attached"] == 1

    with sqlite3.connect(db) as connection:
        row = connection.execute(
            """SELECT candle_ts, volume, trade_count, available_at,
                      buy_volume, sell_volume, buy_trade_count,
                      sell_trade_count, quantity_unit
               FROM genesis_ohlcv"""
        ).fetchone()
    assert row[0] == int(1668038400 // 60 * 60)
    assert row[1] == 0.03
    assert row[2] == 2
    assert row[3] == row[0] + 60
    assert (row[4], row[5]) == (0.01, 0.02)
    assert (row[6], row[7]) == (1, 1)
    assert row[8] == "base_asset"


def test_bybit_spot_archive_reaches_the_full_genesis_lesson_engine_without_score_activation(tmp_path):
    from backend.learning.storm_genesis_history_reader import load_historical_lesson_payload
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    raw = tmp_path / "BTCUSDT_engine.csv.gz"
    normalized = tmp_path / "BTCUSDT_engine.trades.csv"
    bars = tmp_path / "BTCUSDT_engine.1m.csv"
    db = tmp_path / "BTCUSDT_engine.genesis.sqlite3"
    start_ms = 1668038400000
    record_rows = []
    for index in range(35):
        bucket_ms = start_ms + index * 60_000
        price = 16000.0 + index * 0.25
        record_rows.extend([
            {
                "id": f"engine-{index}-buy", "timestamp": bucket_ms + 100,
                "price": f"{price:.6f}", "volume": "0.01",
                "side": "buy", "rpi": 0,
            },
            {
                "id": f"engine-{index}-sell", "timestamp": bucket_ms + 500,
                "price": f"{price + 0.02:.6f}", "volume": "0.02",
                "side": "sell", "rpi": 0,
            },
        ])
    with gzip.open(raw, "wt", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=["id", "timestamp", "price", "volume", "side", "rpi"]
        )
        writer.writeheader()
        writer.writerows(record_rows)

    normalized_report = normalize_bybit_public_trades(
        raw, normalized, asset_id="bitcoin", symbol="BTCUSDT",
        quote="USDT", market_type="spot",
    )
    assert normalized_report["rows_written"] == 70
    aggregation_report = aggregate_bybit_trades_to_bars(
        normalized, bars, timeframe="1m", expected_market_type="spot",
    )
    assert aggregation_report["bars_written"] == 35
    assert aggregation_report["trades_accepted"] == 70

    import_report = import_csv(
        bars, db_path=db, source="bybit_public_trade_archive",
        timeframe="1m", market_type="spot", venue="BYBIT", quote="USDT",
    )
    assert import_report["rows_inserted"] == 35
    assert import_report["rows_rejected"] == 0
    metadata_report = attach_availability_from_csv(db, bars)
    assert metadata_report["rows_attached"] == 35

    observed_at_ms = start_ms + 35 * 60_000 + 1_000
    loaded = load_historical_lesson_payload(
        db, asset_id="bitcoin", timeframe="1m",
        observed_at_ms=observed_at_ms, quote="USDT",
        market_type="spot", source="bybit_public_trade_archive", venue="BYBIT",
        minimum_returns=2,
    )
    assert loaded["status"] == "available"
    assert loaded["bar_count"] == 35
    assert loaded["gap_count"] == 0
    assert loaded["payload"]["history_input_metadata"]["quantity_unit"] == "base_asset"
    assert loaded["payload"]["foundation_payload"]["interval_ms"] == 60_000
    assert loaded["bars"][0]["trade_count"] == 2
    assert loaded["bars"][0]["taker_buy_base_volume"] == 0.01

    genesis = run_full_genesis_evidence(loaded["payload"])
    assert genesis["status"] == "shadow_only"
    assert genesis["mode"] == "SHADOW_ONLY"
    assert genesis["lesson_1_to_5"]["normalization"]["status"] == "available"
    assert genesis["lesson_1_to_5"]["lesson_4_volume_quality"]["status"] == "available"
    diagnostics = _genesis_diagnostics(genesis)
    expected_stage_lessons = {
        "01_05": {str(i) for i in range(1, 6)},
        "06_10": {str(i) for i in range(6, 11)},
        "11_15": {str(i) for i in range(11, 16)},
        "16_19": {str(i) for i in range(16, 20)},
        "21_24": {str(i) for i in range(21, 25)},
        "26_29": {str(i) for i in range(26, 30)},
        "31_35": {str(i) for i in range(31, 36)},
        "36_40": {str(i) for i in range(36, 41)},
        "41_45": {str(i) for i in range(41, 46)},
        "46_50": {str(i) for i in range(46, 51)},
        "51_55": {str(i) for i in range(51, 56)},
        "56_60": {str(i) for i in range(56, 61)},
        "61_64": {str(i) for i in range(61, 65)},
    }
    for group, expected_ids in expected_stage_lessons.items():
        assert set(diagnostics["lesson_groups"][group]["lessons"]) == expected_ids
    assert diagnostics["lesson_20_checkpoint"]["status"] == "available"
    assert diagnostics["lesson_30_integration_audit"]["status"] in {"available", "partial"}
    lesson_4 = diagnostics["lesson_groups"]["01_05"]["lesson_4_volume_flow"]
    assert lesson_4["latest_trade_count"] == 2
    assert lesson_4["latest_taker_buy_base_volume"] == 0.01
    assert math.isclose(lesson_4["latest_taker_sell_base_volume"], 0.02, rel_tol=0.0, abs_tol=1e-12)
    assert lesson_4["taker_sell_volume_source"] == "provided"
    assert lesson_4["explicit_taker_sell_volume_coverage"] == 1.0
    assert lesson_4["latest_buy_trade_count"] == 1
    assert lesson_4["latest_sell_trade_count"] == 1
    assert lesson_4["buy_sell_trade_count_coverage"] == 1.0
    assert lesson_4["buy_sell_trade_count_component_status"] == "available"
    assert lesson_4["trade_count_component_status"] == "available"
    assert lesson_4["taker_flow_component_status"] == "available"
    score_gate = diagnostics["lesson_25_consensus_gate"]
    assert score_gate["decision_readiness"] == "BLOCKED_SCORING_NOT_CALIBRATED"
    assert score_gate["data_quality_gate"]["lesson_15_passed"] is True
    assert score_gate["lesson_statuses"]["15"]["time_valid"] is True
    assert "LESSON_15_DATA_QUALITY_GATE_NOT_PASSED" not in score_gate["reason_codes"]
    assert "SCORING_NOT_CALIBRATED_OR_OUT_OF_SAMPLE_VALIDATED" in score_gate["reason_codes"]
    assert diagnostics["safety"]["real_orders_enabled"] is False
    assert genesis["genesis_score"] is None
    assert genesis["verdict"] == "UNKNOWN"
    assert genesis["real_orders_enabled"] is False
    assert genesis["affects_radar_membership"] is False
    assert genesis["affects_radar_order"] is False
    assert genesis["affects_radar_rank"] is False
