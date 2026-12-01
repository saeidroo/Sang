"""Lesson 1: instrument identity and exchange microstructure evidence.

Pure, read-only calculations. This module never ranks candidates, predicts direction,
changes the Radar, or emits trading instructions. All quote notionals require known
quantity semantics; derivative contract sizes are never assumed to be base quantities.
"""
from __future__ import annotations

import math
from typing import Any

VERSION = "storm-genesis-market-structure-v2"
INSTRUMENT_TYPES = {"spot", "linear_perpetual", "inverse_perpetual", "dated_future"}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _strict_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip(), 10)
        except (ValueError, TypeError, OverflowError):
            return None
    number = _finite(value)
    if number is None or not number.is_integer():
        return None
    return int(number)


def _identity(instrument: dict) -> tuple[dict | None, str | None]:
    if not isinstance(instrument, dict):
        return None, "instrument_missing"

    def text_field(field: str, *, required: bool = False) -> str | None:
        value = instrument.get(field)
        if value is None and not required:
            return ""
        if not isinstance(value, str):
            return None
        value = value.strip()
        if required and not value:
            return None
        if "|" in value:
            return None
        return value

    venue_raw = text_field("venue", required=True)
    symbol_raw = text_field("symbol", required=True)
    type_raw = text_field("instrument_type", required=True)
    base_raw = text_field("base_asset", required=True)
    quote_raw = text_field("quote_asset", required=True)
    settlement_raw = text_field("settlement_asset")
    contract_raw = text_field("contract_id")
    quantity_unit_raw = text_field("quantity_unit")
    if any(value is None for value in (
        venue_raw, symbol_raw, type_raw, base_raw, quote_raw,
        settlement_raw, contract_raw, quantity_unit_raw,
    )):
        return None, "instrument_identity_fields_must_be_valid_strings"

    venue = venue_raw.lower()
    symbol = symbol_raw.upper()
    instrument_type = type_raw.lower()
    base_asset = base_raw.upper()
    quote_asset = quote_raw.upper()
    settlement_asset = settlement_raw.upper()
    contract_id = contract_raw
    if instrument_type not in INSTRUMENT_TYPES:
        return None, "instrument_type_unknown"
    if instrument_type != "spot" and not settlement_asset:
        return None, "derivative_settlement_asset_missing"
    if instrument_type == "dated_future" and not contract_id:
        return None, "dated_future_contract_id_missing"

    contract_multiplier_base = _finite(instrument.get("contract_multiplier_base"))
    contract_value_quote = _finite(instrument.get("contract_value_quote"))
    if instrument.get("contract_multiplier_base") is not None and (
            contract_multiplier_base is None or contract_multiplier_base <= 0):
        return None, "invalid_contract_multiplier_base"
    if instrument.get("contract_value_quote") is not None and (
            contract_value_quote is None or contract_value_quote <= 0):
        return None, "invalid_contract_value_quote"
    if contract_multiplier_base is not None and contract_value_quote is not None:
        return None, "ambiguous_contract_notional_specification"

    quantity_unit = quantity_unit_raw.lower() if quantity_unit_raw else None
    if instrument_type == "spot":
        if quantity_unit not in (None, "base"):
            return None, "spot_quantity_must_be_base_asset"
        quantity_unit = "base"
        if contract_multiplier_base is not None or contract_value_quote is not None:
            return None, "spot_contract_multiplier_not_applicable"
    elif quantity_unit not in (None, "base", "contracts"):
        return None, "unsupported_derivative_quantity_unit"
    elif quantity_unit == "base" and (
            contract_multiplier_base is not None or contract_value_quote is not None):
        return None, "contract_multiplier_conflicts_with_base_quantity"

    if quantity_unit == "contracts" and (
            contract_multiplier_base is None and contract_value_quote is None):
        # Identity is still valid; quote notional is withheld until contract specs exist.
        notional_spec_status = "contract_multiplier_missing"
    elif instrument_type != "spot" and quantity_unit is None:
        notional_spec_status = "quantity_unit_missing"
    else:
        notional_spec_status = "available"

    identity = {
        "venue": venue, "symbol": symbol, "instrument_type": instrument_type,
        "base_asset": base_asset, "quote_asset": quote_asset,
        "settlement_asset": settlement_asset or None,
        "contract_id": contract_id or None,
        "quantity_unit": quantity_unit,
        "contract_multiplier_base": contract_multiplier_base,
        "contract_value_quote": contract_value_quote,
        "notional_spec_status": notional_spec_status,
    }
    # Keep product identity stable and separate from the optional quantity conversion spec.
    identity["identity_key"] = "|".join((
        venue, symbol, instrument_type, base_asset, quote_asset,
        settlement_asset, contract_id,
    ))
    return identity, None


