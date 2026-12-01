from __future__ import annotations

import io

import pytest

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

from backend.learning.storm_genesis_orderbook_replay import (
    replay_cross_venue_orderbook_file,
)


NOW = 1_800_000_000_000


def _archive(rows: list[dict]) -> bytes:
    table = pa.Table.from_pylist(rows)
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink, compression="zstd")
    return sink.getvalue().to_pybytes()


def _row(
    *,
    received_ms: int,
    event_ms: int,
    event_type: str,
    side: str,
    price: str,
    quantity: str,
    first: int | None = None,
    final: int | None = None,
    previous: int | None = None,
    last: int | None = None,
) -> dict:
    return {
        "received_time": received_ms * 1_000_000,
        "event_time": event_ms,
        "event_type": event_type,
        "first_update_id": first,
        "final_update_id": final,
        "prev_final_update_id": previous,
        "last_update_id": last,
        "symbol": "BTCUSDT",
        "side": side,
        "price": price,
        "quantity": quantity,
    }


def _file(content: bytes, exchange_id: str = "binance_spot") -> dict:
    return {
        "exchange_id": exchange_id,
        "venue_id": exchange_id.removesuffix("_spot"),
        "source_id": f"cryptohftdata:{exchange_id}:orderbook",
        "sha256": "test-sha256",
        "byte_length": len(content),
        "content": content,
    }


def test_binance_spot_l2_snapshot_and_delta_replay_produces_latest_verified_quote():
    t0 = NOW - 2_000
    rows = [
        _row(received_ms=t0+5, event_ms=t0, event_type="snapshot",
             side="bid", price="99.90", quantity="2.0", final=100, last=100),
        _row(received_ms=t0+5, event_ms=t0, event_type="snapshot",
             side="ask", price="100.10", quantity="3.0", final=100, last=100),
        _row(received_ms=t0+1_005, event_ms=t0+1_000, event_type="update",
             side="bid", price="99.95", quantity="1.5", first=101, final=101),
        _row(received_ms=t0+1_005, event_ms=t0+1_000, event_type="update",
             side="ask", price="100.10", quantity="0", first=101, final=101),
        _row(received_ms=t0+1_005, event_ms=t0+1_000, event_type="update",
             side="ask", price="100.05", quantity="2.5", first=101, final=101),
    ]
    out = replay_cross_venue_orderbook_file(
        _file(_archive(rows)), symbol="BTCUSDT",
        instrument_id="BTCUSDT:SPOT", quote_currency="USDT",
        observed_at_ms=NOW, max_age_ms=5_000,
    )
    assert out["status"] == "available"
    assert out["sequence_integrity"] is True
    assert out["quote"]["venue_id"] == "binance"
    assert out["quote"]["instrument_type"] == "spot"
    assert out["quote"]["bid"] == 99.95
    assert out["quote"]["ask"] == 100.05
    assert out["quote"]["timestamp_ms"] == t0 + 1_000
    assert out["quote"]["available_at_ms"] == t0 + 1_005


def test_bybit_spot_replay_uses_u_chain_not_cross_sequence_seq():
    t0 = NOW - 1_000
    rows = [
        _row(received_ms=t0+2, event_ms=t0, event_type="snapshot",
             side="bid", price="99.0", quantity="1", final=500, last=9_000),
        _row(received_ms=t0+2, event_ms=t0, event_type="snapshot",
             side="ask", price="101.0", quantity="1", final=500, last=9_000),
        _row(received_ms=t0+102, event_ms=t0+100, event_type="update",
             side="bid", price="100.0", quantity="1", first=501, final=501,
             last=9_010),
        _row(received_ms=t0+102, event_ms=t0+100, event_type="update",
             side="ask", price="101.0", quantity="0", first=501, final=501,
             last=9_010),
        _row(received_ms=t0+102, event_ms=t0+100, event_type="update",
             side="ask", price="100.5", quantity="1", first=501, final=501,
             last=9_010),
    ]
    out = replay_cross_venue_orderbook_file(
        _file(_archive(rows), "bybit_spot"), symbol="BTCUSDT",
        instrument_id="BTCUSDT:SPOT", quote_currency="USDT",
        observed_at_ms=NOW, max_age_ms=5_000,
    )
    assert out["status"] == "available"
    assert out["sequence_integrity"] is True
    assert out["quote"]["venue_id"] == "bybit"
    assert out["quote"]["book_sequence"] == 501
    assert out["quote"]["bid"] == 100.0
    assert out["quote"]["ask"] == 100.5


def test_okx_spot_replay_uses_prev_seq_id_even_if_seq_id_rolls_back():
    t0 = NOW - 1_000
    rows = [
        _row(received_ms=t0+2, event_ms=t0, event_type="snapshot",
             side="bid", price="99.0", quantity="1", final=900, last=-1),
        _row(received_ms=t0+2, event_ms=t0, event_type="snapshot",
             side="ask", price="101.0", quantity="1", final=900, last=-1),
        _row(received_ms=t0+102, event_ms=t0+100, event_type="update",
             side="bid", price="100.0", quantity="1", final=50, previous=900, last=900),
        _row(received_ms=t0+102, event_ms=t0+100, event_type="update",
             side="ask", price="101.0", quantity="0", final=50, previous=900, last=900),
        _row(received_ms=t0+102, event_ms=t0+100, event_type="update",
             side="ask", price="100.5", quantity="1", final=50, previous=900, last=900),
    ]
    out = replay_cross_venue_orderbook_file(
        _file(_archive(rows), "okx_spot"), symbol="BTCUSDT",
        instrument_id="BTCUSDT:SPOT", quote_currency="USDT",
        observed_at_ms=NOW, max_age_ms=5_000,
    )
    assert out["status"] == "available"
    assert out["sequence_integrity"] is True
    assert out["quote"]["venue_id"] == "okx"
    assert out["quote"]["book_sequence"] == 50


