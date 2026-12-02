import csv
from pathlib import Path

import pytest

from scripts.validate_bybit_archive_e2e import (
    _attach_binance_bookdepth_evidence,
    _load_binance_bookdepth_rows,
    _next_utc_day_end_ms,
    _validate_bookdepth_identity,
)


def test_load_binance_bookdepth_csv_preserves_published_fields(tmp_path: Path):
    path = tmp_path / "BTCUSDT-bookDepth-2025-06-02.csv"
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=["timestamp", "percentage", "depth", "notional"]
        )
        writer.writeheader()
        writer.writerows([
            {"timestamp": 1748822400000, "percentage": -1.0, "depth": 10, "notional": 1000},
            {"timestamp": 1748822400000, "percentage": 1.0, "depth": 9, "notional": 900},
        ])

    rows = _load_binance_bookdepth_rows(path)
    assert len(rows) == 2
    assert rows[0]["timestamp"] == "1748822400000"
    assert rows[0]["percentage"] == "-1.0"
    assert rows[1]["notional"] == "900"


def test_load_binance_bookdepth_rejects_missing_schema_and_empty_archive(tmp_path: Path):
    missing = tmp_path / "missing.csv"
    missing.write_text("timestamp,depth,notional\n1,2,3\n", encoding="utf-8")
    with pytest.raises(ValueError, match="required_columns_missing"):
        _load_binance_bookdepth_rows(missing)

    empty = tmp_path / "empty.csv"
    empty.write_text("timestamp,percentage,depth,notional\n", encoding="utf-8")
    with pytest.raises(ValueError, match="archive_empty"):
        _load_binance_bookdepth_rows(empty)


def test_next_day_end_cutoff_is_utc_and_conservative():
    # The daily archive is only treated as available by the end of the next UTC day.
    assert _next_utc_day_end_ms("2025-06-02") == 1748995199999


def test_bookdepth_evidence_is_attached_to_advanced_lesson13_with_provenance():
    payload = {
        "advanced_payload": {"bars": []},
        "history_input_metadata": {"source_id": "bybit_public_trade_archive"},
    }
    rows = [
        {"timestamp": "1748822400000", "percentage": -1.0, "depth": "10", "notional": "1000"},
        {"timestamp": "1748822400000", "percentage": 1.0, "depth": "9", "notional": "900"},
    ]
    _attach_binance_bookdepth_evidence(
        payload, rows, symbol="BTCUSDT", quote="USDT",
        archive_available_at_ms=1748995199999,
        archive_sha256="a" * 64, archive_date="2025-06-02",
    )

    advanced = payload["advanced_payload"]
    assert advanced["bookdepth_rows"] == rows
    assert advanced["bookdepth_source_id"] == "binance_vision_bookdepth:BTCUSDT:um:2025-06-02"
    assert advanced["bookdepth_archive_available_at_ms"] == 1748995199999
    metadata = payload["history_input_metadata"]["binance_bookdepth_archive"]
    assert metadata["availability_model"] == "next_utc_day_end_conservative_publication_proxy"
    assert metadata["raw_l2_price_levels_present"] is False
    assert metadata["spread_inferred"] is False



def test_bookdepth_identity_must_match_bybit_instrument_and_quote():
    _validate_bookdepth_identity(
        bybit_symbol="BTCUSDT", bybit_quote="USDT",
        bookdepth_symbol="btcusdt", bookdepth_quote="usdt",
    )

    with pytest.raises(ValueError, match="symbol_must_match"):
        _validate_bookdepth_identity(
            bybit_symbol="BTCUSDT", bybit_quote="USDT",
            bookdepth_symbol="ETHUSDT", bookdepth_quote="USDT",
        )

    with pytest.raises(ValueError, match="quote_must_match"):
        _validate_bookdepth_identity(
            bybit_symbol="BTCUSDT", bybit_quote="USDT",
            bookdepth_symbol="BTCUSDT", bookdepth_quote="USD",
        )

    with pytest.raises(ValueError, match="fields_required"):
        _validate_bookdepth_identity(
            bybit_symbol="BTCUSDT", bybit_quote="USDT",
            bookdepth_symbol="", bookdepth_quote="USDT",
        )
