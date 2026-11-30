from __future__ import annotations

import json
import os
from pathlib import Path

import zstandard

from backend.learning.storm_genesis_context import (
    analyze_cryptostruct_native_archive,
    replay_cryptostruct_orderbook_events,
)


def _native_prefix(
    path: Path,
    *,
    expected_instrument_id: int,
    expected_instrument_code: str,
    expected_exchange: str,
    minimum_book_updates: int = 500,
):
    """Extract one clean snapshot-anchored prefix in original file order."""
    selected = []
    header = None
    active = False
    suspect = False
    last_book_event_id = None
    book_updates = 0
    trade_messages = 0
    reset_segments = 0

    with zstandard.open(path, "rt", encoding="utf-8") as stream:
        first_line = stream.readline()
        if not first_line:
            raise AssertionError("empty CryptoStruct native archive")
        header = json.loads(first_line)
        instrument = header.get("instrument", {})
        if (instrument.get("id") != expected_instrument_id
                or instrument.get("code") != expected_instrument_code
                or instrument.get("exchange_code") != expected_exchange):
            raise AssertionError(f"unexpected archive instrument header: {instrument}")

        for line_number, line in enumerate(stream, start=2):
            message = json.loads(line)
            if not isinstance(message, list) or not message:
                raise AssertionError(f"malformed native event line {line_number}")
            msg_type = message[0]

            if msg_type == 5:
                if len(message) < 5 or message[1] != expected_instrument_id:
                    raise AssertionError(f"malformed instrument-state line {line_number}")
                if message[3] == "ERROR":
                    suspect = True
                    active = False
                    selected = []
                    last_book_event_id = None
                elif message[3] != "READY":
                    raise AssertionError(f"unknown instrument state {message[3]!r}")
                elif active:
                    selected.append(message)
                continue

            if msg_type == 0:
                if len(message) < 7 or message[1] != expected_instrument_id:
                    raise AssertionError(f"malformed snapshot line {line_number}")
                selected = [message]
                active = True
                suspect = False
                last_book_event_id = message[3]
                book_updates = 0
                trade_messages = 0
                reset_segments += 1
                continue

            if not active or suspect:
                continue

            if msg_type == 1:
                if len(message) < 7 or message[1] != expected_instrument_id:
                    raise AssertionError(f"malformed depth update line {line_number}")
                if message[2] != last_book_event_id:
                    # Never bridge a real event-chain gap; wait for a full snapshot.
                    active = False
                    suspect = True
                    selected = []
                    last_book_event_id = None
                    continue
                selected.append(message)
                last_book_event_id = message[3]
                book_updates += 1
            elif msg_type == 2:
                if len(message) < 7 or message[1] != expected_instrument_id:
                    raise AssertionError(f"malformed trade event line {line_number}")
                selected.append(message)
                trade_messages += 1

            if book_updates >= minimum_book_updates and trade_messages > 0:
                return header, selected, book_updates, trade_messages, reset_segments

    raise AssertionError(
        f"no clean snapshot-anchored event chain with {minimum_book_updates} "
        f"book updates and at least one trade event; resets={reset_segments}"
    )