def test_bitget_spot_replay_uses_pseq_chain_without_assuming_plus_one():
    t0 = NOW - 1_000
    rows = [
        _row(received_ms=t0+2, event_ms=t0, event_type="snapshot",
             side="bid", price="99.0", quantity="1", final=700, last=700),
        _row(received_ms=t0+2, event_ms=t0, event_type="snapshot",
             side="ask", price="101.0", quantity="1", final=700, last=700),
        _row(received_ms=t0+102, event_ms=t0+100, event_type="update",
             side="bid", price="100.0", quantity="1", final=900, previous=700),
        _row(received_ms=t0+102, event_ms=t0+100, event_type="update",
             side="ask", price="101.0", quantity="0", final=900, previous=700),
        _row(received_ms=t0+102, event_ms=t0+100, event_type="update",
             side="ask", price="100.5", quantity="1", final=900, previous=700),
    ]
    out = replay_cross_venue_orderbook_file(
        _file(_archive(rows), "bitget_spot"), symbol="BTCUSDT",
        instrument_id="BTCUSDT:SPOT", quote_currency="USDT",
        observed_at_ms=NOW, max_age_ms=5_000,
    )
    assert out["status"] == "available"
    assert out["sequence_integrity"] is True
    assert out["quote"]["venue_id"] == "bitget"
    assert out["quote"]["book_sequence"] == 900
    assert out["quote"]["bid"] == 100.0
    assert out["quote"]["ask"] == 100.5


def test_bybit_sequence_gap_discards_previous_quote():
    t0 = NOW - 1_000
    rows = [
        _row(received_ms=t0+2, event_ms=t0, event_type="snapshot",
             side="bid", price="99.0", quantity="1", final=500),
        _row(received_ms=t0+2, event_ms=t0, event_type="snapshot",
             side="ask", price="101.0", quantity="1", final=500),
        _row(received_ms=t0+102, event_ms=t0+100, event_type="update",
             side="bid", price="100.0", quantity="1", first=502, final=502),
    ]
    out = replay_cross_venue_orderbook_file(
        _file(_archive(rows), "bybit_spot"), symbol="BTCUSDT",
        instrument_id="BTCUSDT:SPOT", quote_currency="USDT",
        observed_at_ms=NOW, max_age_ms=5_000,
    )
    assert out["status"] == "partial"
    assert out["quote"] is None
    assert out["replay"]["sequence_gaps"] == 1


def test_orderbook_replay_resynchronizes_only_after_a_new_valid_snapshot():
    t0 = NOW - 3_000
    rows = [
        _row(received_ms=t0+2, event_ms=t0, event_type="snapshot",
             side="bid", price="99.0", quantity="1", final=100, last=100),
        _row(received_ms=t0+2, event_ms=t0, event_type="snapshot",
             side="ask", price="101.0", quantity="1", final=100, last=100),
        _row(received_ms=t0+102, event_ms=t0+100, event_type="update",
             side="bid", price="100.0", quantity="1", first=105, final=105),
        _row(received_ms=t0+1_002, event_ms=t0+1_000, event_type="snapshot",
             side="bid", price="100.0", quantity="1", final=200, last=200),
        _row(received_ms=t0+1_002, event_ms=t0+1_000, event_type="snapshot",
             side="ask", price="100.5", quantity="1", final=200, last=200),
        _row(received_ms=t0+1_102, event_ms=t0+1_100, event_type="update",
             side="bid", price="100.1", quantity="1", first=201, final=201),
    ]
    out = replay_cross_venue_orderbook_file(
        _file(_archive(rows)), symbol="BTCUSDT",
        instrument_id="BTCUSDT:SPOT", quote_currency="USDT",
        observed_at_ms=NOW, max_age_ms=5_000,
    )
    assert out["status"] == "available"
    assert out["quote"] is not None
    assert out["quote"]["book_sequence"] == 201
    assert out["sequence_integrity"] is True
    assert out["recovery_required"] is False
    assert out["recovered_after_gap"] is True
    assert out["replay"]["sequence_gaps"] == 1


def test_orderbook_replay_rejects_sequence_gap_and_drops_stale_snapshot_quote():
    t0 = NOW - 1_000
    rows = [
        _row(received_ms=t0+2, event_ms=t0, event_type="snapshot",
             side="bid", price="99.0", quantity="1", final=100, last=100),
        _row(received_ms=t0+2, event_ms=t0, event_type="snapshot",
             side="ask", price="101.0", quantity="1", final=100, last=100),
        _row(received_ms=t0+102, event_ms=t0+100, event_type="update",
             side="bid", price="100.0", quantity="1", first=105, final=105),
    ]
    out = replay_cross_venue_orderbook_file(
        _file(_archive(rows)), symbol="BTCUSDT",
        instrument_id="BTCUSDT:SPOT", quote_currency="USDT",
        observed_at_ms=NOW, max_age_ms=5_000,
    )
    assert out["status"] == "partial"
    assert out["quote"] is None
    assert out["sequence_integrity"] is False
    assert out["replay"]["sequence_gaps"] == 1
