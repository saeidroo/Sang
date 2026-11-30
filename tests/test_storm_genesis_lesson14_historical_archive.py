"""Point-in-time smoke replay against public historical Binance Futures archives.

The provider's liquidation stream is sampled by Binance (at most one snapshot
per symbol per second). This test deliberately keeps that limitation visible
and expects Genesis to abstain rather than claim a complete market census.
"""
from __future__ import annotations

import hashlib
import os
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pyarrow.parquet as pq

from backend.learning.storm_genesis_advanced import analyze_leverage_liquidation_cascade


ARCHIVE_DIR = Path(os.environ.get("STORM_GENESIS_L14_ARCHIVE_DIR", "/tmp/storm-genesis-lesson14"))
INSTRUMENT = "BTCUSDT-PERP"
QUOTE = "USDT"
HOUR_START_MS = 1_788_350_400_000  # 2026-09-02 12:00:00 UTC
HOUR_END_MS = HOUR_START_MS + 60 * 60 * 1000


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parquet_rows(name: str) -> list[dict]:
    path = ARCHIVE_DIR / name
    assert path.is_file() and path.stat().st_size > 0, f"missing archive: {path}"
    return pq.read_table(path).to_pylist()


def _to_decimal(value) -> Decimal | None:
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() and number > 0 else None


def _liquidation_events(rows: list[dict]) -> list[dict]:
    out = []
    for row in rows:
        if row.get("symbol") != "BTCUSDT":
            continue
        stamp = row.get("event_time")
        received = row.get("received_time")
        quantity = _to_decimal(row.get("filled_quantity") or row.get("quantity"))
        price = _to_decimal(row.get("average_price") or row.get("price"))
        if not isinstance(stamp, int) or not isinstance(received, int):
            continue
        if quantity is None or price is None:
            continue
        notional = quantity * price
        if not notional.is_finite() or notional <= 0:
            continue
        side_raw = str(row.get("side", "")).upper()
        side = "short" if side_raw == "BUY" else "long" if side_raw == "SELL" else "unknown"
        fingerprint = "|".join(
            str(row.get(key, "")) for key in (
                "event_time", "trade_time", "side", "price",
                "average_price", "quantity", "filled_quantity",
            )
        )
        event_id = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()
        out.append({
            "event_id": event_id,
            "timestamp_ms": stamp,
            "available_at_ms": received // 1_000_000,
            "instrument_id": INSTRUMENT,
            "notional": float(notional),
            "unit": QUOTE,
            "side": side,
            "source": "cryptohftdata:binance_futures",
        })
    return out


def _open_interest(rows: list[dict], observed_at_ms: int) -> list[dict]:
    normalized = []
    for row in rows:
        if row.get("symbol") != "BTCUSDT":
            continue
        stamp = row.get("timestamp")
        received = row.get("received_time")
        value = _to_decimal(row.get("sum_open_interest"))
        if not isinstance(stamp, int) or not isinstance(received, int) or value is None:
            continue
        available = received // 1_000_000
        if stamp > observed_at_ms or available > observed_at_ms:
            continue
        normalized.append({
            "timestamp_ms": stamp,
            "available_at_ms": available,
            "instrument_id": INSTRUMENT,
            "value": float(value),
            "unit": "BTC",
        })
    normalized.sort(key=lambda item: (item["timestamp_ms"], item["available_at_ms"]))
    # A duplicate timestamp is ambiguous for a point-in-time OI change.
    deduplicated = []
    previous = None
    for row in normalized:
        if row["timestamp_ms"] == previous:
            continue
        deduplicated.append(row)
        previous = row["timestamp_ms"]
    return deduplicated