def _verify_native_sample(
    path: Path,
    *,
    expected_instrument_id: int,
    expected_instrument_code: str,
    expected_exchange: str,
    expected_base_unit: str,
    expected_quote_unit: str,
):
    assert path.is_file()
    assert 1_000_000 <= path.stat().st_size <= 100_000_000

    header, events, book_updates, trade_messages, reset_segments = _native_prefix(
        path,
        expected_instrument_id=expected_instrument_id,
        expected_instrument_code=expected_instrument_code,
        expected_exchange=expected_exchange,
        minimum_book_updates=500,
    )
    adapter_times = [
        message[4] for message in events
        if isinstance(message, list) and len(message) > 4
        and message[0] in (0, 1, 2)
        and isinstance(message[4], int) and not isinstance(message[4], bool)
    ]
    assert adapter_times
    observed_at_ns = max(adapter_times) + 1

    if expected_exchange == "hyperliquid":
        checkpoints = {1, 2, 3, 5, 10, 20, 30, 50, 75, 100,
                       150, 200, 300, 400, 500}
        seen_updates = 0
        prefix = []
        prefix_diagnostics = []
        for message in events:
            prefix.append(message)
            if isinstance(message, list) and message and message[0] == 1:
                seen_updates += 1
                if seen_updates in checkpoints:
                    book_probe = replay_cryptostruct_orderbook_events(
                        prefix, expected_instrument_id=expected_instrument_id,
                        observed_at_ns=observed_at_ns,
                        max_age_ns=86_400_000_000_000,
                        max_depth=1000,
                    )
                    prefix_diagnostics.append({
                        "updates": seen_updates,
                        "status": book_probe.get("status"),
                        "best_bid": book_probe.get("best_bid"),
                        "best_ask": book_probe.get("best_ask"),
                        "snapshot_bid_floor": book_probe.get("snapshot_bid_floor"),
                        "snapshot_ask_ceiling": book_probe.get("snapshot_ask_ceiling"),
                    })
        print("HYPERLIQUID_PREFIX_DIAGNOSTICS", prefix_diagnostics, flush=True)

    result = analyze_cryptostruct_native_archive(
        header, events, observed_at_ns=observed_at_ns,
        max_book_age_ns=86_400_000_000_000,
        max_trade_age_ms=86_400_000,
        max_depth=1000,
    )
    book = result["book"]
    print("REAL_ARCHIVE_DIAGNOSTICS", {
        "instrument": expected_instrument_code,
        "overall_status": result.get("status"),
        "book_status": book.get("status"),
        "book_updates": book.get("events_applied"),
        "trade_count": result.get("trade_count"),
        "trade_event_count": result.get("trade_event_count"),
        "trade_flow_status": result.get("trade_flow", {}).get("status"),
        "trade_rejected": result.get("trade_flow", {}).get("rejected"),
        "archive_rejected_trades": result.get("rejected_archive_trades"),
        "buy_notional": result.get("buy_notional"),
        "sell_notional": result.get("sell_notional"),
        "book_last_event_id": book.get("last_event_id"),
        "depth_window_exhaustion": book.get("snapshot_bid_floor"),
    }, flush=True)
    assert result["status"] == "available"
    assert result["market_context_status"] == "verified"
    assert book["status"] == "available"
    assert book["event_chain_verified"] is True
    assert book["sequence_continuity_verified"] is True
    assert book["events_applied"] >= 500
    assert book["best_bid"] < book["best_ask"]
    assert book["ofi_event_count"] == book["events_applied"]
    assert result["trade_count"] > 0
    assert result["notional_unit"] == expected_quote_unit
    assert result["market_context"]["quantity_unit"] == expected_base_unit
    assert result["exchange_timestamp_used_for_alignment"] is False

    print({
        "archive": path.name,
        "compressed_bytes": path.stat().st_size,
        "instrument_id": result["instrument_metadata"]["id"],
        "instrument": result["instrument_metadata"]["code"],
        "venue": result["instrument_metadata"]["exchange_code"],
        "contract_type": result["instrument_metadata"]["type"],
        "quote_unit": result["notional_unit"],
        "snapshot_segments_seen": reset_segments,
        "book_updates_replayed": book["events_applied"],
        "last_event_id": book["last_event_id"],
        "trades": result["trade_count"],
        "trade_messages": trade_messages,
        "buy_notional": result["buy_notional"],
        "sell_notional": result["sell_notional"],
        "ofi_top_of_book_sum": book["ofi_sum"],
        "best_bid": book["best_bid"],
        "best_ask": book["best_ask"],
        "status": result["status"],
    })


def test_real_cryptostruct_ethusd_spot_day_replays_native_l2_and_trades():
    _verify_native_sample(
        Path(os.environ["STORM_GENESIS_CRYPOSTRUCT_ARCHIVE"]),
        expected_instrument_id=2431025,
        expected_instrument_code="ETHUSD",
        expected_exchange="binance_spot",
        expected_base_unit="ETH",
        expected_quote_unit="USD",
    )


def test_real_cryptostruct_hyperliquid_btc_perpetual_replays_native_l2_and_trades():
    _verify_native_sample(
        Path(os.environ["STORM_GENESIS_CRYPOSTRUCT_HYPERLIQUID_ARCHIVE"]),
        expected_instrument_id=360000,
        expected_instrument_code="BTC",
        expected_exchange="hyperliquid",
        expected_base_unit="BTC",
        expected_quote_unit="USDC",
    )
