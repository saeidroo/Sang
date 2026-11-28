"""Lesson 1 executable contract: market identity and exchange microstructure.

Pure, read-only feature extraction from caller-supplied public market observations.
No network access, order placement, candidate ranking, or model score is produced.
Spot and derivative instruments are deliberately kept in separate identities.
"""
from __future__ import annotations

import math
from typing import Any

VERSION = "storm-genesis-market-structure-v1"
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
    number = _finite(value)
    if number is None or not number.is_integer():
        return None
    return int(number)


def _identity(instrument: dict) -> tuple[dict | None, str | None]:
    if not isinstance(instrument, dict):
        return None, "instrument_missing"
    def identifier(field: str, *, required: bool = False) -> str | None:
        value = instrument.get(field)
        if value is None and not required:
            return ""
        if not isinstance(value, str):
            return None
        normalized = value.strip()
        return normalized if normalized or not required else None

    venue_raw = identifier("venue", required=True)
    symbol_raw = identifier("symbol", required=True)
    type_raw = identifier("instrument_type", required=True)
    base_raw = identifier("base_asset", required=True)
    quote_raw = identifier("quote_asset", required=True)
    settlement_raw = identifier("settlement_asset")
    contract_raw = identifier("contract_id")
    if any(x is None for x in (venue_raw, symbol_raw, type_raw, base_raw, quote_raw,
                                settlement_raw, contract_raw)):
        return None, "instrument_identity_fields_must_be_strings"
    venue = venue_raw.lower()
    symbol = symbol_raw.upper()
    instrument_type = type_raw.lower()
    base = base_raw.upper()
    quote = quote_raw.upper()
    if instrument_type not in INSTRUMENT_TYPES:
        return None, "instrument_type_unknown"
    settlement = settlement_raw.upper()
    if instrument_type != "spot" and not settlement:
        return None, "derivative_settlement_asset_missing"
    contract_id = contract_raw
    if instrument_type == "dated_future" and not contract_id:
        return None, "dated_future_contract_id_missing"
    identity = {
        "venue": venue, "symbol": symbol, "instrument_type": instrument_type,
        "base_asset": base, "quote_asset": quote,
        "settlement_asset": settlement or None, "contract_id": contract_id or None,
    }
    identity["identity_key"] = "|".join((venue, symbol, instrument_type, base, quote, settlement, contract_id))
    return identity, None


def _parse_levels(rows: Any, reverse: bool) -> tuple[list[tuple[float, float]], int]:
    parsed: dict[float, float] = {}
    rejected = 0
    if not isinstance(rows, (list, tuple)):
        return [], 1
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            rejected += 1
            continue
        price, size = _finite(row[0]), _finite(row[1])
        if price is None or size is None or price <= 0 or size <= 0 or not math.isfinite(price * size):
            rejected += 1
            continue
        combined_size = parsed.get(price, 0.0) + size
        if not math.isfinite(combined_size) or not math.isfinite(price * combined_size):
            rejected += 1
            continue
        parsed[price] = combined_size
    return sorted(parsed.items(), key=lambda item: item[0], reverse=reverse), rejected


