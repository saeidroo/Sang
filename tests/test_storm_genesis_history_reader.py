"""Read-only, point-in-time SQLite to Genesis lesson payload contract tests."""
import sqlite3

from backend.learning.storm_genesis_import import init_db
from backend.learning.storm_genesis_availability_migration import migrate_availability_columns
from backend.learning.storm_genesis_history_reader import load_historical_lesson_payload

START = 1_600_000_020  # aligned minute boundary


def _db(path):
    init_db(path)
    migrate_availability_columns(path)
    return path


def _insert(
    con, *, asset="bitcoin", symbol="BTCUSDT", timestamp=START,
    source="bybit_public_trade_archive", venue="BYBIT", quote="USDT",
    market="spot", volume=0.03, trade_count=2, buy_volume=0.01,
    sell_volume=0.02, buy_quantity=None, sell_quantity=None,
    buy_count=1, sell_count=1, unit="base_asset", timeframe="1m",
    available_at=None, availability_model="bar_close_from_execution_timestamp_proxy",
):
    step = {"1m": 60, "1d": 86400}[timeframe]
    open_price = 100.0 + (timestamp - START) / step * 0.1
    close_price = open_price + 0.02
    con.execute(
        """INSERT INTO genesis_ohlcv
        (asset_id,symbol,timeframe,candle_ts,open,high,low,close,volume,
         source,venue,market_type,quote,imported_at,trade_count,available_at,
         availability_model,buy_volume,sell_volume,buy_quantity,sell_quantity,
         buy_trade_count,sell_trade_count,quantity_unit)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            asset, symbol, timeframe, timestamp, open_price,
            close_price + 0.01, open_price - 0.01, close_price, volume,
            source, venue, market, quote, timestamp,
            trade_count, available_at if available_at is not None else timestamp + step,
            availability_model, buy_volume, sell_volume,
            buy_volume if buy_quantity is None else buy_quantity,
            sell_volume if sell_quantity is None else sell_quantity,
            buy_count, sell_count, unit,
        ),
    )


def test_reader_selects_one_source_venue_and_maps_base_trade_metadata(tmp_path):
    db = _db(tmp_path / "history.sqlite3")
    with sqlite3.connect(db) as con:
        for i in range(3):
            _insert(con, timestamp=START + i * 60)
        for i in range(2):
            _insert(
                con, timestamp=START + i * 60,
                source="other_provider", venue="OTHER",
            )
        _insert(
            con, timestamp=START, source="legacy_provider", venue="OLD",
            availability_model="unknown",
        )

    result = load_historical_lesson_payload(
        db, asset_id="bitcoin", timeframe="1m",
        observed_at_ms=(START + 180) * 1000,
        quote="usdt", market_type="spot",
    )
    assert result["status"] == "available"
    assert result["lesson_execution_allowed"] is True
    assert result["rows_missing_availability_across_unselected_streams"] == 1
    assert result["bar_count"] == 3
    assert (result["source_id"], result["venue"]) == (
        "bybit_public_trade_archive", "BYBIT"
    )
    first = result["bars"][0]
    assert first["open_time_ms"] == START * 1000
    assert first["close_time_ms"] == (START + 60) * 1000
    assert first["available_at_ms"] == (START + 60) * 1000
    assert first["trade_count"] == 2
    assert first["taker_buy_base_volume"] == 0.01
    assert first["taker_sell_base_volume"] == 0.02
    assert first["buy_trade_count"] == first["sell_trade_count"] == 1
    assert first["quantity_unit"] == "base_asset"
    assert result["payload"]["history_input_metadata"]["source_venue_mixing"] is False
    assert result["payload"]["history_input_metadata"]["point_in_time_filter_applied"] is True


def test_reader_excludes_rows_not_available_at_historical_cutoff(tmp_path):
    db = _db(tmp_path / "history.sqlite3")
    with sqlite3.connect(db) as con:
        _insert(con, timestamp=START)
        _insert(
            con, timestamp=START + 60,
            available_at=START + 120,
        )

    result = load_historical_lesson_payload(
        db, asset_id="bitcoin", timeframe="1m",
        observed_at_ms=(START + 90) * 1000, quote="USDT",
    )
    assert result["status"] == "available"
    assert result["bar_count"] == 1
    assert result["rows_not_yet_available"] == 1
    assert result["bars"][0]["open_time_ms"] == START * 1000


def test_reader_preserves_gaps_instead_of_filling_them(tmp_path):
    db = _db(tmp_path / "history.sqlite3")
    with sqlite3.connect(db) as con:
        _insert(con, timestamp=START)
        _insert(con, timestamp=START + 120)

    result = load_historical_lesson_payload(
        db, asset_id="bitcoin", timeframe="1m",
        observed_at_ms=(START + 180) * 1000, quote="USDT",
    )
    assert result["status"] == "partial"
    assert result["bar_count"] == 2
    assert result["gap_count"] == 1
    assert result["gaps"][0]["missing_intervals"] == 1
    assert result["payload"] is None
    assert result["lesson_execution_allowed"] is False


def test_reader_requires_exact_market_unit_and_blocks_inverse_contracts(tmp_path):
    db = _db(tmp_path / "history.sqlite3")
    with sqlite3.connect(db) as con:
        _insert(con, unit="quote_contract_units")

    bad_unit = load_historical_lesson_payload(
        db, asset_id="bitcoin", timeframe="1m",
        observed_at_ms=(START + 120) * 1000, quote="USDT",
    )
    inverse = load_historical_lesson_payload(
        db, asset_id="bitcoin", timeframe="1m",
        observed_at_ms=(START + 120) * 1000, quote="USD",
        market_type="inverse",
    )
    assert bad_unit["status"] == "invalid_history"
    assert inverse["status"] == "unsupported_quantity_unit"
    assert inverse["genesis_score"] is None
    assert inverse["verdict"] == "UNKNOWN"


def test_reader_fails_closed_when_availability_migration_is_missing(tmp_path):
    db = tmp_path / "old.sqlite3"
    with sqlite3.connect(db) as con:
        con.execute("""CREATE TABLE genesis_ohlcv(
            id INTEGER PRIMARY KEY, asset_id TEXT, symbol TEXT, timeframe TEXT,
            candle_ts REAL, open REAL, high REAL, low REAL, close REAL,
            volume REAL, source TEXT, venue TEXT, market_type TEXT, quote TEXT
        )""")
    result = load_historical_lesson_payload(
        db, asset_id="bitcoin", timeframe="1m",
        observed_at_ms=(START + 120) * 1000, quote="USDT",
    )
    assert result["status"] == "availability_schema_missing"
    assert "available_at" in result["missing_columns"]


def test_reader_marks_unavailable_legacy_rows_as_partial_not_complete(tmp_path):
    db = _db(tmp_path / "history.sqlite3")
    with sqlite3.connect(db) as con:
        _insert(con, timestamp=START)
        _insert(
            con, timestamp=START + 60,
            availability_model="unknown",
        )
    result = load_historical_lesson_payload(
        db, asset_id="bitcoin", timeframe="1m",
        observed_at_ms=(START + 180) * 1000, quote="USDT",
    )
    assert result["status"] == "partial"
    assert result["bar_count"] == 1
    assert result["rows_missing_availability"] == 1
    assert result["payload"] is None
    assert result["lesson_execution_allowed"] is False
    assert result["history_input_metadata"]["receive_time_available"] is False


def test_reader_rejects_base_quantity_disagreement_even_after_metadata_attachment(tmp_path):
    db = _db(tmp_path / "history.sqlite3")
    with sqlite3.connect(db) as con:
        _insert(con, buy_quantity=0.005, sell_quantity=0.02)
    result = load_historical_lesson_payload(
        db, asset_id="bitcoin", timeframe="1m",
        observed_at_ms=(START + 120) * 1000, quote="USDT",
    )
    assert result["status"] == "invalid_history"
    assert result["rejected_rows"] == 1
    assert result["issues_sample"][0]["reason"] == "side_quantity_mismatch"


def test_reader_rejects_unregistered_availability_model_even_with_plausible_timestamp(tmp_path):
    db = _db(tmp_path / "history.sqlite3")
    with sqlite3.connect(db) as con:
        _insert(
            con, availability_model="some_unverified_timestamp_claim",
        )
    result = load_historical_lesson_payload(
        db, asset_id="bitcoin", timeframe="1m",
        observed_at_ms=(START + 120) * 1000, quote="USDT",
    )
    assert result["status"] == "no_point_in_time_rows"
    assert result["rows_missing_availability"] == 1
    assert result["payload"] is None


def test_reader_1d_payload_runs_through_full_genesis_lesson26(tmp_path):
    from backend.learning.storm_genesis_consensus import run_full_genesis_evidence

    db = _db(tmp_path / "daily-history.sqlite3")
    daily_start = 1_609_459_200  # 2021-01-01 00:00:00 UTC
    day = 86_400
    for index in range(21):
        opened = daily_start + index * day
        with sqlite3.connect(db) as con:
            _insert(
                con, timestamp=opened, timeframe="1d",
                available_at=opened + day,
                availability_model="candle_close_utc",
            )

    observed_at_ms = (daily_start + 21 * day) * 1000
    history = load_historical_lesson_payload(
        db, asset_id="bitcoin", timeframe="1d",
        observed_at_ms=observed_at_ms, quote="USDT", market_type="spot",
    )
    assert history["status"] == "available"
    assert history["bar_count"] == 21
    engine_payload = dict(history["payload"])
    assert "lesson26_daily_history" in engine_payload
    lesson26_history = engine_payload["lesson26_daily_history"]
    assert lesson26_history["status"] == "available"
    assert lesson26_history["timeframe"] == "1d"
    assert lesson26_history["live_network_used"] is False
    assert lesson26_history["source_venue_mixing"] is False
    assert lesson26_history["evidence_identity_mode"] == (
        "derived_from_verified_source_venue_asset_timeframe_open_time"
    )
    assert len({bar["evidence_id"] for bar in lesson26_history["bars"]}) == 21

    split_boundary_ms = (daily_start + 20 * day) * 1000
    engine_payload.update({
        "lesson26_training_cutoff_time_ms": split_boundary_ms,
        "lesson26_evaluation_start_time_ms": split_boundary_ms,
        "previous_day_training_policy": {
            "min_samples": 20, "min_rule_samples": 3,
        },
    })
    output = run_full_genesis_evidence(engine_payload)
    lesson26 = output["lesson_26_to_29"]["lessons"]["26"]
    consensus_candles = output["consensus"]["previous_day_candle_evidence"]
    lesson30_candles = output["lesson_30_final_integration_audit"][
        "previous_day_candle_learning"
    ]

    assert lesson26["status"] == "available"
    assert lesson26["training_sample_count"] == 20
    assert lesson26["matched_observation_count"] == 1
    assert lesson26["matched_rule_ids"]
    assert consensus_candles["both_components_usable"] is True
    assert lesson30_candles["status"] == "available"
    assert lesson30_candles["training_sample_count"] == 20
    assert lesson30_candles["daily_bar_count"] == 1
    assert output["genesis_score"] is None
    assert output["verdict"] == "UNKNOWN"
    assert output["real_orders_enabled"] is False


def test_reader_does_not_expose_lesson26_payload_for_partial_1d_history(tmp_path):
    db = _db(tmp_path / "partial-daily-history.sqlite3")
    daily_start = 1_609_459_200
    day = 86_400
    with sqlite3.connect(db) as con:
        _insert(
            con, timestamp=daily_start, timeframe="1d",
            available_at=daily_start + day,
            availability_model="candle_close_utc",
        )
        _insert(
            con, timestamp=daily_start + 2 * day, timeframe="1d",
            available_at=daily_start + 3 * day,
            availability_model="candle_close_utc",
        )
    history = load_historical_lesson_payload(
        db, asset_id="bitcoin", timeframe="1d",
        observed_at_ms=(daily_start + 3 * day) * 1000,
        quote="USDT", market_type="spot",
    )
    assert history["status"] == "partial"
    assert history["payload"] is None
    assert history["lesson_execution_allowed"] is False
