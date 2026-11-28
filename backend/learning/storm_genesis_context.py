"""Read-only context features for Storm Genesis lessons 6-10.

This module is deliberately independent from Radar and the 13-feature baseline.
It consumes caller-supplied, point-in-time observations only. Missing or ambiguous
inputs remain unavailable; no trade verdict, score, or order is produced.
"""
from __future__ import annotations

import math
import statistics
from typing import Any, Iterable

VERSION = "storm-genesis-context-v1"


def _num(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _rows(value: Any) -> list[dict]:
    if not isinstance(value, (list, tuple)):
        return []
    return [x for x in value if isinstance(x, dict)]


def _ts(row: dict) -> int | None:
    value = _num(row.get("timestamp_ms", row.get("close_time_ms")))
    return int(value) if value is not None else None


def _time_ok(row: dict, observed_at_ms: int) -> bool:
    ts = _ts(row)
    return ts is not None and ts <= observed_at_ms


def _positive(row: dict, key: str) -> float | None:
    value = _num(row.get(key))
    return value if value is not None and value > 0 else None


def _book_level(level: Any) -> tuple[float | None, float | None]:
    if isinstance(level, dict):
        price, quantity = _num(level.get("price")), _num(level.get("quantity", level.get("size")))
    elif isinstance(level, (list, tuple)) and len(level) >= 2:
        price, quantity = _num(level[0]), _num(level[1])
    else:
        return None, None
    if price is None or quantity is None or price <= 0 or quantity <= 0:
        return None, None
    return price, quantity


def _ohlc(rows: Any, observed_at_ms: int) -> list[dict]:
    parsed = []
    for row in _rows(rows):
        # OHLCV must be gated by the bar CLOSE time, never an ambiguous/open timestamp.
        close_ts = _num(row.get("close_time_ms"))
        if close_ts is None or close_ts > observed_at_ms:
            continue
        op, hi, lo, cl = (_positive(row, k) for k in ("open", "high", "low", "close"))
        if None in (op, hi, lo, cl) or hi < max(op, cl) or lo > min(op, cl) or hi < lo:
            continue
        parsed.append({"timestamp_ms": int(close_ts),
                       "open": op, "high": hi, "low": lo, "close": cl,
                       "volume": max(0.0, _num(row.get("volume")) or 0.0)})
    parsed.sort(key=lambda x: x["timestamp_ms"])
    dedup = {}
    for row in parsed:
        dedup[row["timestamp_ms"]] = row
    return [dedup[k] for k in sorted(dedup)]


def _mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def _std(values: list[float]) -> float | None:
    return statistics.stdev(values) if len(values) >= 2 else None


def analyze_volatility_regime(bars: Any, *, observed_at_ms: int,
                              atr_period: int = 14, history_period: int = 60) -> dict:
    """Lesson 6: ATR/realized-volatility context; regimes are descriptive only."""
    if not isinstance(observed_at_ms, int) or atr_period < 2 or history_period < atr_period:
        return {"lesson": 6, "status": "invalid_request", "score": None}
    data = _ohlc(bars, observed_at_ms)
    if len(data) < max(atr_period + 1, 4):
        return {"lesson": 6, "status": "insufficient_data", "atr": None,
                "realized_volatility": None, "regime": "unknown", "score": None}
    true_ranges = []
    log_returns = []
    for prev, cur in zip(data, data[1:]):
        true_ranges.append(max(cur["high"] - cur["low"],
                               abs(cur["high"] - prev["close"]),
                               abs(cur["low"] - prev["close"])))
        if prev["close"] > 0 and cur["close"] > 0:
            log_returns.append(math.log(cur["close"] / prev["close"]))
    atr = _mean(true_ranges[-atr_period:])
    close = data[-1]["close"]
    atr_pct = atr / close if atr is not None and close else None
    rv = _std(log_returns[-history_period:])
    rolling = []
    start = max(1, len(data) - history_period)
    for end in range(start + atr_period, len(data) + 1):
        subset = data[end - atr_period - 1:end]
        tr = [max(c["high"] - c["low"], abs(c["high"] - p["close"]),
                  abs(c["low"] - p["close"])) for p, c in zip(subset, subset[1:])]
        if len(tr) == atr_period and subset[-1]["close"] > 0:
            rolling.append(_mean(tr) / subset[-1]["close"])
    if len(rolling) < 10 or atr_pct is None:
        regime = "unknown"
        status = "insufficient_history"
    else:
        ordered = sorted(rolling)
        low_cut = ordered[max(0, int((len(ordered) - 1) * 0.25))]
        high_cut = ordered[min(len(ordered) - 1, int((len(ordered) - 1) * 0.75))]
        regime = "low" if atr_pct <= low_cut else ("high" if atr_pct >= high_cut else "normal")
        status = "available"
    return {"version": VERSION, "lesson": 6, "status": status,
            "sample_size": len(data), "atr": atr, "atr_pct": atr_pct,
            "realized_volatility": rv, "regime": regime,
            "directional_implication": "none", "score": None}


def build_support_resistance_zones(bars: Any, *, observed_at_ms: int,
                                   left_bars: int = 2, right_bars: int = 2,
                                   tolerance_pct: float = 0.003) -> dict:
    """Lesson 7: cluster confirmed pivots into zones; never infer hidden stop orders."""
    if (not isinstance(observed_at_ms, int) or left_bars < 1 or right_bars < 1
            or not 0 < tolerance_pct < 0.1):
        return {"lesson": 7, "status": "invalid_request", "zones": [], "score": None}
    data = _ohlc(bars, observed_at_ms)
    if len(data) < left_bars + right_bars + 3:
        return {"lesson": 7, "status": "insufficient_data", "zones": [], "score": None}
    pivots = []
    for i in range(left_bars, len(data) - right_bars):
        window = data[i-left_bars:i+right_bars+1]
        hi, lo = data[i]["high"], data[i]["low"]
        if hi == max(x["high"] for x in window) and sum(x["high"] == hi for x in window) == 1:
            pivots.append({"kind": "resistance", "price": hi,
                           "confirmed_at_ms": data[i+right_bars]["timestamp_ms"]})
        if lo == min(x["low"] for x in window) and sum(x["low"] == lo for x in window) == 1:
            pivots.append({"kind": "support", "price": lo,
                           "confirmed_at_ms": data[i+right_bars]["timestamp_ms"]})
    zones = []
    for kind in ("support", "resistance"):
        clusters: list[list[dict]] = []
        for pivot in sorted((p for p in pivots if p["kind"] == kind), key=lambda p: p["price"]):
            target = next((cluster for cluster in clusters
                           if abs(pivot["price"] - _mean([x["price"] for x in cluster])) /
                           _mean([x["price"] for x in cluster]) <= tolerance_pct), None)
            if target is None:
                clusters.append([pivot])
            else:
                target.append(pivot)
        for cluster in clusters:
            prices = [x["price"] for x in cluster]
            zones.append({"kind": kind, "lower": min(prices), "upper": max(prices),
                          "mid": _mean(prices), "touch_count": len(prices),
                          "last_confirmed_at_ms": max(x["confirmed_at_ms"] for x in cluster)})
    zones.sort(key=lambda z: z["mid"])
    last = data[-1]
    sweeps = []
    for z in zones:
        if z["kind"] == "resistance" and last["high"] > z["upper"] and last["close"] < z["lower"]:
            sweeps.append({"zone_mid": z["mid"], "type": "possible_failed_upside_break"})
        elif z["kind"] == "support" and last["low"] < z["lower"] and last["close"] > z["upper"]:
            sweeps.append({"zone_mid": z["mid"], "type": "possible_failed_downside_break"})
    return {"version": VERSION, "lesson": 7,
            "status": "available" if zones else "insufficient_structure",
            "zones": zones, "possible_sweeps": sweeps,
            "stop_locations_observed": False, "score": None}


def analyze_order_flow(trades: Any, orderbook: Any, *, observed_at_ms: int,
                       max_age_ms: int = 5000) -> dict:
    """Lesson 8: use explicit aggressor side; do not infer it from candle direction."""
    if not isinstance(observed_at_ms, int) or max_age_ms < 0:
        return {"lesson": 8, "status": "invalid_request", "score": None}
    valid = []
    sequence_ids = []
    for trade in _rows(trades):
        if not _time_ok(trade, observed_at_ms):
            continue
        ts = _ts(trade)
        price, qty = _positive(trade, "price"), _positive(trade, "quantity")
        side = str(trade.get("aggressor_side", "")).lower()
        if price is None or qty is None or side not in ("buy", "sell"):
            continue
        valid.append((ts, side, price * qty))
        seq = _num(trade.get("sequence"))
        if seq is not None:
            sequence_ids.append(int(seq))
    book_out = {"status": "unavailable", "imbalance": None, "spread_bps": None}
    if isinstance(orderbook, dict) and _time_ok(orderbook, observed_at_ms):
        ts = _ts(orderbook)
        bids, asks = orderbook.get("bids"), orderbook.get("asks")
        if (observed_at_ms - ts <= max_age_ms and isinstance(bids, (list, tuple))
                and isinstance(asks, (list, tuple)) and bids and asks):
            bp, bq = _book_level(bids[0])
            ap, aq = _book_level(asks[0])
            if bp and bq and ap and aq and bp < ap:
                book_out = {"status": "available", "imbalance": (bq-aq)/(bq+aq),
                            "spread_bps": (ap-bp)/((ap+bp)/2)*10000}
    buy = sum(x[2] for x in valid if x[1] == "buy")
    sell = sum(x[2] for x in valid if x[1] == "sell")
    gaps = sum(1 for a, b in zip(sorted(set(sequence_ids)), sorted(set(sequence_ids))[1:]) if b != a + 1)
    return {"version": VERSION, "lesson": 8,
            "status": "available" if valid or book_out["status"] == "available" else "insufficient_data",
            "trade_count": len(valid), "buy_notional": buy if valid else None,
            "sell_notional": sell if valid else None,
            "delta_notional": buy-sell if valid else None,
            "book": book_out, "sequence_gap_count": gaps if sequence_ids else None,
            "aggressor_side_source": "explicit_input_only",
            "absorption_is_hypothesis_not_fact": True, "score": None}


def analyze_derivatives_context(funding: Any, open_interest: Any, liquidations: Any,
                                *, observed_at_ms: int, max_age_ms: int = 300000) -> dict:
    """Lesson 9: preserve contract units and timestamps; OI has no inherent direction."""
    if not isinstance(observed_at_ms, int) or max_age_ms < 0:
        return {"lesson": 9, "status": "invalid_request", "score": None}
    def latest(value: Any, required: tuple[str, ...]) -> dict | None:
        candidates = []
        for row in _rows(value):
            if not _time_ok(row, observed_at_ms):
                continue
            ts = _ts(row)
            if observed_at_ms - ts > max_age_ms:
                continue
            if all(_num(row.get(k)) is not None for k in required) and row.get("unit"):
                candidates.append(row)
        return max(candidates, key=lambda x: _ts(x)) if candidates else None
    f = latest(funding, ("rate",))
    oi = latest(open_interest, ("value",))
    liq = [x for x in _rows(liquidations) if _time_ok(x, observed_at_ms)
           and observed_at_ms-_ts(x) <= max_age_ms
           and _positive(x, "quantity") is not None and x.get("unit")]
    output = {
        "funding": ({"rate": _num(f["rate"]), "unit": f["unit"],
                     "timestamp_ms": _ts(f)} if f else None),
        "open_interest": ({"value": _num(oi["value"]), "unit": oi["unit"],
                           "timestamp_ms": _ts(oi)} if oi else None),
        "liquidations": [{"side": str(x.get("side", "unknown")).lower(),
                          "quantity": _num(x["quantity"]), "unit": x["unit"],
                          "timestamp_ms": _ts(x)} for x in liq]
    }
    available = any((f, oi, liq))
    return {"version": VERSION, "lesson": 9,
            "status": "available" if available else "insufficient_data",
            **output, "open_interest_direction": "not_inferable_from_oi_alone",
            "funding_is_policy_rate": False, "score": None}


def analyze_market_breadth(assets: Any, *, observed_at_ms: int,
                           btc_symbol: str = "BTC") -> dict:
    """Lesson 10: point-in-time cross-sectional breadth; never invent the universe."""
    if not isinstance(observed_at_ms, int) or not isinstance(btc_symbol, str) or not btc_symbol:
        return {"lesson": 10, "status": "invalid_request", "score": None}
    valid = []
    for row in _rows(assets):
        if not _time_ok(row, observed_at_ms):
            continue
        ts = _ts(row)
        symbol = str(row.get("symbol", "")).upper()
        ret = _num(row.get("return_pct"))
        listed = row.get("is_listed")
        if not symbol or ret is None or listed is not True:
            continue
        if row.get("available_at_ms") is not None:
            avail = _num(row.get("available_at_ms"))
            if avail is None or avail > observed_at_ms:
                continue
        valid.append({"symbol": symbol, "return_pct": ret, "timestamp_ms": ts,
                      "market_cap": _positive(row, "market_cap")})
    # A common snapshot timestamp prevents mixing stale cross-sections.
    if valid:
        newest = max(x["timestamp_ms"] for x in valid)
        valid = [x for x in valid if x["timestamp_ms"] == newest]
    if len(valid) < 2:
        return {"version": VERSION, "lesson": 10, "status": "insufficient_universe",
                "asset_count": len(valid), "score": None}
    returns = [x["return_pct"] for x in valid]
    btc = next((x["return_pct"] for x in valid if x["symbol"] == btc_symbol.upper()), None)
    caps = [x for x in valid if x["market_cap"] is not None]
    total_cap = sum(x["market_cap"] for x in caps)
    btc_cap = sum(x["market_cap"] for x in caps if x["symbol"] == btc_symbol.upper())
    return {"version": VERSION, "lesson": 10, "status": "available",
            "asset_count": len(valid), "advancers": sum(x > 0 for x in returns),
            "decliners": sum(x < 0 for x in returns),
            "unchanged": sum(x == 0 for x in returns),
            "advance_decline_ratio": (sum(x > 0 for x in returns) /
                                      sum(x < 0 for x in returns)
                                      if any(x < 0 for x in returns) else None),
            "median_return_pct": statistics.median(returns),
            "btc_return_pct": btc,
            "relative_breadth_vs_btc_pct": (statistics.median(returns)-btc if btc is not None else None),
            "btc_dominance_pct": (btc_cap/total_cap*100 if total_cap > 0 and len(caps) == len(valid) else None),
            "universe_timestamp_ms": valid[0]["timestamp_ms"],
            "universe_is_point_in_time": True, "score": None}


def run_context(payload: dict) -> dict:
    """One sidecar result; caller must not mutate Radar candidates with these features."""
    if not isinstance(payload, dict):
        return {"version": VERSION, "status": "invalid_input", "score": None}
    observed = payload.get("observed_at_ms")
    if not isinstance(observed, int):
        return {"version": VERSION, "status": "invalid_request", "score": None}
    bars = payload.get("bars", [])
    return {"version": VERSION, "status": "shadow_only", "read_only": True,
            "real_orders_enabled": False, "radar_mutation": False,
            "lessons": {
                "6": analyze_volatility_regime(bars, observed_at_ms=observed),
                "7": build_support_resistance_zones(bars, observed_at_ms=observed),
                "8": analyze_order_flow(payload.get("trades"), payload.get("orderbook"),
                                       observed_at_ms=observed),
                "9": analyze_derivatives_context(payload.get("funding"), payload.get("open_interest"),
                                                  payload.get("liquidations"), observed_at_ms=observed),
                "10": analyze_market_breadth(payload.get("assets"), observed_at_ms=observed)
            }, "score_1_to_10": None, "verdict": "NOT_EVALUATED"}