def _parse_levels(rows: Any, *, reverse: bool) -> tuple[list[tuple[float, float]], int]:
    parsed: dict[float, float] = {}
    rejected = 0
    if not isinstance(rows, (list, tuple)):
        return [], 1
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            rejected += 1
            continue
        price, size = _finite(row[0]), _finite(row[1])
        if price is None or size is None or price <= 0 or size <= 0:
            rejected += 1
            continue
        # A single venue snapshot must contain one aggregated row per price.
        # Summing repeated prices can silently inflate displayed depth.
        if price in parsed:
            rejected += 1
            continue
        parsed[price] = size
    return sorted(parsed.items(), key=lambda item: item[0], reverse=reverse), rejected


def _safe_product(*values: float) -> float | None:
    """Multiply positive finite factors without overflowing an intermediate product."""
    mantissa = 1.0
    exponent = 0
    for value in values:
        if not math.isfinite(value) or value <= 0:
            return None
        part, power = math.frexp(value)
        mantissa *= part
        exponent += power
        mantissa, adjustment = math.frexp(mantissa)
        exponent += adjustment
    try:
        result = math.ldexp(mantissa, exponent)
    except OverflowError:
        return None
    return result if math.isfinite(result) and result > 0 else None


def _quote_notional(price: float, size: float, instrument: dict) -> float | None:
    """Convert quantity to quote notional only when units and contract terms are explicit."""
    quantity_unit = instrument.get("quantity_unit")
    if quantity_unit == "base":
        return _safe_product(price, size)
    if quantity_unit == "contracts":
        multiplier = instrument.get("contract_multiplier_base")
        quote_value = instrument.get("contract_value_quote")
        if multiplier is not None:
            return _safe_product(price, size, multiplier)
        if quote_value is not None:
            return _safe_product(size, quote_value)
    return None


def _size_imbalance(bids: list[tuple[float, float]],
                    asks: list[tuple[float, float]]) -> float | None:
    if not bids or not asks:
        return None
    bid_scale = max(size for _, size in bids)
    ask_scale = max(size for _, size in asks)
    if bid_scale <= 0 or ask_scale <= 0:
        return None
    bid_total = math.fsum(size / bid_scale for _, size in bids)
    ask_total = math.fsum(size / ask_scale for _, size in asks)
    scale = max(bid_scale, ask_scale)
    bid_value = (bid_scale / scale) * bid_total
    ask_value = (ask_scale / scale) * ask_total
    denominator = bid_value + ask_value
    return (bid_value - ask_value) / denominator if denominator > 0 else None


