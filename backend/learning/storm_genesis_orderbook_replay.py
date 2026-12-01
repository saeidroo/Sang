"""Point-in-time L2 order-book replay for historical cross-venue evidence.

Only explicit venue wire semantics are accepted. The replay preserves Parquet
message order, requires a verified snapshot bootstrap, and fails closed on an
unrecovered native sequence gap.
"""
from __future__ import annotations

import io
from decimal import Decimal, InvalidOperation
from typing import Any


_SEQUENCE_POLICY = {
    "binance_spot": "binance_spot",
    "bybit_spot": "bybit_spot",
    "okx_spot": "okx_spot",
    "bitget_spot": "bitget_spot",
}
_VENUE_ID = {
    "binance_spot": "binance",
    "bybit_spot": "bybit",
    "okx_spot": "okx",
    "bitget_spot": "bitget",
}


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if str(value).strip() not in {str(number), f"{number}.0"}:
        return None
    return number


def _decimal(value: Any) -> Decimal | None:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return number if number.is_finite() else None


def _apply_levels(
    bids: dict[Decimal, Decimal],
    asks: dict[Decimal, Decimal],
    rows: list[tuple[str, Decimal, Decimal]],
) -> bool:
    for side, price, quantity in rows:
        if side == "noop":
            continue
        if price <= 0 or quantity < 0:
            return False
        target = bids if side == "bid" else asks if side == "ask" else None
        if target is None:
            return False
        if quantity == 0:
            target.pop(price, None)
        else:
            target[price] = quantity
    return True