def analyze_market_structure(
    instrument: dict,
    orderbook: dict,
    trades: list | None = None,
    *,
    observed_at_ms: int,
    max_book_age_ms: int = 5_000,
    max_trade_age_ms: int = 180_000,
    depth_levels: int = 20,
    trade_instrument_identity_key: str | None = None,
) -> dict:
    """Validate and summarize one instrument's order book and public trades.

    Required normalized orderbook keys: bids, asks, timestamp_ms, instrument_identity_key.
    The order-book identity key must match the canonical instrument identity.
    A trade batch requires trade_instrument_identity_key matching that same identity.
    Invalid/missing/mismatched evidence stays explicitly unavailable; it is never imputed.
    """
    base = {
        "version": VERSION, "read_only": True, "paper_only": True,
        "entry_ready": False, "real_orders_enabled": False,
        "score": None, "score_contribution": 0.0,
        "affects_candidate_membership": False, "affects_candidate_order": False,
    }
    identity, identity_error = _identity(instrument)
    if identity_error:
        return {**base, "status": "invalid_instrument", "reason": identity_error,
                "instrument": None, "orderbook": {"status": "not_evaluated"},
                "trade_flow": {"status": "not_evaluated"}}
    base["instrument"] = identity
    try:
        now = _strict_int(observed_at_ms)
        book_age_limit = _strict_int(max_book_age_ms)
        trade_age_limit = _strict_int(max_trade_age_ms)
        levels_limit = _strict_int(depth_levels)
        if (now is None or book_age_limit is None or trade_age_limit is None or levels_limit is None
                or now <= 0 or book_age_limit < 0 or trade_age_limit < 0
                or not 1 <= levels_limit <= 200):
            raise ValueError
        max_book_age_ms, max_trade_age_ms, depth_levels = book_age_limit, trade_age_limit, levels_limit
    except (TypeError, ValueError, OverflowError):
        return {**base, "status": "invalid_request", "reason": "invalid_time_or_limits",
                "orderbook": {"status": "not_evaluated"}, "trade_flow": {"status": "not_evaluated"}}

    book = orderbook if isinstance(orderbook, dict) else {}
    book_identity_key = str(book.get("instrument_identity_key") or "").strip()
    ts = _strict_int(book.get("timestamp_ms"))
    bids, bad_bids = _parse_levels(book.get("bids"), True)
    asks, bad_asks = _parse_levels(book.get("asks"), False)
    book_status = "available"
    age_ms = None
    if not book_identity_key:
        book_status = "instrument_identity_missing"
    elif book_identity_key != identity["identity_key"]:
        book_status = "instrument_identity_mismatch"
    elif ts is None or ts <= 0:
        book_status = "timestamp_missing_or_invalid"
    else:
        age_ms = now - ts
        if age_ms < 0:
            book_status = "future_timestamp"
        elif age_ms > max_book_age_ms:
            book_status = "stale"
    if book_status == "available" and (not bids or not asks):
        book_status = "empty_or_invalid_book"
    if book_status == "available" and bids[0][0] >= asks[0][0]:
        book_status = "locked_or_crossed_book"

    book_out = {"status": book_status, "observed": book_status == "available",
                "instrument_identity_key": book_identity_key or None,
                "timestamp_ms": int(ts) if ts is not None else None,
                "age_ms": age_ms, "max_age_ms": max_book_age_ms,
                "rejected_bid_levels": bad_bids, "rejected_ask_levels": bad_asks}
    if book_status == "available":
        best_bid, bid_size = bids[0]
        best_ask, ask_size = asks[0]
        mid = best_bid / 2.0 + best_ask / 2.0
        spread = (best_ask - best_bid) / mid * 10_000.0
        top_bids, top_asks = bids[:depth_levels], asks[:depth_levels]
        try:
            bid_quote_raw = math.fsum(price * size for price, size in top_bids)
            ask_quote_raw = math.fsum(price * size for price, size in top_asks)
        except (OverflowError, ValueError):
            bid_quote_raw = ask_quote_raw = None
        bid_quote = bid_quote_raw if bid_quote_raw is not None and math.isfinite(bid_quote_raw) else None
        ask_quote = ask_quote_raw if ask_quote_raw is not None and math.isfinite(ask_quote_raw) else None
        size_scale = max(bid_size, ask_size)
        bid_weight, ask_weight = bid_size / size_scale, ask_size / size_scale
        weight_total = bid_weight + ask_weight
        microprice = best_ask * (bid_weight / weight_total) + best_bid * (ask_weight / weight_total)
        depth_imbalance = None
        if bid_quote is not None and ask_quote is not None:
            depth_scale = max(bid_quote, ask_quote)
            if depth_scale > 0:
                bid_scaled, ask_scaled = bid_quote / depth_scale, ask_quote / depth_scale
                depth_imbalance = (bid_scaled - ask_scaled) / (bid_scaled + ask_scaled)
        book_out.update({
            "best_bid": best_bid, "best_ask": best_ask, "mid_price": mid,
            "spread_bps": round(spread, 6), "microprice": round(microprice, 12),
            "microprice_edge_bps": round((microprice / mid - 1.0) * 10_000.0, 6),
            "bid_depth_quote": round(bid_quote, 8) if bid_quote is not None else None,
            "ask_depth_quote": round(ask_quote, 8) if ask_quote is not None else None,
            "depth_imbalance": round(depth_imbalance, 8) if depth_imbalance is not None else None,
            "depth_status": "available" if bid_quote is not None and ask_quote is not None else "numeric_overflow",
            "depth_levels_used": min(len(top_bids), len(top_asks)),
            "bid_levels_available": len(bids), "ask_levels_available": len(asks),
            "single_side_depth": bool(bid_quote is None or ask_quote is None or bid_quote <= 0 or ask_quote <= 0),
        })

    parsed_trades, ignored = [], {"invalid": 0, "stale": 0, "future": 0,
                                  "numeric_overflow": 0, "identity_missing": 0,
                                  "instrument_mismatch": 0}
    trade_rows = trades if isinstance(trades, list) else []
    batch_identity = str(trade_instrument_identity_key or "").strip()
    if trade_rows and not batch_identity:
        ignored["identity_missing"] += len(trade_rows)
        trade_rows = []
    elif trade_rows and batch_identity != identity["identity_key"]:
        ignored["instrument_mismatch"] += len(trade_rows)
        trade_rows = []
    for row in trade_rows:
        if not isinstance(row, dict):
            ignored["invalid"] += 1
            continue
        price, size = _finite(row.get("price")), _finite(row.get("size"))
        stamp = _strict_int(row.get("timestamp_ms"))
        side = str(row.get("side") or "").strip().lower()
        if price is None or size is None or stamp is None or price <= 0 or size <= 0 or side not in ("buy", "sell"):
            ignored["invalid"] += 1
            continue
        age = now - stamp
        if age < 0:
            ignored["future"] += 1
            continue
        if age > max_trade_age_ms:
            ignored["stale"] += 1
            continue
        notional = price * size
        if not math.isfinite(notional):
            ignored["numeric_overflow"] += 1
            continue
        parsed_trades.append((side, notional, stamp))

    try:
        buy_quote_raw = math.fsum(value for side, value, _ in parsed_trades if side == "buy")
        sell_quote_raw = math.fsum(value for side, value, _ in parsed_trades if side == "sell")
        total_traded_raw = math.fsum((buy_quote_raw, sell_quote_raw))
    except (OverflowError, ValueError):
        buy_quote_raw = sell_quote_raw = total_traded_raw = None
    trade_totals_valid = all(x is not None and math.isfinite(x)
                             for x in (buy_quote_raw, sell_quote_raw, total_traded_raw))
    buy_quote = buy_quote_raw if trade_totals_valid else None
    sell_quote = sell_quote_raw if trade_totals_valid else None
    total_traded = total_traded_raw if trade_totals_valid else None
    if not trade_totals_valid and parsed_trades:
        ignored["numeric_overflow"] += 1
    trade_flow = {
        "status": ("numeric_overflow" if parsed_trades and not trade_totals_valid else
                   ("available" if parsed_trades else "insufficient_data")),
        "valid_trade_count": len(parsed_trades),
        "buy_quote_notional": round(buy_quote, 8) if buy_quote is not None else None,
        "sell_quote_notional": round(sell_quote, 8) if sell_quote is not None else None,
        "total_quote_notional": round(total_traded, 8) if total_traded is not None else None,
        "taker_imbalance": round((buy_quote - sell_quote) / total_traded, 8)
            if trade_totals_valid and total_traded else None,
        "buy_share": round(buy_quote / total_traded, 8) if trade_totals_valid and total_traded else None,
        "first_trade_timestamp_ms": min((x[2] for x in parsed_trades), default=None),
        "last_trade_timestamp_ms": max((x[2] for x in parsed_trades), default=None),
        "ignored": ignored, "max_age_ms": max_trade_age_ms,
        "side_semantics": "exchange_reported_aggressor_side",
    }
    status = "ok" if book_status == "available" else ("partial" if parsed_trades else book_status)
    return {**base, "status": status, "orderbook": book_out, "trade_flow": trade_flow,
            "limitations": [
                "Order-book depth is displayed liquidity, not guaranteed executable liquidity.",
                "A level reduction or disappearance cannot distinguish execution from cancellation.",
                "Aggressor-side trade labels are venue-reported and are not proof of investor intent.",
                "Spot, linear perpetual, inverse perpetual, and dated futures remain separate instruments.",
                "This observation is descriptive evidence, not a directional forecast or causal claim.",
            ]}