def _orderbook_liquidity_snapshots(path: Path) -> list[dict]:
    """Replay Binance L2 snapshot/delta messages; discard state after a sequence gap."""
    required = {
        "received_time", "event_time", "event_type", "first_update_id",
        "final_update_id", "prev_final_update_id", "last_update_id",
        "side", "price", "quantity",
    }
    parquet = pq.ParquetFile(path)
    assert required.issubset(set(parquet.schema.names))

    bids: dict[float, float] = {}
    asks: dict[float, float] = {}
    last_update_id = None
    book_valid = False
    pending_key = None
    pending_rows = []
    samples = []
    sampled_minute = None
    sequence_gaps = 0

    def as_int(value):
        return int(value) if value is not None else None

    def flush_message():
        nonlocal bids, asks, last_update_id, book_valid, sampled_minute, sequence_gaps
        if not pending_rows:
            return
        meta = pending_key
        (event_type, event_time, received_time, first_id, final_id, previous_id, snapshot_id) = meta
        if event_time is None or received_time is None:
            book_valid = False
            return

        if event_type == "snapshot":
            bids, asks = {}, {}
            for side, price, quantity in pending_rows:
                target = bids if side == "bid" else asks if side == "ask" else None
                if target is None:
                    book_valid = False
                    return
                if quantity == 0:
                    target.pop(price, None)
                elif price > 0 and quantity > 0:
                    target[price] = quantity
                else:
                    book_valid = False
                    return
            last_update_id = snapshot_id if snapshot_id is not None else final_id
            book_valid = bool(bids and asks and last_update_id is not None)
        elif event_type == "update":
            if not book_valid:
                return
            if (previous_id is None or last_update_id is None
                    or previous_id != last_update_id
                    or first_id is None or final_id is None
                    or final_id < first_id or final_id <= last_update_id):
                book_valid = False
                sequence_gaps += 1
                return
            for side, price, quantity in pending_rows:
                target = bids if side == "bid" else asks if side == "ask" else None
                if target is None or price <= 0 or quantity < 0:
                    book_valid = False
                    return
                if quantity == 0:
                    target.pop(price, None)
                else:
                    target[price] = quantity
            last_update_id = final_id
        else:
            book_valid = False
            return

        minute = event_time // 60_000
        if not book_valid or minute == sampled_minute:
            return
        best_bid = max(bids) if bids else None
        best_ask = min(asks) if asks else None
        if best_bid is None or best_ask is None or best_bid <= 0 or best_ask <= best_bid:
            book_valid = False
            return
        mid = (best_bid + best_ask) / 2.0
        spread_bps = (best_ask - best_bid) / mid * 10_000.0
        bid_depth = sum(price * qty for price, qty in bids.items() if price >= mid * 0.99)
        ask_depth = sum(price * qty for price, qty in asks.items() if price <= mid * 1.01)
        depth_quote = bid_depth + ask_depth
        if spread_bps <= 0 or depth_quote <= 0:
            book_valid = False
            return
        samples.append({
            "timestamp_ms": event_time,
            "available_at_ms": received_time // 1_000_000,
            "instrument_id": INSTRUMENT,
            "quote_currency": QUOTE,
            "spread_bps": spread_bps,
            "depth_quote": depth_quote,
        })
        sampled_minute = minute

    columns = [
        "received_time", "event_time", "event_type", "first_update_id",
        "final_update_id", "prev_final_update_id", "last_update_id",
        "side", "price", "quantity",
    ]
    for batch in parquet.iter_batches(batch_size=100_000, columns=columns):
        values = batch.to_pydict()
        count = batch.num_rows
        for index in range(count):
            row = {name: values[name][index] for name in columns}
            key = (
                row["event_type"], as_int(row["event_time"]), as_int(row["received_time"]),
                as_int(row["first_update_id"]), as_int(row["final_update_id"]),
                as_int(row["prev_final_update_id"]), as_int(row["last_update_id"]),
            )
            if pending_key is not None and key != pending_key:
                flush_message()
                pending_rows = []
            pending_key = key
            try:
                price = float(row["price"])
                quantity = float(row["quantity"])
            except (TypeError, ValueError):
                book_valid = False
                continue
            pending_rows.append((row["side"], price, quantity))
    flush_message()

    return samples, sequence_gaps


def test_lesson14_real_binance_historical_archive_replay_is_fail_closed():
    liquidation_path = ARCHIVE_DIR / "BTCUSDT_liquidations.parquet"
    oi_path = ARCHIVE_DIR / "BTCUSDT_open_interest.parquet"
    book_path = ARCHIVE_DIR / "BTCUSDT_orderbook.parquet"
    for path in (liquidation_path, oi_path, book_path):
        assert path.is_file() and path.stat().st_size > 0
        print(f"{path.name} sha256={_sha256(path)} size={path.stat().st_size}")

    liquidation_raw = _parquet_rows(liquidation_path.name)
    oi_path = ARCHIVE_DIR / "BTCUSDT_open_interest_13.parquet"
    oi_raw = _parquet_rows(oi_path.name)
    events = _liquidation_events(liquidation_raw)
    assert events, "the archived hour must contain actual BTCUSDT liquidation records"

    oi_receive_times = [
        row["received_time"] // 1_000_000
        for row in oi_raw
        if row.get("symbol") == "BTCUSDT" and isinstance(row.get("received_time"), int)
    ]
    assert oi_receive_times, "the OI archive has no receipt timestamps"
    observed_at_ms = max(oi_receive_times)
    assert HOUR_END_MS <= observed_at_ms <= HOUR_END_MS + 15 * 60_000
    oi = _open_interest(oi_raw, observed_at_ms)
    assert len(oi) >= 2, "historical OI series is too short for a change calculation"

    liquidity, sequence_gaps = _orderbook_liquidity_snapshots(book_path)
    print(f"sequence_gaps_recovered_by_next_snapshot={sequence_gaps}")
    liquidity = [
        row for row in liquidity
        if HOUR_START_MS <= row["timestamp_ms"] <= observed_at_ms
    ]
    assert len(liquidity) >= 4, "sequence-safe historical orderbook snapshots are insufficient"

    out = analyze_leverage_liquidation_cascade(
        events, oi, liquidity, observed_at_ms=observed_at_ms,
        instrument_id=INSTRUMENT, quote_currency=QUOTE,
        event_feed_quality={
            # We do not certify that the sampled exchange feed is a full market census.
            "is_complete": False,
            "coverage_start_ms": HOUR_START_MS,
            "available_at_ms": observed_at_ms,
            "source": "cryptohftdata:binance_futures",
            "is_sampled": True,
            "covers_all_market_liquidations": False,
        },
        cascade_policy={
            "liquidation_robust_z_min": 3.0,
            "spread_ratio_min": 1.5,
            "depth_ratio_max": 0.8,
        },
        window_ms=600_000,
        baseline_windows=5,
        min_oi_drop_pct=0.5,
        max_age_ms=600_000,
        min_liquidity_baseline_samples=3,
        min_liquidity_baseline_span_ms=120_000,
        max_liquidity_snapshot_gap_ms=120_000,
    )

    assert out["status"] == "partial"
    assert out["liquidation_window"]["source_feed_is_sampled"] is True
    assert out["liquidation_window"]["covers_all_market_liquidations"] is False
    assert out["liquidation_window"]["feed_capture_complete"] is False
    assert out["open_interest"]["sample_count"] >= 2
    assert out["liquidity"]["sample_count"] >= 4
    assert out["liquidity"]["spread_ratio"] is not None
    assert out["liquidity"]["depth_ratio"] is not None
    assert out["score"] is None
    assert out["rule_supported"] is None
    assert out["causality_proven"] is False