def analyze_market_structure(
    instrument: dict,
    orderbook: dict,
    trades: list | tuple | None = None,
    *,
    observed_at_ms: int,
    max_book_age_ms: int = 5_000,
    max_trade_age_ms: int = 180_000,
    depth_levels: int = 20,
    trade_instrument_identity_key: str | None = None,
) -> dict:
    """Validate one instrument's book and trades, preserving independent evidence status.

    Order-book schema: timestamp_ms, instrument_identity_key, bids, asks.
    Each book level is exactly [price, size]. Trade rows require price, size, side,
    timestamp_ms; unique trade_id values are de-duplicated when supplied.

    Spot size is interpreted as base-asset quantity. Derivative quote notionals are
    unavailable unless quantity_unit is explicit and contract multipliers are supplied.
    """
    base = {
        "version": VERSION, "read_only": True, "paper_only": True,
        "entry_ready": False, "real_orders_enabled": False,
        "score": None, "score_contribution": None,
        "affects_candidate_membership": False, "affects_candidate_order": False,
        "affects_candidate_score": False,
    }
    identity, identity_error = _identity(instrument)
    if identity_error:
        return {
            **base, "status": "invalid_instrument", "reason": identity_error,
            "instrument": None, "orderbook": {"status": "not_evaluated"},
            "trade_flow": {"status": "not_evaluated"},
        }
    try:
        now = _strict_int(observed_at_ms)
        book_age_limit = _strict_int(max_book_age_ms)
        trade_age_limit = _strict_int(max_trade_age_ms)
        levels_limit = _strict_int(depth_levels)
        if (now is None or book_age_limit is None or trade_age_limit is None
                or levels_limit is None or now <= 0 or book_age_limit < 0
                or trade_age_limit < 0 or not 1 <= levels_limit <= 200):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        return {
            **base, "status": "invalid_request", "reason": "invalid_time_or_limits",
            "instrument": identity, "orderbook": {"status": "not_evaluated"},
            "trade_flow": {"status": "not_evaluated"},
        }

    if not isinstance(orderbook, dict):
        book = {}
        book_status = "invalid_input"
        ts = None
        bids, asks, bad_bids, bad_asks = [], [], 0, 0
    else:
        book = orderbook
        key = book.get("instrument_identity_key")
        ts = _strict_int(book.get("timestamp_ms"))
        bids, bad_bids = _parse_levels(book.get("bids"), reverse=True)
        asks, bad_asks = _parse_levels(book.get("asks"), reverse=False)
        book_status = "available"
        if not isinstance(key, str) or not key.strip():
            book_status = "instrument_identity_missing"
        elif key.strip() != identity["identity_key"]:
            book_status = "instrument_identity_mismatch"
        elif ts is None or ts <= 0:
            book_status = "timestamp_missing_or_invalid"
        else:
            age_ms = now - ts
            if age_ms < 0:
                book_status = "future_timestamp"
            elif age_ms > book_age_limit:
                book_status = "stale"
        if book_status == "available" and (bad_bids or bad_asks):
            # A discarded level may have been the real best price; do not quote an incomplete book.
            book_status = "invalid_levels"
        if book_status == "available" and (not bids or not asks):
            book_status = "empty_or_invalid_book"
        if book_status == "available" and bids[0][0] >= asks[0][0]:
            book_status = "locked_or_crossed_book"

    book_age = now - ts if ts is not None else None
    book_out = {
        "status": book_status, "observed": book_status == "available",
        "instrument_identity_key": (book.get("instrument_identity_key")
                                    if isinstance(book.get("instrument_identity_key"), str) else None),
        "timestamp_ms": ts, "age_ms": book_age, "max_age_ms": book_age_limit,
        "rejected_bid_levels": bad_bids, "rejected_ask_levels": bad_asks,
    }
    if book_status == "available":
        best_bid, bid_size = bids[0]
        best_ask, ask_size = asks[0]
        mid = best_bid / 2.0 + best_ask / 2.0
        spread = (best_ask - best_bid) / mid * 10_000.0
        micro_weight = (bid_size / max(bid_size, ask_size))
        other_weight = (ask_size / max(bid_size, ask_size))
        microprice = best_bid + (best_ask - best_bid) * (
            micro_weight / (micro_weight + other_weight)
        )
        top_bids, top_asks = bids[:levels_limit], asks[:levels_limit]
        size_imbalance = _size_imbalance(top_bids, top_asks)

        bid_quote = ask_quote = None
        depth_status = identity["notional_spec_status"]
        if depth_status == "available":
            bid_notionals = [_quote_notional(price, size, identity) for price, size in top_bids]
            ask_notionals = [_quote_notional(price, size, identity) for price, size in top_asks]
            if all(value is not None for value in bid_notionals + ask_notionals):
                try:
                    bid_quote = math.fsum(bid_notionals)
                    ask_quote = math.fsum(ask_notionals)
                except (OverflowError, ValueError):
                    bid_quote = ask_quote = None
                if (bid_quote is not None and ask_quote is not None
                        and math.isfinite(bid_quote) and math.isfinite(ask_quote)):
                    depth_status = "available"
                else:
                    bid_quote = ask_quote = None
                    depth_status = "numeric_overflow"
            else:
                depth_status = "numeric_overflow"

        depth_imbalance = None
        if bid_quote is not None and ask_quote is not None:
            quote_scale = max(bid_quote, ask_quote)
            if quote_scale > 0:
                bid_scaled, ask_scaled = bid_quote / quote_scale, ask_quote / quote_scale
                depth_imbalance = (bid_scaled - ask_scaled) / (bid_scaled + ask_scaled)
        micro_edge = (microprice / mid - 1.0) * 10_000.0
        book_out.update({
            "best_bid": best_bid, "best_ask": best_ask, "mid_price": mid,
            "spread_bps": round(spread, 6),
            "microprice": round(microprice, 12),
            "microprice_edge_bps": round(micro_edge, 6),
            "bid_depth_quote": round(bid_quote, 8) if bid_quote is not None else None,
            "ask_depth_quote": round(ask_quote, 8) if ask_quote is not None else None,
            "depth_imbalance": round(depth_imbalance, 8) if depth_imbalance is not None else None,
            "size_imbalance": round(size_imbalance, 8) if size_imbalance is not None else None,
            "depth_status": depth_status,
            "depth_levels_used": min(len(top_bids), len(top_asks)),
            "bid_levels_available": len(bids), "ask_levels_available": len(asks),
            "single_side_depth": (
                bool(bid_quote <= 0 or ask_quote <= 0)
                if bid_quote is not None and ask_quote is not None else None
            ),
            "depth_levels_requested": levels_limit,
            "bid_depth_levels_used": len(top_bids),
            "ask_depth_levels_used": len(top_asks),
        })

    trade_rows_requested = trades is not None
    ignored = {
        "invalid": 0, "stale": 0, "future": 0, "numeric_overflow": 0,
        "identity_missing": 0, "instrument_mismatch": 0,
        "duplicate_trade_id": 0, "conflicting_duplicate_trade_id": 0,
        "missing_trade_id": 0,
    }
    parsed_trades: list[tuple[str, float, int]] = []
    valid_trade_timestamps: list[int] = []
    trade_status = "not_supplied" if trades is None else "insufficient_data"
    if trades is not None and not isinstance(trades, (list, tuple)):
        trade_status = "invalid_input"
        ignored["invalid"] += 1
        trade_rows: list[Any] = []
    else:
        trade_rows = list(trades) if trades is not None else []
        if not trade_rows and trades is not None:
            trade_status = "insufficient_data"

    batch_identity = trade_instrument_identity_key
    if trade_rows:
        if not isinstance(batch_identity, str) or not batch_identity.strip():
            ignored["identity_missing"] += len(trade_rows)
            trade_rows = []
            trade_status = "identity_missing"
        elif batch_identity.strip() != identity["identity_key"]:
            ignored["instrument_mismatch"] += len(trade_rows)
            trade_rows = []
            trade_status = "instrument_mismatch"

    # If stable trade ids exist, repeated ids are never counted twice. Conflicting
    # payloads with the same id are excluded entirely rather than choosing one.
    rows_without_id = []
    rows_by_id: dict[str, list[dict]] = {}
    for row in trade_rows:
        if not isinstance(row, dict):
            ignored["invalid"] += 1
            continue
        raw_id = row.get("trade_id")
        if raw_id is None:
            rows_without_id.append(row)
            ignored["missing_trade_id"] += 1
        elif isinstance(raw_id, (str, int)) and not isinstance(raw_id, bool) and str(raw_id).strip():
            rows_by_id.setdefault(str(raw_id).strip(), []).append(row)
        else:
            ignored["invalid"] += 1
    deduplicated_rows = list(rows_without_id)
    for trade_id, rows in rows_by_id.items():
        if len(rows) == 1:
            deduplicated_rows.append(rows[0])
            continue
        normalized_payloads = [
            (row.get("price"), row.get("size"), str(row.get("side") or "").strip().lower(),
             _strict_int(row.get("timestamp_ms")),
             row.get("instrument_identity_key"))
            for row in rows
        ]
        if all(item == normalized_payloads[0] for item in normalized_payloads[1:]):
            deduplicated_rows.append(rows[0])
            ignored["duplicate_trade_id"] += len(rows) - 1
        else:
            ignored["conflicting_duplicate_trade_id"] += len(rows)

    for row in deduplicated_rows:
        # A matching batch identity is not enough when an individual trade
        # carries its own instrument identity: never mix an explicitly foreign
        # row into this instrument's aggressor-flow totals.
        row_identity = row.get("instrument_identity_key")
        if row_identity is not None:
            if not isinstance(row_identity, str) or not row_identity.strip():
                ignored["identity_missing"] += 1
                continue
            if row_identity.strip() != identity["identity_key"]:
                ignored["instrument_mismatch"] += 1
                continue

        price, size = _finite(row.get("price")), _finite(row.get("size"))
        stamp = _strict_int(row.get("timestamp_ms"))
        side = row.get("side")
        side = side.strip().lower() if isinstance(side, str) else ""
        if (price is None or size is None or stamp is None
                or price <= 0 or size <= 0 or side not in ("buy", "sell")):
            ignored["invalid"] += 1
            continue
        age = now - stamp
        if age < 0:
            ignored["future"] += 1
            continue
        if age > trade_age_limit:
            ignored["stale"] += 1
            continue
        valid_trade_timestamps.append(stamp)
        notional = _quote_notional(price, size, identity)
        if notional is None:
            if identity["notional_spec_status"] == "available":
                ignored["numeric_overflow"] += 1
                trade_status = "numeric_overflow"
            else:
                trade_status = identity["notional_spec_status"]
            continue
        parsed_trades.append((side, notional, stamp))

    if not parsed_trades and trade_rows_requested and trade_status == "insufficient_data":
        if ignored["invalid"] > 0 or ignored["conflicting_duplicate_trade_id"] > 0:
            trade_status = "invalid_data"
        elif ignored["identity_missing"] > 0 and ignored["instrument_mismatch"] > 0:
            trade_status = "invalid_data"
        elif ignored["instrument_mismatch"] > 0:
            trade_status = "instrument_mismatch"
        elif ignored["identity_missing"] > 0:
            trade_status = "identity_missing"
        elif ignored["stale"] > 0 and ignored["future"] == 0:
            trade_status = "stale"
        elif ignored["future"] > 0 and ignored["stale"] == 0:
            trade_status = "future_timestamp"
        elif ignored["stale"] > 0 or ignored["future"] > 0:
            trade_status = "partial"

    if parsed_trades:
        try:
            buy_quote = math.fsum(value for side, value, _ in parsed_trades if side == "buy")
            sell_quote = math.fsum(value for side, value, _ in parsed_trades if side == "sell")
            total_quote = math.fsum((buy_quote, sell_quote))
        except (OverflowError, ValueError):
            buy_quote = sell_quote = total_quote = None
        if (buy_quote is not None and sell_quote is not None and total_quote is not None
                and all(math.isfinite(x) for x in (buy_quote, sell_quote, total_quote))):
            trade_status = "partial" if any(ignored[key] for key in
                                               ("invalid", "stale", "future", "numeric_overflow",
                                                "identity_missing", "instrument_mismatch",
                                                "conflicting_duplicate_trade_id",
                                                "missing_trade_id")) else "available"
            taker_imbalance = (buy_quote - sell_quote) / total_quote if total_quote > 0 else None
            buy_share = buy_quote / total_quote if total_quote > 0 else None
        else:
            buy_quote = sell_quote = total_quote = None
            taker_imbalance = buy_share = None
            trade_status = "numeric_overflow"
            ignored["numeric_overflow"] += len(parsed_trades)
    else:
        buy_quote = sell_quote = total_quote = None
        taker_imbalance = buy_share = None
        if (trade_rows_requested and ignored["numeric_overflow"] > 0
                and trade_status == "insufficient_data"):
            trade_status = "numeric_overflow"

    trade_flow = {
        "status": trade_status,
        "valid_trade_count": len(valid_trade_timestamps),
        "buy_quote_notional": round(buy_quote, 8) if buy_quote is not None else None,
        "sell_quote_notional": round(sell_quote, 8) if sell_quote is not None else None,
        "total_quote_notional": round(total_quote, 8) if total_quote is not None else None,
        "taker_imbalance": round(taker_imbalance, 8) if taker_imbalance is not None else None,
        "buy_share": round(buy_share, 8) if buy_share is not None else None,
        "first_trade_timestamp_ms": min(valid_trade_timestamps, default=None),
        "last_trade_timestamp_ms": max(valid_trade_timestamps, default=None),
        "ignored": ignored, "max_age_ms": trade_age_limit,
        "side_semantics": "exchange_reported_aggressor_side",
        "trade_id_deduplication": "applied_when_trade_id_is_supplied",
    }

    book_available = book_status == "available"
    depth_available = book_out.get("depth_status") == "available"
    trades_usable = (not trade_rows_requested or trade_status == "available")
    overall_status = "ok" if book_available and depth_available and trades_usable else "partial"
    if book_status == "invalid_input" and (not trade_rows_requested or trade_status in
                                           ("not_supplied", "insufficient_data", "invalid_input")):
        overall_status = "invalid_input"
    return {
        **base, "status": overall_status, "instrument": identity,
        "orderbook": book_out, "trade_flow": trade_flow,
        "limitations": [
            "Order-book depth is displayed liquidity, not guaranteed executable liquidity.",
            "A rejected book level may conceal the actual best price; incomplete books are not quoted.",
            "Quote notional is emitted only when the instrument quantity and contract conversion are explicit.",
            "A level reduction or disappearance cannot distinguish execution from cancellation.",
            "Aggressor-side trade labels are venue-reported and are not proof of investor intent.",
            "Spot, linear perpetual, inverse perpetual, and dated futures remain separate instruments.",
            "Trade rows without trade_id cannot be reliably de-duplicated.",
            "This observation is descriptive evidence, not a directional forecast or causal claim.",
        ],
    }