def replay_cross_venue_orderbook_file(
    downloaded_file: dict,
    *,
    symbol: str,
    instrument_id: str,
    quote_currency: str,
    observed_at_ms: int,
    max_age_ms: int = 10_000,
) -> dict:
    """Reconstruct a venue's last verified top-of-book quote from hourly Parquet.

    The supported event_time columns are milliseconds for Binance Spot, Bybit
    Spot, and OKX Spot. received_time is nanoseconds and is converted to the
    actual data-availability timestamp.
    """
    if not isinstance(downloaded_file, dict):
        return {"status": "invalid_request", "reason": "downloaded_file_must_be_object"}
    exchange_id = downloaded_file.get("exchange_id")
    sequence_policy = _SEQUENCE_POLICY.get(exchange_id)
    venue = _VENUE_ID.get(exchange_id)
    content = downloaded_file.get("content")
    source_id = downloaded_file.get("source_id")
    if (sequence_policy is None or venue is None or not isinstance(content, (bytes, bytearray))
            or not content or not isinstance(source_id, str) or not source_id.strip()):
        return {"status": "invalid_request", "reason": "unsupported_venue_or_missing_archive_content"}
    if (not isinstance(symbol, str) or not symbol.strip()
            or not isinstance(instrument_id, str) or not instrument_id.strip()
            or not isinstance(quote_currency, str) or not quote_currency.strip()
            or isinstance(observed_at_ms, bool) or not isinstance(observed_at_ms, int)
            or observed_at_ms <= 0
            or isinstance(max_age_ms, bool) or not isinstance(max_age_ms, int)
            or max_age_ms <= 0):
        return {"status": "invalid_request", "reason": "invalid_instrument_or_time_policy"}

    try:
        import pyarrow.parquet as pq
    except ImportError:
        return {"status": "unavailable", "reason": "pyarrow_dependency_missing"}

    required = {
        "received_time", "event_time", "event_type", "first_update_id",
        "final_update_id", "prev_final_update_id", "last_update_id",
        "symbol", "side", "price", "quantity",
    }
    try:
        parquet = pq.ParquetFile(io.BytesIO(bytes(content)))
        missing_columns = sorted(required - set(parquet.schema.names))
        if missing_columns:
            return {"status": "invalid_data", "reason": "orderbook_archive_schema_incomplete",
                    "missing_columns": missing_columns}
    except Exception as exc:
        return {"status": "invalid_data", "reason": f"parquet_open_failed:{type(exc).__name__}"}

    columns = sorted(required)
    bids: dict[Decimal, Decimal] = {}
    asks: dict[Decimal, Decimal] = {}
    last_sequence: int | None = None
    book_valid = False
    recovery_required = True
    pending_key = None
    pending_rows: list[tuple[str, Decimal, Decimal]] = []
    pending_available_ns: int | None = None
    previous_received_ns: int | None = None
    previous_event_ms: int | None = None
    latest_quote: dict | None = None
    counters = {
        "snapshot_messages": 0, "update_messages": 0, "other_messages": 0,
        "sequence_gaps": 0, "unbootstrapped_updates": 0,
        "malformed_rows": 0, "future_or_unavailable_messages": 0,
        "duplicate_or_non_advancing_updates": 0, "crossed_or_empty_books": 0,
    }

    def flush_message() -> None:
        nonlocal bids, asks, last_sequence, book_valid, latest_quote, previous_event_ms
        nonlocal recovery_required
        if not pending_rows or pending_key is None:
            return
        event_type, event_ms, first_id, final_id, previous_id, snapshot_id, row_symbol = pending_key
        if row_symbol != symbol:
            counters["malformed_rows"] += len(pending_rows)
            book_valid = False
            recovery_required = True
            latest_quote = None
            return
        if event_ms is None or pending_available_ns is None:
            counters["malformed_rows"] += len(pending_rows)
            book_valid = False
            recovery_required = True
            latest_quote = None
            return
        available_ms = pending_available_ns // 1_000_000
        if event_ms > observed_at_ms or available_ms > observed_at_ms:
            counters["future_or_unavailable_messages"] += 1
            return
        if available_ms < event_ms:
            counters["malformed_rows"] += len(pending_rows)
            book_valid = False
            recovery_required = True
            latest_quote = None
            return
        if previous_event_ms is not None and event_ms < previous_event_ms:
            counters["sequence_gaps"] += 1
            book_valid = False
            recovery_required = True
            latest_quote = None
            return

        if event_type == "snapshot":
            counters["snapshot_messages"] += 1
            bids, asks = {}, {}
            # The normalized schema uses final_update_id as Binance lastUpdateId,
            # Bybit u, or OKX seqId. last_update_id is only a fallback for older files.
            sequence = final_id if final_id is not None else snapshot_id
            if sequence is None or not _apply_levels(bids, asks, pending_rows):
                book_valid = False
                recovery_required = True
                last_sequence = None
                latest_quote = None
                counters["malformed_rows"] += 1
                return
            last_sequence = sequence
            book_valid = bool(bids and asks)
            if book_valid:
                recovery_required = False
        elif event_type == "update":
            counters["update_messages"] += 1
            if not book_valid or last_sequence is None:
                counters["unbootstrapped_updates"] += 1
                recovery_required = True
                latest_quote = None
                return
            if (final_id is None
                    or (sequence_policy in {"binance_spot", "bybit_spot"}
                        and first_id is None)):
                counters["malformed_rows"] += 1
                book_valid = False
                recovery_required = True
                latest_quote = None
                return
            if sequence_policy == "binance_spot":
                if final_id <= last_sequence:
                    counters["duplicate_or_non_advancing_updates"] += 1
                    return
                # Binance Spot U/u: first delta after a snapshot may overlap,
                # but must cover lastUpdateId + 1.
                if not first_id <= last_sequence + 1 <= final_id:
                    counters["sequence_gaps"] += 1
                    book_valid = False
                    recovery_required = True
                    latest_quote = None
                    return
            elif sequence_policy == "bybit_spot":
                if final_id <= last_sequence:
                    counters["duplicate_or_non_advancing_updates"] += 1
                    return
                # Every published Bybit Spot delta advances u by exactly one.
                if final_id != last_sequence + 1:
                    counters["sequence_gaps"] += 1
                    book_valid = False
                    recovery_required = True
                    latest_quote = None
                    return
            elif sequence_policy == "okx_spot":
                # OKX seqId can roll back after maintenance; prevSeqId is authoritative.
                if final_id == last_sequence and previous_id == last_sequence:
                    counters["duplicate_or_non_advancing_updates"] += 1
                    return
                if previous_id is None or previous_id != last_sequence:
                    counters["sequence_gaps"] += 1
                    book_valid = False
                    recovery_required = True
                    latest_quote = None
                    return
            elif sequence_policy == "bitget_spot":
                # Bitget Spot uses pseq -> previous seq; the sequence is not
                # assumed to increment by exactly one between updates.
                if previous_id is None or previous_id != last_sequence:
                    counters["sequence_gaps"] += 1
                    book_valid = False
                    latest_quote = None
                    return
            if not _apply_levels(bids, asks, pending_rows):
                counters["malformed_rows"] += 1
                book_valid = False
                recovery_required = True
                latest_quote = None
                return
            last_sequence = final_id
        else:
            counters["other_messages"] += 1
            return

        previous_event_ms = event_ms
        if not book_valid or not bids or not asks:
            counters["crossed_or_empty_books"] += 1
            recovery_required = True
            latest_quote = None
            return
        best_bid = max(bids)
        best_ask = min(asks)
        if best_bid <= 0 or best_ask <= best_bid:
            counters["crossed_or_empty_books"] += 1
            book_valid = False
            recovery_required = True
            latest_quote = None
            return
        midpoint = best_bid / Decimal(2) + best_ask / Decimal(2)
        if midpoint <= 0 or not midpoint.is_finite():
            counters["malformed_rows"] += 1
            book_valid = False
            recovery_required = True
            latest_quote = None
            return
        if observed_at_ms - event_ms > max_age_ms:
            return
        latest_quote = {
            "venue_id": venue,
            "exchange_id": exchange_id,
            "instrument_id": instrument_id,
            "quote_currency": quote_currency,
            "instrument_type": "spot",
            "source_id": source_id,
            "timestamp_ms": event_ms,
            "available_at_ms": available_ms,
            "bid": float(best_bid),
            "ask": float(best_ask),
            "mark_price": None,
            "index_price": None,
            "book_sequence": last_sequence,
            "availability_semantics": "provider_received_time",
        }

    try:
        for batch in parquet.iter_batches(batch_size=100_000, columns=columns):
            values = batch.to_pydict()
            for index in range(batch.num_rows):
                row = {name: values[name][index] for name in columns}
                received_ns = _int(row.get("received_time"))
                event_ms = _int(row.get("event_time"))
                if (received_ns is None or event_ms is None
                        or (previous_received_ns is not None and received_ns < previous_received_ns)):
                    counters["malformed_rows"] += 1
                    book_valid = False
                    recovery_required = True
                    latest_quote = None
                    previous_received_ns = received_ns
                    continue
                key = (
                    row.get("event_type"), event_ms,
                    _int(row.get("first_update_id")),
                    _int(row.get("final_update_id")),
                    _int(row.get("prev_final_update_id")),
                    _int(row.get("last_update_id")),
                    row.get("symbol"),
                )
                if pending_key is not None and key != pending_key:
                    flush_message()
                    pending_rows = []
                    pending_available_ns = None
                pending_key = key
                pending_available_ns = (
                    received_ns if pending_available_ns is None
                    else max(pending_available_ns, received_ns)
                )
                side = row.get("side")
                if side not in {"bid", "ask", "noop"}:
                    counters["malformed_rows"] += 1
                    book_valid = False
                    recovery_required = True
                    latest_quote = None
                    continue
                price = _decimal(row.get("price"))
                quantity = _decimal(row.get("quantity"))
                if price is None or quantity is None:
                    counters["malformed_rows"] += 1
                    book_valid = False
                    recovery_required = True
                    latest_quote = None
                    continue
                pending_rows.append((side, price, quantity))
                previous_received_ns = received_ns
        flush_message()
    except Exception as exc:
        return {
            "status": "invalid_data",
            "reason": f"parquet_replay_failed:{type(exc).__name__}",
            "replay": counters,
        }

    age_ms = (observed_at_ms - latest_quote["timestamp_ms"]) if latest_quote else None
    # A sequence gap invalidates the current book, but a later valid
    # snapshot is an allowed resynchronization point. Only the suffix after
    # the most recent snapshot may contribute a current venue quote.
    replay_integrity_ok = latest_quote is not None and not recovery_required
    status = (
        "available" if replay_integrity_ok and age_ms is not None
        and age_ms <= max_age_ms else "partial"
    )
    return {
        "status": status,
        "reason": None if status == "available" else "no_fresh_sequence_valid_top_of_book",
        "quote": latest_quote,
        "age_ms": age_ms,
        "sha256": downloaded_file.get("sha256"),
        "byte_length": downloaded_file.get("byte_length"),
        "replay": counters,
        "sequence_integrity": replay_integrity_ok,
        "recovery_required": recovery_required,
        "recovered_after_gap": counters["sequence_gaps"] > 0 and not recovery_required,
        "market_census_complete": False,
        "source_integrity": "local_sha256_recorded_provider_authenticity_not_cryptographically_authenticated",
    }
