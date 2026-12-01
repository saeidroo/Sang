"""Read-only context features for Storm Genesis lessons 6-10.

Inputs are caller-supplied, point-in-time observations. Invalid, duplicated,
stale, future, or ambiguous records are never silently repaired into evidence.
No function emits a trade instruction, score, or order.
"""
from __future__ import annotations

import math
import statistics
from typing import Any


VERSION = "storm-genesis-context-v2"


def _num(value: Any) -> float | None:
    """Return a finite float; booleans are not numeric market observations."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _integer(value: Any) -> int | None:
    """Parse an exact integer timestamp/sequence without truncating values."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return int(text, 10)
        except (TypeError, ValueError, OverflowError):
            return None
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return None


def _valid_time(value: Any) -> int | None:
    parsed = _integer(value)
    return parsed if parsed is not None and parsed > 0 else None


def _valid_nonnegative_int(value: Any) -> int | None:
    parsed = _integer(value)
    return parsed if parsed is not None and parsed >= 0 else None


def _rows(value: Any) -> list[dict]:
    if not isinstance(value, (list, tuple)):
        return []
    return [row for row in value if isinstance(row, dict)]


def _ts(row: dict) -> int | None:
    raw = row.get("timestamp_ms") if "timestamp_ms" in row else row.get("close_time_ms")
    return _valid_time(raw)


def _time_state(row: dict, observed_at_ms: int, max_age_ms: int | None = None) -> str:
    timestamp = _ts(row)
    if timestamp is None:
        return "invalid_timestamp"
    if timestamp > observed_at_ms:
        return "future"
    if max_age_ms is not None and observed_at_ms - timestamp > max_age_ms:
        return "stale"
    return "valid"


def _positive(row: dict, key: str) -> float | None:
    value = _num(row.get(key))
    return value if value is not None and value > 0 else None


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    try:
        result = math.fsum(values) / len(values)
    except (OverflowError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _safe_sum(values: list[float]) -> float | None:
    if not values:
        return 0.0
    try:
        result = math.fsum(values)
    except (OverflowError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _quantile(values: list[float], probability: float) -> float | None:
    if not values or not 0.0 <= probability <= 1.0:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * probability
    low = int(math.floor(position))
    high = int(math.ceil(position))
    if low == high:
        return ordered[low]
    weight = position - low
    left, right = ordered[low], ordered[high]
    scale = max(abs(left), abs(right))
    if scale == 0.0:
        return 0.0
    result = scale * math.fsum(((left / scale) * (1.0 - weight),
                                (right / scale) * weight))
    return result if math.isfinite(result) else None


def _prepare_ohlc(
    bars: Any,
    *,
    observed_at_ms: int,
    expected_interval_ms: int | None = None,
) -> dict:
    """Validate closed OHLC bars in their supplied order; do not sort or deduplicate."""
    if not isinstance(bars, (list, tuple)):
        return {"status": "invalid_input", "bars": [], "quality": {
            "reason": "bars_must_be_a_sequence"}}
    observed = _valid_time(observed_at_ms)
    interval = (_valid_time(expected_interval_ms)
                if expected_interval_ms is not None else None)
    if observed is None or (expected_interval_ms is not None and interval is None):
        return {"status": "invalid_request", "bars": [], "quality": {
            "reason": "invalid_observation_time_or_expected_interval"}}

    accepted = []
    future_count = 0
    rejected = {"malformed": 0, "invalid_ohlc": 0, "invalid_volume": 0}
    previous_timestamp = None
    temporal_error = None

    for raw in bars:
        if not isinstance(raw, dict):
            rejected["malformed"] += 1
            continue
        close_ts = _valid_time(raw.get("close_time_ms"))
        if close_ts is None:
            rejected["malformed"] += 1
            continue
        if close_ts > observed:
            future_count += 1
            continue

        op, hi, lo, cl = (_positive(raw, key) for key in
                          ("open", "high", "low", "close"))
        if (None in (op, hi, lo, cl) or hi < max(op, cl, lo)
                or lo > min(op, cl, hi)):
            rejected["invalid_ohlc"] += 1
            continue

        volume = None
        if "volume" in raw and raw.get("volume") is not None:
            volume = _num(raw.get("volume"))
            if volume is None or volume < 0:
                rejected["invalid_volume"] += 1
                continue

        if previous_timestamp is not None:
            delta = close_ts - previous_timestamp
            if delta <= 0:
                temporal_error = "timestamps_must_be_strictly_increasing_without_duplicates"
                break
            if interval is not None and delta != interval:
                temporal_error = "candle_interval_gap_or_irregularity"
                break

        accepted.append({
            "timestamp_ms": close_ts, "open": op, "high": hi,
            "low": lo, "close": cl, "volume": volume,
        })
        previous_timestamp = close_ts

    quality = {
        "input_count": len(bars), "accepted_count": len(accepted),
        "future_rows_excluded": future_count, "rejected": rejected,
        "expected_interval_ms": interval,
        "interval_spacing_verified": interval is not None,
        "timestamps_strictly_increasing": temporal_error is None,
        "observed_at_ms": observed,
        "closed_bar_time_basis": "close_time_ms",
    }
    if temporal_error is not None:
        return {"status": "invalid_data", "bars": [], "quality": {
            **quality, "reason": temporal_error}}
    if any(rejected.values()):
        return {"status": "invalid_data", "bars": [], "quality": {
            **quality, "reason": "one_or_more_closed_rows_failed_validation"}}
    if not accepted:
        return {"status": "insufficient_data", "bars": [], "quality": quality}
    return {"status": "available", "bars": accepted, "quality": quality}


def _true_ranges(data: list[dict]) -> list[float] | None:
    values = []
    for previous, current in zip(data, data[1:]):
        candidates = (
            current["high"] - current["low"],
            abs(current["high"] - previous["close"]),
            abs(current["low"] - previous["close"]),
        )
        result = max(candidates)
        if not math.isfinite(result) or result < 0:
            return None
        values.append(result)
    return values


def analyze_volatility_regime(
    bars: Any,
    *,
    observed_at_ms: int,
    atr_period: int = 14,
    history_period: int = 60,
    expected_interval_ms: int | None = None,
) -> dict:
    """Lesson 6: SMA-ATR and unannualized realized volatility; descriptive only."""
    base = {"version": VERSION, "lesson": 6, "score": None,
            "directional_implication": "none"}
    atr_n, history_n = _valid_nonnegative_int(atr_period), _valid_nonnegative_int(history_period)
    interval = _valid_time(expected_interval_ms)
    if (atr_n is None or history_n is None or atr_n < 2
            or history_n < atr_n or _valid_time(observed_at_ms) is None
            or interval is None):
        return {**base, "status": "invalid_request",
                "reason": "valid_parameters_observation_time_and_expected_interval_required",
                "atr": None, "atr_pct": None, "realized_volatility": None,
                "regime": "unknown"}
    prepared = _prepare_ohlc(
        bars, observed_at_ms=observed_at_ms,
        expected_interval_ms=interval)
    if prepared["status"] not in ("available", "insufficient_data"):
        return {**base, "status": prepared["status"], "atr": None,
                "atr_pct": None, "realized_volatility": None, "regime": "unknown",
                "quality": prepared["quality"]}
    data = prepared["bars"]
    if len(data) < atr_n + 1:
        return {**base, "status": "insufficient_data", "sample_size": len(data),
                "atr": None, "atr_pct": None, "realized_volatility": None,
                "regime": "unknown", "quality": prepared["quality"]}

    ranges = _true_ranges(data)
    if ranges is None or len(ranges) < atr_n:
        return {**base, "status": "invalid_data", "sample_size": len(data),
                "atr": None, "atr_pct": None, "realized_volatility": None,
                "regime": "unknown", "quality": prepared["quality"]}

    atr = _mean(ranges[-atr_n:])
    close = data[-1]["close"]
    atr_pct = atr / close if atr is not None else None
    if atr_pct is not None and not math.isfinite(atr_pct):
        atr_pct = None

    log_returns = [
        math.log(current["close"]) - math.log(previous["close"])
        for previous, current in zip(data, data[1:])
    ]
    rv_values = log_returns[-history_n:]
    try:
        realized_volatility = (statistics.stdev(rv_values)
                               if len(rv_values) >= 2 else None)
    except (OverflowError, ValueError):
        realized_volatility = None
    if realized_volatility is not None and not math.isfinite(realized_volatility):
        realized_volatility = None

    rolling_atr_pct = []
    for end in range(atr_n + 1, len(data) + 1):
        subset_ranges = ranges[end - atr_n - 1:end - 1]
        if len(subset_ranges) != atr_n:
            continue
        rolling_atr = _mean(subset_ranges)
        denominator = data[end - 1]["close"]
        value = rolling_atr / denominator if rolling_atr is not None else None
        if value is not None and math.isfinite(value):
            rolling_atr_pct.append(value)

    # The current ATR% is the observation being classified. It must not be
    # included in its own reference distribution; use only earlier rolling
    # observations, then cap that prior-only history to history_period.
    historical_reference = rolling_atr_pct[:-1][-history_n:]
    if len(historical_reference) < 10 or atr_pct is None or realized_volatility is None:
        regime, status = "unknown", "insufficient_history"
        q25 = q75 = None
    else:
        q25 = _quantile(historical_reference, 0.25)
        q75 = _quantile(historical_reference, 0.75)
        if q25 is None or q75 is None:
            regime, status = "unknown", "invalid_numeric_output"
        else:
            regime = ("low" if atr_pct <= q25 else
                      ("high" if atr_pct >= q75 else "normal"))
            status = "available"

    return {
        **base, "status": status, "sample_size": len(data),
        "expected_interval_ms": interval, "atr": atr, "atr_method": "simple_moving_average_true_range",
        "atr_pct": atr_pct, "realized_volatility": realized_volatility,
        "realized_volatility_annualized": False,
        "rolling_reference_count": len(historical_reference),
        "regime_q25": q25, "regime_q75": q75, "regime": regime,
        "quality": prepared["quality"],
    }


def _cluster_price_pivots(pivots: list[dict], tolerance_pct: float) -> list[list[dict]]:
    """Deterministic bounded-range clustering; prevents mean-drift chaining."""
    clusters: list[list[dict]] = []
    ordered = sorted(pivots, key=lambda item: (item["price"], item["pivot_at_ms"]))
    for pivot in ordered:
        if not clusters:
            clusters.append([pivot])
            continue
        current = clusters[-1]
        prices = [item["price"] for item in current]
        candidate_low = min(min(prices), pivot["price"])
        candidate_high = max(max(prices), pivot["price"])
        center = candidate_low / 2.0 + candidate_high / 2.0
        width_pct = ((candidate_high - candidate_low) / center
                     if center > 0 else math.inf)
        if width_pct <= tolerance_pct:
            current.append(pivot)
        else:
            clusters.append([pivot])
    return clusters


def build_support_resistance_zones(
    bars: Any,
    *,
    observed_at_ms: int,
    left_bars: int = 2,
    right_bars: int = 2,
    tolerance_pct: float = 0.003,
    expected_interval_ms: int | None = None,
) -> dict:
    """Lesson 7: cluster unique, confirmed price pivots into descriptive zones."""
    base = {"version": VERSION, "lesson": 7, "zones": [],
            "possible_sweeps": [], "stop_locations_observed": False, "score": None}
    left_n, right_n = _valid_nonnegative_int(left_bars), _valid_nonnegative_int(right_bars)
    tolerance = _num(tolerance_pct)
    interval = _valid_time(expected_interval_ms)
    if (left_n is None or right_n is None or left_n < 1 or right_n < 1
            or tolerance is None or not 0 < tolerance < 0.1
            or _valid_time(observed_at_ms) is None or interval is None):
        return {**base, "status": "invalid_request",
                "reason": "valid_observation_time_and_expected_interval_required"}
    prepared = _prepare_ohlc(
        bars, observed_at_ms=observed_at_ms,
        expected_interval_ms=interval)
    if prepared["status"] not in ("available", "insufficient_data"):
        return {**base, "status": prepared["status"], "quality": prepared["quality"]}
    data = prepared["bars"]
    if len(data) < left_n + right_n + 3:
        return {**base, "status": "insufficient_data", "quality": prepared["quality"]}

    pivots = []
    for index in range(left_n, len(data) - right_n):
        window = data[index-left_n:index+right_n+1]
        high, low = data[index]["high"], data[index]["low"]
        if (high == max(row["high"] for row in window)
                and sum(row["high"] == high for row in window) == 1):
            pivots.append({
                "kind": "resistance", "price": high,
                "pivot_at_ms": data[index]["timestamp_ms"],
                "confirmed_at_ms": data[index + right_n]["timestamp_ms"],
            })
        if (low == min(row["low"] for row in window)
                and sum(row["low"] == low for row in window) == 1):
            pivots.append({
                "kind": "support", "price": low,
                "pivot_at_ms": data[index]["timestamp_ms"],
                "confirmed_at_ms": data[index + right_n]["timestamp_ms"],
            })

    zones = []
    for kind in ("support", "resistance"):
        kind_pivots = [item for item in pivots if item["kind"] == kind]
        for cluster in _cluster_price_pivots(kind_pivots, tolerance):
            prices = [item["price"] for item in cluster]
            lower, upper = min(prices), max(prices)
            center = lower / 2.0 + upper / 2.0
            zones.append({
                "kind": kind, "lower": lower, "upper": upper,
                "mid": _mean(prices), "touch_count": len(prices),
                "cluster_width_pct": ((upper - lower) / center) if center > 0 else None,
                "pivot_times_ms": [item["pivot_at_ms"] for item in cluster],
                "last_confirmed_at_ms": max(item["confirmed_at_ms"] for item in cluster),
            })

    zones.sort(key=lambda zone: (zone["mid"], zone["kind"]))
    last = data[-1]
    sweeps = []
    for zone in zones:
        if (zone["kind"] == "resistance" and last["high"] > zone["upper"]
                and last["close"] < zone["lower"]):
            sweeps.append({
                "zone_mid": zone["mid"], "type": "possible_failed_upside_break",
                "observed_at_ms": last["timestamp_ms"],
            })
        elif (zone["kind"] == "support" and last["low"] < zone["lower"]
              and last["close"] > zone["upper"]):
            sweeps.append({
                "zone_mid": zone["mid"], "type": "possible_failed_downside_break",
                "observed_at_ms": last["timestamp_ms"],
            })

    return {
        **base, "status": "available" if zones else "insufficient_structure",
        "zones": zones, "possible_sweeps": sweeps,
        "pivot_count": len(pivots), "quality": prepared["quality"],
    }


def _book_level(level: Any) -> tuple[float | None, float | None]:
    if isinstance(level, dict):
        price = _num(level.get("price"))
        quantity = _num(level.get("quantity", level.get("size")))
    elif isinstance(level, (list, tuple)) and len(level) >= 2:
        price, quantity = _num(level[0]), _num(level[1])
    else:
        return None, None
    if price is None or quantity is None or price <= 0 or quantity <= 0:
        return None, None
    return price, quantity


def _validated_market_context(value: Any) -> dict | None:
    """Require a complete, canonical contract before combining price and quantity."""
    if not isinstance(value, dict):
        return None
    venue = _valid_unit(value.get("venue"))
    instrument_id = _valid_unit(value.get("instrument_id"))
    quote_currency = _valid_unit(value.get("quote_currency"))
    quantity_unit = _valid_unit(value.get("quantity_unit"))
    price_basis = _valid_unit(value.get("price_basis"))
    multiplier = _num(value.get("contract_multiplier"))
    if not all((venue, instrument_id, quote_currency, quantity_unit, price_basis)):
        return None
    if multiplier is None or multiplier <= 0:
        return None
    return {
        "venue": venue.upper(),
        "instrument_id": instrument_id,
        "quote_currency": quote_currency.upper(),
        "quantity_unit": quantity_unit,
        "price_basis": price_basis,
        "contract_multiplier": multiplier,
        "sequence_scope_id": _valid_unit(value.get("sequence_scope_id")),
    }


def _row_matches_market_context(row: dict, context: dict) -> bool:
    venue = _valid_unit(row.get("venue"))
    instrument_id = _valid_unit(row.get("instrument_id"))
    quote_currency = _valid_unit(row.get("quote_currency"))
    quantity_unit = _valid_unit(row.get("quantity_unit"))
    price_basis = _valid_unit(row.get("price_basis"))
    multiplier = _num(row.get("contract_multiplier"))
    return (
        venue is not None and venue.upper() == context["venue"]
        and instrument_id == context["instrument_id"]
        and quote_currency is not None and quote_currency.upper() == context["quote_currency"]
        and quantity_unit == context["quantity_unit"]
        and price_basis == context["price_basis"]
        and multiplier is not None and multiplier == context["contract_multiplier"]
    )


def _parse_orderbook(orderbook: Any, *, observed_at_ms: int, max_age_ms: int,
                     expected_instrument_id: str | None = None,
                     expected_market_context: dict | None = None) -> dict:
    unavailable = {
        "status": "unavailable", "imbalance": None, "spread_bps": None,
        "bid_depth_quantity": None, "ask_depth_quantity": None,
        "depth_level_count": 0,
    }
    if not isinstance(orderbook, dict):
        return unavailable
    if expected_market_context is None:
        return {**unavailable, "status": "market_context_missing"}
    if (expected_instrument_id is not None
            and orderbook.get("instrument_id") != expected_instrument_id):
        return {**unavailable, "status": "instrument_mismatch"}
    if not _row_matches_market_context(orderbook, expected_market_context):
        return {**unavailable, "status": "market_context_mismatch"}
    time_state = _time_state(orderbook, observed_at_ms, max_age_ms)
    if time_state != "valid":
        return {**unavailable, "status": "stale" if time_state == "stale" else time_state}
    raw_bids, raw_asks = orderbook.get("bids"), orderbook.get("asks")
    if (not isinstance(raw_bids, (list, tuple)) or not raw_bids
            or not isinstance(raw_asks, (list, tuple)) or not raw_asks):
        return {**unavailable, "status": "invalid_levels"}

    bids, asks = [], []
    for raw in raw_bids:
        level = _book_level(raw)
        if level[0] is None:
            return {**unavailable, "status": "invalid_levels"}
        bids.append(level)
    for raw in raw_asks:
        level = _book_level(raw)
        if level[0] is None:
            return {**unavailable, "status": "invalid_levels"}
        asks.append(level)

    bid_prices, ask_prices = [x[0] for x in bids], [x[0] for x in asks]
    if len(set(bid_prices)) != len(bid_prices) or len(set(ask_prices)) != len(ask_prices):
        return {**unavailable, "status": "duplicate_price_levels"}
    bids.sort(key=lambda item: item[0], reverse=True)
    asks.sort(key=lambda item: item[0])
    best_bid, best_bid_qty = bids[0]
    best_ask, best_ask_qty = asks[0]
    if best_bid >= best_ask:
        return {**unavailable, "status": "crossed_or_locked_book"}

    # Compare equal numbers of levels on both sides.  Summing every
    # available bid against every available ask can create a false imbalance
    # when the snapshot is truncated asymmetrically.
    depth_level_count = min(len(bids), len(asks))
    matched_bids = bids[:depth_level_count]
    matched_asks = asks[:depth_level_count]
    bid_depth = _safe_sum([quantity for _, quantity in matched_bids])
    ask_depth = _safe_sum([quantity for _, quantity in matched_asks])
    bid_available_depth = _safe_sum([quantity for _, quantity in bids])
    ask_available_depth = _safe_sum([quantity for _, quantity in asks])
    if any(value is None for value in (
        bid_depth, ask_depth, bid_available_depth, ask_available_depth
    )):
        return {**unavailable, "status": "invalid_numeric_output"}
    total = bid_depth + ask_depth
    top_total = best_bid_qty + best_ask_qty
    if not math.isfinite(total) or not math.isfinite(top_total) or total <= 0:
        return {**unavailable, "status": "invalid_numeric_output"}
    midpoint = best_bid / 2.0 + best_ask / 2.0
    spread_bps = ((best_ask - best_bid) / midpoint) * 10000.0
    imbalance = (bid_depth - ask_depth) / total
    top_imbalance = (best_bid_qty - best_ask_qty) / top_total
    values = (spread_bps, imbalance, top_imbalance)
    if not all(math.isfinite(value) for value in values):
        return {**unavailable, "status": "invalid_numeric_output"}
    return {
        "status": "available", "imbalance": imbalance,
        "imbalance_method": "matched_top_n_levels",
        "top_level_imbalance": top_imbalance, "spread_bps": spread_bps,
        "bid_depth_quantity": bid_depth, "ask_depth_quantity": ask_depth,
        "bid_available_depth_quantity": bid_available_depth,
        "ask_available_depth_quantity": ask_available_depth,
        "depth_level_count": depth_level_count,
        "bid_level_count": len(bids), "ask_level_count": len(asks),
        "best_bid": best_bid, "best_ask": best_ask,
        "timestamp_ms": _ts(orderbook),
    }


def replay_orderbook_diffs(
    snapshot: Any,
    depth_events: Any,
    *,
    observed_at_ms: int,
    expected_market_context: dict,
    max_age_ms: int = 5000,
    max_depth: int = 1000,
) -> dict:
    """Offline, point-in-time L2 replay from one snapshot and sequenced price-level diffs."""
    unavailable = {
        "status": "unavailable", "imbalance": None, "spread_bps": None,
        "bid_depth_quantity": None, "ask_depth_quantity": None,
        "ofi_sum": None, "ofi_event_count": 0,
    }
    observed = _valid_time(observed_at_ms)
    age = _valid_nonnegative_int(max_age_ms)
    depth_limit = _valid_nonnegative_int(max_depth)
    context = _validated_market_context(expected_market_context)
    if (observed is None or age is None or depth_limit is None or depth_limit < 1
            or not isinstance(snapshot, dict)
            or not isinstance(depth_events, (list, tuple)) or context is None):
        return {**unavailable, "status": "invalid_request"}
    if not _row_matches_market_context(snapshot, context):
        return {**unavailable, "status": "market_context_mismatch"}
    snapshot_time = _valid_time(_ts(snapshot))
    anchor = _integer(snapshot.get("last_update_id"))
    if (snapshot_time is None or snapshot_time > observed
            or anchor is None or anchor < 0):
        return {**unavailable, "status": "invalid_or_stale_snapshot"}

    sides = {"bid": {}, "ask": {}}
    for side, key in (("bid", "bids"), ("ask", "asks")):
        raw_levels = snapshot.get(key)
        if not isinstance(raw_levels, (list, tuple)) or not raw_levels:
            return {**unavailable, "status": "invalid_snapshot_levels"}
        for raw in raw_levels:
            price, quantity = _book_level(raw)
            if price is None or quantity is None or price in sides[side]:
                return {**unavailable, "status": "invalid_snapshot_levels"}
            sides[side][price] = quantity

    def trim_book():
        sides["bid"] = dict(sorted(sides["bid"].items(), reverse=True)[:depth_limit])
        sides["ask"] = dict(sorted(sides["ask"].items())[:depth_limit])

    trim_book()
    snapshot_bid_floor = min(sides["bid"]) if sides["bid"] else None
    snapshot_ask_ceiling = max(sides["ask"]) if sides["ask"] else None
    if not sides["bid"] or not sides["ask"] or max(sides["bid"]) >= min(sides["ask"]):
        return {**unavailable, "status": "crossed_or_invalid_snapshot"}

    grouped = {}
    update_range_by_last_id = {}
    future_rows = 0
    rejected_rows = 0
    for row in depth_events:
        if not isinstance(row, dict) or not _row_matches_market_context(row, context):
            rejected_rows += 1
            continue
        event_time = _valid_time(_ts(row))
        first_id = _integer(row.get("first_update_id"))
        last_id = _integer(row.get("last_update_id"))
        side = row.get("side")
        price = _positive(row, "price")
        quantity = _num(row.get("quantity"))
        if (event_time is None or first_id is None or last_id is None
                or first_id < 0 or last_id < first_id
                or side not in ("bid", "ask") or price is None
                or quantity is None or quantity < 0):
            rejected_rows += 1
            continue
        # Diffs already represented by the snapshot anchor are expected in
        # overlapping archive windows and must be discarded before time checks.
        if last_id <= anchor:
            continue
        if event_time > observed:
            future_rows += 1
            continue
        previous_first = update_range_by_last_id.get(last_id)
        if previous_first is not None and previous_first != first_id:
            rejected_rows += 1
            continue
        update_range_by_last_id[last_id] = first_id
        key = (first_id, last_id)
        if key in grouped and grouped[key][0] != event_time:
            rejected_rows += 1
            continue
        grouped.setdefault(key, [event_time, []])[1].append((side, price, quantity))

    if rejected_rows:
        return {**unavailable, "status": "invalid_event_rows",
                "rejected_rows": rejected_rows,
                "future_rows_excluded": future_rows}
    groups = sorted(grouped.items(), key=lambda item: (item[0][1], item[0][0]))
    previous_id = anchor
    previous_time = None
    applied_groups = 0
    applied_rows = 0
    ofi_values = []
    increased_quantity = []
    reduced_or_removed_quantity = []

    def bests():
        bid_price = max(sides["bid"])
        ask_price = min(sides["ask"])
        return bid_price, sides["bid"][bid_price], ask_price, sides["ask"][ask_price]

    for (first_id, last_id), (event_time, changes) in groups:
        if last_id <= previous_id:
            continue
        if previous_time is not None and event_time < previous_time:
            return {**unavailable, "status": "event_time_regression"}
        if not (first_id <= previous_id + 1 <= last_id):
            return {**unavailable, "status": "sequence_gap",
                    "expected_update_id": previous_id + 1,
                    "received_first_update_id": first_id,
                    "last_verified_update_id": previous_id}
        old_bid, old_bid_qty, old_ask, old_ask_qty = bests()
        for side, price, quantity in changes:
            old_quantity = sides[side].get(price, 0.0)
            if quantity > old_quantity:
                increased_quantity.append(quantity - old_quantity)
            elif quantity < old_quantity:
                reduced_or_removed_quantity.append(old_quantity - quantity)
            if quantity == 0:
                sides[side].pop(price, None)
            else:
                sides[side][price] = quantity
        trim_book()
        if not sides["bid"] or not sides["ask"]:
            return {**unavailable, "status": "empty_book_after_update"}
        new_bid, new_bid_qty, new_ask, new_ask_qty = bests()
        if new_bid >= new_ask:
            return {**unavailable, "status": "crossed_book_after_update"}
        bid_ofi = (new_bid_qty if new_bid > old_bid else
                   (new_bid_qty - old_bid_qty if new_bid == old_bid else -old_bid_qty))
        ask_ofi = (-new_ask_qty if new_ask < old_ask else
                   (old_ask_qty - new_ask_qty if new_ask == old_ask else old_ask_qty))
        ofi = bid_ofi + ask_ofi
        if not math.isfinite(ofi):
            return {**unavailable, "status": "invalid_ofi"}
        ofi_values.append(ofi)
        applied_groups += 1
        applied_rows += len(changes)
        previous_id = last_id
        previous_time = event_time

    final_book_time = previous_time if previous_time is not None else snapshot_time
    if observed - final_book_time > age:
        return {**unavailable, "status": "stale_replayed_book",
                "timestamp_ms": final_book_time,
                "last_update_id": previous_id}
    bid_price, bid_qty, ask_price, ask_qty = bests()
    # A snapshot is a finite depth window. Once the best known bid falls
    # below its original captured floor, or the best known ask rises above
    # its original ceiling, unseen levels may exist closer to the market.
    # Do not publish a fabricated best price or OFI from an exhausted window.
    if (snapshot_bid_floor is None or snapshot_ask_ceiling is None
            or bid_price < snapshot_bid_floor
            or ask_price > snapshot_ask_ceiling):
        return {**unavailable, "status": "depth_window_exhausted",
                "timestamp_ms": final_book_time,
                "last_update_id": previous_id,
                "snapshot_bid_floor": snapshot_bid_floor,
                "snapshot_ask_ceiling": snapshot_ask_ceiling}
    bid_depth = _safe_sum(list(sides["bid"].values()))
    ask_depth = _safe_sum(list(sides["ask"].values()))
    total = (bid_depth + ask_depth) if bid_depth is not None and ask_depth is not None else None
    midpoint = bid_price / 2.0 + ask_price / 2.0
    spread = ((ask_price - bid_price) / midpoint * 10000.0) if midpoint > 0 else None
    imbalance = ((bid_depth - ask_depth) / total) if total and total > 0 else None
    ofi_sum = _safe_sum(ofi_values)
    if any(value is None or not math.isfinite(value) for value in
           (bid_depth, ask_depth, spread, imbalance, ofi_sum)):
        return {**unavailable, "status": "invalid_numeric_output"}
    return {
        "status": "available", "imbalance": imbalance,
        "imbalance_method": "replayed_l2_depth",
        "spread_bps": spread, "bid_depth_quantity": bid_depth,
        "ask_depth_quantity": ask_depth, "best_bid": bid_price,
        "best_ask": ask_price, "timestamp_ms": final_book_time,
        "last_update_id": previous_id, "snapshot_timestamp_ms": snapshot_time,
        "snapshot_last_update_id": anchor,
        "depth_level_count": min(len(sides["bid"]), len(sides["ask"])),
        "bid_level_count": len(sides["bid"]), "ask_level_count": len(sides["ask"]),
        "sequence_continuity_verified": True,
        "events_applied": applied_groups, "diff_rows_applied": applied_rows,
        "future_rows_excluded": future_rows, "rejected_rows": rejected_rows,
        "ofi_sum": ofi_sum, "ofi_event_count": len(ofi_values),
        "ofi_method": "top_of_book_queue_change_per_update_group",
        "increased_depth_quantity": _safe_sum(increased_quantity),
        "reduced_or_removed_depth_quantity": _safe_sum(reduced_or_removed_quantity),
        "bid_levels": [[price, quantity] for price, quantity in
                       sorted(sides["bid"].items(), reverse=True)],
        "ask_levels": [[price, quantity] for price, quantity in
                       sorted(sides["ask"].items())],
        "reduced_quantity_is_not_pure_cancellation": True,
    }


def replay_cryptostruct_orderbook_events(
    events: Any,
    *,
    expected_instrument_id: int | str,
    observed_at_ns: int,
    max_age_ns: int = 5_000_000_000,
    max_depth: int = 1000,
) -> dict:
    """Replay a CryptoStruct JSON-array depth stream using its opaque event-ID chain.

    Keep file order: adapter timestamps are receive times and are not guaranteed
    to be strictly monotonic. Event-ID predecessor equality is authoritative.
    """
    base = {
        "status": "unavailable", "best_bid": None, "best_ask": None,
        "bid_depth_quantity": None, "ask_depth_quantity": None,
        "spread_bps": None, "imbalance": None, "ofi_sum": None,
        "ofi_event_count": 0, "events_applied": 0, "snapshot_count": 0,
        "sequence_continuity_verified": False,
        "exchange_ts_used_for_alignment": False,
    }
    observed = _valid_time(observed_at_ns)
    age = _valid_nonnegative_int(max_age_ns)
    depth_limit = _valid_nonnegative_int(max_depth)
    if (not isinstance(events, (list, tuple)) or observed is None or age is None
            or depth_limit is None or depth_limit < 1
            or isinstance(expected_instrument_id, bool)
            or not isinstance(expected_instrument_id, (int, str))
            or (isinstance(expected_instrument_id, str)
                and not expected_instrument_id.strip())):
        return {**base, "status": "invalid_request"}

    bids: dict[float, float] = {}
    asks: dict[float, float] = {}
    bid_floor = None
    ask_ceiling = None
    last_event_id = None
    snapshot_effective_pending = False
    last_book_ts = None
    book_suspect = True
    snapshot_count = 0
    events_applied = 0
    ofi_values = []
    future_truncated = False
    future_events_excluded = 0
    ignored_message_count = 0
    pending_depth_reductions: dict[tuple[int, str, float], float] = {}
    pending_trade_fills: dict[tuple[int, str, float], float] = {}
    matched_execution_quantity = 0.0
    exact_execution_match_count = 0
    depth_reduction_without_exchange_timestamp = 0.0
    trade_fill_without_exchange_timestamp = 0.0
    depth_reduction_observation_count = 0
    trade_fill_observation_count = 0
    seen_trade_fill_ids: dict[str, tuple] = {}
    conflicting_trade_fill_ids = set()
    duplicate_trade_fill_count = 0
    invalid_trade_fill_id_count = 0

    def match_execution(key):
        nonlocal matched_execution_quantity, exact_execution_match_count
        reduction = pending_depth_reductions.get(key, 0.0)
        trade_quantity = pending_trade_fills.get(key, 0.0)
        matched = min(reduction, trade_quantity)
        if matched > 0:
            matched_execution_quantity += matched
            exact_execution_match_count += 1
            remaining_reduction = reduction - matched
            remaining_trade = trade_quantity - matched
            if remaining_reduction > 1e-12:
                pending_depth_reductions[key] = remaining_reduction
            else:
                pending_depth_reductions.pop(key, None)
            if remaining_trade > 1e-12:
                pending_trade_fills[key] = remaining_trade
            else:
                pending_trade_fills.pop(key, None)

    def trim():
        nonlocal bids, asks
        bids = dict(sorted(bids.items(), reverse=True)[:depth_limit])
        asks = dict(sorted(asks.items())[:depth_limit])

    def levels_from_event(value):
        if not isinstance(value, (list, tuple)):
            return None
        parsed = []
        for level in value:
            if (not isinstance(level, (list, tuple)) or len(level) < 3
                    or isinstance(level[0], bool) or level[0] not in (0, 1)):
                return None
            price = _num(level[1])
            quantity = _num(level[2])
            if price is None or price <= 0 or quantity is None or quantity < 0:
                return None
            parsed.append((level[0], price, quantity))
        return parsed if parsed else None

    def current_bests():
        if not bids or not asks:
            return None
        bid_price = max(bids)
        ask_price = min(asks)
        return bid_price, bids[bid_price], ask_price, asks[ask_price]

    for index, message in enumerate(events):
        if not isinstance(message, (list, tuple)) or not message:
            return {**base, "status": "malformed_message",
                    "message_index": index, "last_event_id": last_event_id}
        msg_type = message[0]
        if isinstance(msg_type, bool) or not isinstance(msg_type, int):
            return {**base, "status": "malformed_message", "message_index": index}
        if msg_type == 5:
            if len(message) < 5 or message[1] != expected_instrument_id:
                return {**base, "status": "instrument_mismatch",
                        "message_index": index}
            state_time = _valid_time(message[2])
            if state_time is None:
                return {**base, "status": "invalid_state_timestamp",
                        "message_index": index}
            if state_time > observed:
                if snapshot_effective_pending:
                    return {**base, "status": "snapshot_not_yet_effective",
                            "message_index": index,
                            "snapshot_count": snapshot_count}
                future_truncated = True
                future_events_excluded = len(events) - index
                break
            if snapshot_effective_pending:
                last_book_ts = state_time
                snapshot_effective_pending = False
            state = message[3]
            if state == "ERROR":
                book_suspect = True
            elif state not in ("READY",):
                return {**base, "status": "unknown_instrument_state",
                        "message_index": index}
            continue
        if msg_type not in (0, 1):
            if snapshot_effective_pending:
                if len(message) < 5 or message[1] != expected_instrument_id:
                    return {**base, "status": "invalid_first_event_after_snapshot",
                            "message_index": index}
                first_after_snapshot_ts = _valid_time(message[4])
                if first_after_snapshot_ts is None:
                    return {**base, "status": "invalid_first_event_timestamp",
                            "message_index": index}
                if first_after_snapshot_ts > observed:
                    return {**base, "status": "snapshot_not_yet_effective",
                            "message_index": index,
                            "snapshot_count": snapshot_count}
                last_book_ts = first_after_snapshot_ts
                snapshot_effective_pending = False
            if msg_type == 2:
                # Trade fills carry their own exchangeTradeTimestamp. Match
                # only exact exchange-time + price + consumed book side.
                if len(message) < 7 or message[1] != expected_instrument_id:
                    return {**base, "status": "malformed_trade_event",
                            "message_index": index}
                trade_adapter_ts = _valid_time(message[4])
                if trade_adapter_ts is None:
                    return {**base, "status": "invalid_trade_adapter_timestamp",
                            "message_index": index}
                if trade_adapter_ts > observed:
                    future_truncated = True
                    future_events_excluded = len(events) - index
                    break
                fills = message[6]
                if not isinstance(fills, (list, tuple)):
                    return {**base, "status": "invalid_trade_fills",
                            "message_index": index}
                for fill in fills:
                    if (not isinstance(fill, (list, tuple)) or len(fill) < 5
                            or isinstance(fill[0], bool) or fill[0] not in (0, 1)):
                        continue
                    price = _num(fill[1])
                    quantity = _num(fill[2])
                    fill_exchange_ts = _valid_time(fill[4])
                    if (price is None or price <= 0 or quantity is None
                            or quantity <= 0):
                        continue
                    raw_trade_id = fill[3] if len(fill) > 3 else None
                    if raw_trade_id not in (None, ""):
                        if (isinstance(raw_trade_id, bool)
                                or not isinstance(raw_trade_id, (str, int))):
                            invalid_trade_fill_id_count += 1
                            continue
                        trade_id_key = str(raw_trade_id)
                        trade_fingerprint = (
                            fill_exchange_ts, price, quantity, fill[0]
                        )
                        if trade_id_key in seen_trade_fill_ids:
                            if seen_trade_fill_ids[trade_id_key] == trade_fingerprint:
                                duplicate_trade_fill_count += 1
                            else:
                                conflicting_trade_fill_ids.add(trade_id_key)
                            continue
                        seen_trade_fill_ids[trade_id_key] = trade_fingerprint
                    trade_fill_observation_count += 1
                    if fill_exchange_ts is None:
                        trade_fill_without_exchange_timestamp += quantity
                        continue
                    consumed_book_side = "ask" if fill[0] == 0 else "bid"
                    key = (fill_exchange_ts, consumed_book_side, price)
                    pending_trade_fills[key] = (
                        pending_trade_fills.get(key, 0.0) + quantity
                    )
                    match_execution(key)
            else:
                ignored_message_count += 1
            continue
        if len(message) < 7 or message[1] != expected_instrument_id:
            return {**base, "status": "instrument_mismatch",
                    "message_index": index}
        previous_id, event_id = message[2], message[3]
        adapter_ts = _valid_time(message[4])
        if adapter_ts is None:
            return {**base, "status": "invalid_adapter_timestamp",
                    "message_index": index}
        if adapter_ts > observed:
            if snapshot_effective_pending:
                return {**base, "status": "snapshot_not_yet_effective",
                        "message_index": index, "snapshot_count": snapshot_count}
            future_truncated = True
            future_events_excluded = len(events) - index
            break
        if not isinstance(event_id, str) or not event_id.strip():
            return {**base, "status": "invalid_event_id",
                    "message_index": index}
        parsed_levels = levels_from_event(message[6])
        if parsed_levels is None:
            return {**base, "status": "invalid_book_levels",
                    "message_index": index}
        if msg_type == 0:
            # A full snapshot starts a new authoritative book segment.
            bids, asks = {}, {}
            for side, price, quantity in parsed_levels:
                target = bids if side == 0 else asks
                if price in target:
                    return {**base, "status": "duplicate_snapshot_price",
                            "message_index": index}
                if quantity > 0:
                    target[price] = quantity
            trim()
            best = current_bests()
            if best is None or best[0] >= best[2]:
                return {**base, "status": "crossed_or_invalid_snapshot",
                        "message_index": index}
            bid_floor = min(bids)
            ask_ceiling = max(asks)
            last_event_id = event_id
            last_book_ts = adapter_ts
            snapshot_effective_pending = True
            book_suspect = False
            snapshot_count += 1
            continue

        if not bids or not asks or last_event_id is None:
            return {**base, "status": "update_without_snapshot",
                    "message_index": index}
        if book_suspect:
            # After an ERROR state, skip all incremental book updates until
            # a new full snapshot establishes a fresh authoritative baseline.
            continue
        if previous_id != last_event_id:
            return {**base, "status": "event_chain_gap",
                    "message_index": index,
                    "expected_previous_event_id": last_event_id,
                    "received_previous_event_id": previous_id,
                    "last_verified_event_id": last_event_id}
        old_best = current_bests()
        if old_best is None:
            return {**base, "status": "empty_book_before_update",
                    "message_index": index}
        seen_level_keys = set()
        exchange_ts = _valid_time(message[5]) if len(message) > 5 else None
        for side, price, quantity in parsed_levels:
            level_key = (side, price)
            if level_key in seen_level_keys:
                return {**base, "status": "duplicate_update_price_level",
                        "message_index": index}
            seen_level_keys.add(level_key)
            target = bids if side == 0 else asks
            previous_quantity = target.get(price, 0.0)
            if quantity < previous_quantity:
                reduction = previous_quantity - quantity
                depth_reduction_observation_count += 1
                if exchange_ts is None:
                    depth_reduction_without_exchange_timestamp += reduction
                else:
                    book_side = "bid" if side == 0 else "ask"
                    key = (exchange_ts, book_side, price)
                    pending_depth_reductions[key] = (
                        pending_depth_reductions.get(key, 0.0) + reduction
                    )
                    match_execution(key)
            if quantity == 0:
                target.pop(price, None)
            else:
                target[price] = quantity
        trim()
        if not bids or not asks:
            return {**base, "status": "depth_window_exhausted",
                    "message_index": index,
                    "snapshot_bid_floor": bid_floor,
                    "snapshot_ask_ceiling": ask_ceiling}
        new_best = current_bests()
        if new_best is None:
            return {**base, "status": "empty_book_after_update",
                    "message_index": index}
        if new_best[0] >= new_best[2]:
            return {**base, "status": "crossed_book_after_update",
                    "message_index": index}
        bid_ofi = (new_best[1] if new_best[0] > old_best[0] else
                   (new_best[1] - old_best[1] if new_best[0] == old_best[0]
                    else -old_best[1]))
        ask_ofi = (-new_best[3] if new_best[2] < old_best[2] else
                   (old_best[3] - new_best[3] if new_best[2] == old_best[2]
                    else old_best[3]))
        ofi = bid_ofi + ask_ofi
        if not math.isfinite(ofi):
            return {**base, "status": "invalid_ofi", "message_index": index}
        ofi_values.append(ofi)
        last_event_id = event_id
        last_book_ts = adapter_ts
        snapshot_effective_pending = False
        events_applied += 1

    if not bids or not asks or snapshot_count == 0 or last_event_id is None:
        return {**base, "status": "insufficient_book_data",
                "snapshot_count": snapshot_count}
    if snapshot_effective_pending:
        return {**base, "status": "snapshot_effective_timestamp_missing",
                "snapshot_count": snapshot_count}
    if book_suspect:
        return {**base, "status": "book_suspect_until_snapshot",
                "snapshot_count": snapshot_count}
    best = current_bests()
    if best is None:
        return {**base, "status": "empty_book"}
    if (bid_floor is None or ask_ceiling is None
            or best[0] < bid_floor or best[2] > ask_ceiling):
        return {**base, "status": "depth_window_exhausted",
                "snapshot_bid_floor": bid_floor,
                "snapshot_ask_ceiling": ask_ceiling,
                "last_verified_event_id": last_event_id}
    effective_ts = last_book_ts
    if observed - effective_ts > age:
        return {**base, "status": "stale_book",
                "timestamp_ns": effective_ts,
                "last_verified_event_id": last_event_id}
    bid_depth = _safe_sum(list(bids.values()))
    ask_depth = _safe_sum(list(asks.values()))
    total = (bid_depth + ask_depth) if bid_depth is not None and ask_depth is not None else None
    midpoint = best[0] / 2.0 + best[2] / 2.0
    spread = ((best[2] - best[0]) / midpoint * 10000.0) if midpoint > 0 else None
    imbalance = ((bid_depth - ask_depth) / total) if total and total > 0 else None
    ofi_sum = _safe_sum(ofi_values)
    unattributed_reduction_quantity = (
        _safe_sum(list(pending_depth_reductions.values())) or 0.0
    ) + depth_reduction_without_exchange_timestamp
    unmatched_trade_quantity = (
        _safe_sum(list(pending_trade_fills.values())) or 0.0
    ) + trade_fill_without_exchange_timestamp
    attribution_unverified = bool(
        conflicting_trade_fill_ids or invalid_trade_fill_id_count
    )
    if attribution_unverified:
        matched_execution_quantity = None
        exact_execution_match_count = None
        unattributed_reduction_quantity = None
        unmatched_trade_quantity = None
    if any(value is None or not math.isfinite(value)
           for value in (bid_depth, ask_depth, spread, imbalance, ofi_sum)):

        return {**base, "status": "invalid_numeric_output"}
    return {
        "status": "available", "best_bid": best[0], "best_ask": best[2],
        "bid_depth_quantity": bid_depth, "ask_depth_quantity": ask_depth,
        "spread_bps": spread, "imbalance": imbalance, "ofi_sum": ofi_sum,
        "ofi_event_count": len(ofi_values), "events_applied": events_applied,
        "snapshot_count": snapshot_count, "last_event_id": last_event_id,
        "timestamp_ns": effective_ts, "snapshot_bid_floor": bid_floor,
        "snapshot_ask_ceiling": ask_ceiling,
        "sequence_continuity_verified": True,
        "event_chain_verified": True,
        "snapshot_effective_timestamp_verified": True,
        "future_events_truncated": future_truncated,
        "future_events_excluded": future_events_excluded,
        "ignored_message_count": ignored_message_count,
        "ofi_method": "top_of_book_queue_change_per_depth_event",
        "execution_attribution": {
            "status": ("unverified_conflicting_trade_ids" if attribution_unverified
                       else "available"),
            "method": "exact_exchange_trade_timestamp_price_and_consumed_side",
            "matched_execution_quantity": matched_execution_quantity,
            "exact_execution_match_count": exact_execution_match_count,
            "unattributed_depth_reduction_quantity": unattributed_reduction_quantity,
            "unmatched_trade_quantity": unmatched_trade_quantity,
            "depth_reduction_observation_count": depth_reduction_observation_count,
            "trade_fill_observation_count": trade_fill_observation_count,
            "duplicate_trade_fill_count": duplicate_trade_fill_count,
            "conflicting_trade_fill_id_count": len(conflicting_trade_fill_ids),
            "invalid_trade_fill_id_count": invalid_trade_fill_id_count,
            "depth_reduction_without_exchange_timestamp": depth_reduction_without_exchange_timestamp,
            "trade_fill_without_exchange_timestamp": trade_fill_without_exchange_timestamp,
            "match_interpretation": "exact_timestamp_price_side_coincidence_candidate_only",
            "execution_match_is_causal_proof": False,
            "cancellation_is_not_inferred": True,
        },
        "exchange_ts_used_for_alignment": False,
    }


def analyze_cryptostruct_native_archive(
    header: Any,
    events: Any,
    *,
    observed_at_ns: int,
    max_book_age_ns: int = 86_400_000_000_000,
    max_trade_age_ms: int = 86_400_000,
    max_depth: int = 1000,
) -> dict:
    """Analyze a CryptoStruct native day-file header and ordered event prefix."""
    base = {
        "version": VERSION, "lesson": 8, "score": None,
        "archive_adapter": "cryptostruct_native_jsonl",
        "archive_timestamp_basis": "adapter_timestamp_ns",
        "exchange_timestamp_used_for_alignment": False,
    }
    if not isinstance(header, dict) or not isinstance(header.get("instrument"), dict):
        return {**base, "status": "invalid_header", "book": {"status": "unavailable"},
                "trade_count": 0}
    instrument = header["instrument"]
    instrument_id = instrument.get("id")
    code = _valid_unit(instrument.get("code"))
    venue = _valid_unit(instrument.get("exchange_code"))
    base_id = instrument.get("base_underlying_id")
    quote_id = instrument.get("counter_underlying_id")
    underlyings = header.get("underlyings")
    if (isinstance(instrument_id, bool) or not isinstance(instrument_id, int)
            or code is None or venue is None or not isinstance(underlyings, list)):
        return {**base, "status": "invalid_instrument_metadata",
                "book": {"status": "unavailable"}, "trade_count": 0}
    underlying_by_id = {
        row.get("id"): row for row in underlyings
        if isinstance(row, dict) and not isinstance(row.get("id"), bool)
    }
    base_underlying = underlying_by_id.get(base_id)
    quote_underlying = underlying_by_id.get(quote_id)
    base_code = _valid_unit(base_underlying.get("code")) if base_underlying else None
    quote_code = _valid_unit(quote_underlying.get("code")) if quote_underlying else None
    multiplier = _num(instrument.get("multiplier"))
    is_inverse = instrument.get("is_inverse")
    is_quanto = instrument.get("is_quanto")
    if (base_code is None or quote_code is None or multiplier is None
            or multiplier <= 0 or is_inverse is not False or is_quanto is not False):
        return {**base, "status": "unsupported_contract_math",
                "book": {"status": "unavailable"}, "trade_count": 0,
                "instrument_id": instrument_id, "instrument_code": code,
                "is_inverse": is_inverse, "is_quanto": is_quanto,
                "contract_multiplier": multiplier}
    context = _validated_market_context({
        "venue": venue,
        "instrument_id": code,
        "quote_currency": quote_code,
        "quantity_unit": base_code,
        "price_basis": "quote_per_quantity_unit",
        "contract_multiplier": multiplier,
    })
    if context is None:
        return {**base, "status": "invalid_market_context",
                "book": {"status": "unavailable"}, "trade_count": 0}
    observed = _valid_time(observed_at_ns)
    book_age = _valid_nonnegative_int(max_book_age_ns)
    trade_age = _valid_nonnegative_int(max_trade_age_ms)
    if (observed is None or book_age is None or trade_age is None
            or not isinstance(events, (list, tuple))):
        return {**base, "status": "invalid_request",
                "book": {"status": "unavailable"}, "trade_count": 0}

    book = replay_cryptostruct_orderbook_events(
        events, expected_instrument_id=instrument_id,
        observed_at_ns=observed, max_age_ns=book_age, max_depth=max_depth,
    )
    trades = []
    rejected_trades = {"invalid_message": 0, "invalid_fill": 0,
                       "future": 0, "instrument_mismatch": 0}
    trade_event_count = 0
    for message in events:
        if not isinstance(message, (list, tuple)) or not message:
            continue
        if message[0] != 2:
            continue
        if len(message) < 7:
            rejected_trades["invalid_message"] += 1
            continue
        if message[1] != instrument_id:
            rejected_trades["instrument_mismatch"] += 1
            continue
        event_ts = _valid_time(message[4])
        if event_ts is None:
            rejected_trades["invalid_message"] += 1
            continue
        if event_ts > observed:
            rejected_trades["future"] += 1
            continue
        fills = message[6]
        if not isinstance(fills, (list, tuple)):
            rejected_trades["invalid_message"] += 1
            continue
        trade_event_count += 1
        for fill in fills:
            if (not isinstance(fill, (list, tuple)) or len(fill) < 3
                    or isinstance(fill[0], bool) or fill[0] not in (0, 1)):
                rejected_trades["invalid_fill"] += 1
                continue
            price, quantity = _num(fill[1]), _num(fill[2])
            if (price is None or price <= 0 or quantity is None or quantity <= 0):
                rejected_trades["invalid_fill"] += 1
                continue
            trade_id = fill[3] if len(fill) > 3 else None
            if trade_id is not None and not isinstance(trade_id, (str, int)):
                rejected_trades["invalid_fill"] += 1
                continue
            trades.append({
                **context,
                "timestamp_ms": event_ts // 1_000_000,
                "price": price, "quantity": quantity,
                "aggressor_side": "buy" if fill[0] == 0 else "sell",
                "trade_id": str(trade_id) if trade_id not in (None, "") else None,
            })

    trade_observed_ms = observed // 1_000_000
    trade_result = analyze_order_flow(
        trades, None, observed_at_ms=trade_observed_ms,
        max_age_ms=trade_age, expected_instrument_id=code,
        expected_market_context=context,
    )
    trade_result["rejected_archive_trades"] = rejected_trades
    trade_result["trade_event_count"] = trade_event_count
    trade_result["archive_instrument_id"] = instrument_id
    trade_result["archive_instrument_code"] = code
    trade_result["archive_venue"] = venue
    trade_result["archive_market_context"] = context
    if book.get("status") == "available":
        overall = ("available" if trade_result.get("status") == "available"
                   else "partial")
    elif trade_result.get("trade_count", 0) > 0:
        overall = "partial"
    else:
        overall = "insufficient_data"
    return {
        **base, "status": overall, "book": book,
        "trade_flow": trade_result,
        "trade_count": trade_result.get("trade_count", 0),
        "buy_notional": trade_result.get("buy_notional"),
        "sell_notional": trade_result.get("sell_notional"),
        "delta_notional": trade_result.get("delta_notional"),
        "notional_unit": context["quote_currency"],
        "market_context": context,
        "market_context_status": "verified",
        "instrument_metadata": {
            "id": instrument_id, "code": code, "exchange_code": venue,
            "type": instrument.get("type"),
            "is_inverse": is_inverse, "is_quanto": is_quanto,
            "contract_multiplier": multiplier,
        },
        "archive_event_count": len(events),
        "archive_book_event_chain_verified": book.get("event_chain_verified") is True,
        "exchange_timestamp_used_for_alignment": False,
        "score": None,
    }


def analyze_order_flow(
    trades: Any,
    orderbook: Any,
    *,
    observed_at_ms: int,
    max_age_ms: int = 5000,
    expected_instrument_id: str | None = None,
    expected_market_context: dict | None = None,
    depth_events: Any = None,
) -> dict:
    """Lesson 8: explicit aggressor-side flow under one verified contract context."""
    base = {"version": VERSION, "lesson": 8, "score": None,
            "aggressor_side_source": "explicit_input_only",
            "absorption_is_hypothesis_not_fact": True}
    observed = _valid_time(observed_at_ms)
    age = _valid_nonnegative_int(max_age_ms)
    market_context = _validated_market_context(expected_market_context)
    if (observed is None or age is None
            or (expected_instrument_id is not None
                and (not isinstance(expected_instrument_id, str)
                     or not expected_instrument_id.strip()))):
        return {**base, "status": "invalid_request", "trade_count": 0,
                "book": {"status": "unavailable"}}
    if market_context is None:
        return {**base, "status": "insufficient_data", "trade_count": 0,
                "buy_notional": None, "sell_notional": None,
                "delta_notional": None,
                "book": {"status": "market_context_missing"},
                "rejected": {"market_context_missing": 1},
                "market_context_status": "missing_or_invalid",
                "score": None}
    if (expected_instrument_id is not None
            and expected_instrument_id != market_context["instrument_id"]):
        return {**base, "status": "invalid_request", "trade_count": 0,
                "book": {"status": "instrument_context_conflict"}}

    valid = []
    rejected = {"invalid": 0, "future": 0, "stale": 0, "instrument_mismatch": 0,
                "market_context_mismatch": 0, "sequence_scope_unverified": 0,
                "duplicate": 0, "conflicting_duplicate": 0}
    ids: dict[str, tuple] = {}
    conflicting_ids = set()
    if trades is not None:
        if isinstance(trades, (list, tuple)):
            rejected["invalid"] += sum(not isinstance(row, dict) for row in trades)
        else:
            rejected["invalid"] += 1
    for trade in _rows(trades):
        time_state = _time_state(trade, observed, age)
        if time_state != "valid":
            rejected["future" if time_state == "future" else
                     ("stale" if time_state == "stale" else "invalid")] += 1
            continue
        if expected_instrument_id is not None and trade.get("instrument_id") != expected_instrument_id:
            rejected["instrument_mismatch"] += 1
            continue
        if not _row_matches_market_context(trade, market_context):
            rejected["market_context_mismatch"] += 1
            continue
        price, quantity = _positive(trade, "price"), _positive(trade, "quantity")
        side_raw = trade.get("aggressor_side")
        side = side_raw.strip().lower() if isinstance(side_raw, str) else ""
        if price is None or quantity is None or side not in ("buy", "sell"):
            rejected["invalid"] += 1
            continue
        notional = price * quantity * market_context["contract_multiplier"]
        if not math.isfinite(notional) or notional <= 0:
            rejected["invalid"] += 1
            continue
        sequence = _integer(trade.get("sequence")) if trade.get("sequence") is not None else None
        if (trade.get("sequence") is not None
                and (sequence is None or sequence < 0)):
            rejected["invalid"] += 1
            continue
        if sequence is not None:
            expected_scope = market_context.get("sequence_scope_id")
            row_scope = _valid_unit(trade.get("sequence_scope_id"))
            if expected_scope is None or row_scope != expected_scope:
                # Trade remains usable for notional, but its sequence cannot
                # safely be compared with IDs from an unknown/different stream.
                sequence = None
                rejected["sequence_scope_unverified"] += 1
        trade_id = trade.get("trade_id")
        if trade_id is not None:
            if not isinstance(trade_id, (str, int)) or isinstance(trade_id, bool):
                rejected["invalid"] += 1
                continue
            key = str(trade_id)
            fingerprint = (_ts(trade), price, quantity, side,
                           trade.get("instrument_id"))
            if key in ids:
                if ids[key] == fingerprint:
                    rejected["duplicate"] += 1
                else:
                    conflicting_ids.add(key)
                    rejected["conflicting_duplicate"] += 1
                continue
            ids[key] = fingerprint
        valid.append({
            "timestamp_ms": _ts(trade), "side": side,
            "notional": notional, "trade_id": str(trade_id) if trade_id is not None else None,
            "sequence": sequence,
        })

    if conflicting_ids:
        valid = [row for row in valid if row["trade_id"] not in conflicting_ids]

    buy = _safe_sum([row["notional"] for row in valid if row["side"] == "buy"])
    sell = _safe_sum([row["notional"] for row in valid if row["side"] == "sell"])
    numeric_ok = buy is not None and sell is not None
    delta = buy - sell if numeric_ok else None
    if delta is not None and not math.isfinite(delta):
        delta, numeric_ok = None, False

    # Build sequence diagnostics only from trades that survived all deduplication
    # and conflict exclusion. A conflicted trade ID must not create fake gaps.
    sequenced_rows = [row for row in valid if row["sequence"] is not None]
    sequence_ordered = sorted(sequenced_rows, key=lambda row: row["sequence"])
    sequence_time_order_valid = all(
        current["timestamp_ms"] > previous["timestamp_ms"]
        for previous, current in zip(sequence_ordered, sequence_ordered[1:])
    )
    unique_sequences = sorted({row["sequence"] for row in sequenced_rows})
    sequence_gap_count = (
        sum(max(0, current - previous - 1)
            for previous, current in zip(unique_sequences, unique_sequences[1:]))
        if unique_sequences and sequence_time_order_valid else None
    )
    # For a combined trade-flow/book observation, the book snapshot must
    # not post-date the latest accepted trade. A later snapshot would leak
    # state that was not available at the trade event's point in time.
    latest_trade_timestamp_ms = (
        max(row["timestamp_ms"] for row in valid) if valid else None
    )
    book = (
        replay_orderbook_diffs(
            orderbook, depth_events, observed_at_ms=observed,
            expected_market_context=market_context, max_age_ms=age,
        )
        if depth_events is not None else
        _parse_orderbook(
            orderbook, observed_at_ms=observed, max_age_ms=age,
            expected_instrument_id=expected_instrument_id,
            expected_market_context=market_context)
    )
    book_trade_alignment = "not_comparable"
    book_age_at_latest_trade_ms = None
    if book["status"] == "available" and latest_trade_timestamp_ms is not None:
        book_timestamp_ms = book["timestamp_ms"]
        if book_timestamp_ms > latest_trade_timestamp_ms:
            book = {**book, "status": "snapshot_after_latest_trade",
                    "imbalance": None, "spread_bps": None,
                    "bid_depth_quantity": None, "ask_depth_quantity": None}
            book_trade_alignment = "future_relative_to_latest_trade"
        else:
            book_age_at_latest_trade_ms = latest_trade_timestamp_ms - book_timestamp_ms
            book_trade_alignment = "snapshot_at_or_before_latest_trade"
    elif book["status"] == "available":
        book_trade_alignment = "no_accepted_trades"
    usable = bool(valid) or book["status"] == "available"
    # Missing book data is allowed; a supplied but invalid/stale book is not
    # silently hidden by otherwise-valid trade data.
    book_rejected = orderbook is not None and book["status"] != "available"
    has_rejections = any(rejected.values()) or book_rejected
    status = ("insufficient_data" if not usable else
              ("partial" if has_rejections or not numeric_ok else "available"))
    return {
        **base, "status": status, "trade_count": len(valid),
        "buy_notional": buy if numeric_ok and valid else None,
        "sell_notional": sell if numeric_ok and valid else None,
        "delta_notional": delta if valid and numeric_ok else None,
        "book": book, "sequence_gap_count": sequence_gap_count,
        "latest_trade_timestamp_ms": latest_trade_timestamp_ms,
        "book_trade_alignment": book_trade_alignment,
        "book_age_at_latest_trade_ms": book_age_at_latest_trade_ms,
        "sequence_scope_id": market_context.get("sequence_scope_id"),
        "sequence_time_order_valid": sequence_time_order_valid if sequenced_rows else None,
        "rejected": rejected, "conflicting_trade_ids_excluded": len(conflicting_ids),
        "instrument_identity_checked": True,
        "market_context_status": "verified",
        "market_context": market_context,
        "notional_unit": market_context["quote_currency"],
        "score": None,
    }


def _valid_unit(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized if normalized else None


def _matching_instrument(row: dict, expected_instrument_id: str | None) -> bool:
    return (expected_instrument_id is None
            or row.get("instrument_id") == expected_instrument_id)


def _validated_derivatives_market_context(value: Any) -> dict | None:
    """Validate the full derivative contract identity before combining feeds."""
    if not isinstance(value, dict):
        return None
    venue = _valid_unit(value.get("venue"))
    instrument_id = _valid_unit(value.get("instrument_id"))
    contract_type = _valid_unit(value.get("contract_type"))
    quote_currency = _valid_unit(value.get("quote_currency"))
    multiplier = _num(value.get("contract_multiplier"))
    if (not all((venue, instrument_id, contract_type, quote_currency))
            or multiplier is None or multiplier <= 0):
        return None
    return {
        "venue": venue.upper(),
        "instrument_id": instrument_id,
        "contract_type": contract_type.lower(),
        "quote_currency": quote_currency.upper(),
        "contract_multiplier": multiplier,
    }


def _row_matches_derivatives_context(row: dict, context: dict) -> bool:
    venue = _valid_unit(row.get("venue"))
    instrument_id = _valid_unit(row.get("instrument_id"))
    contract_type = _valid_unit(row.get("contract_type"))
    quote_currency = _valid_unit(row.get("quote_currency"))
    multiplier = _num(row.get("contract_multiplier"))
    return (
        venue is not None and venue.upper() == context["venue"]
        and instrument_id == context["instrument_id"]
        and contract_type is not None and contract_type.lower() == context["contract_type"]
        and quote_currency is not None and quote_currency.upper() == context["quote_currency"]
        and multiplier is not None and multiplier == context["contract_multiplier"]
    )


def analyze_derivatives_context(
    funding: Any,
    open_interest: Any,
    liquidations: Any,
    *,
    observed_at_ms: int,
    max_age_ms: int = 300000,
    expected_instrument_id: str | None = None,
    expected_market_context: dict | None = None,
) -> dict:
    """Lesson 9: point-in-time derivatives context; descriptive and unit-safe only."""
    base = {
        "version": VERSION, "lesson": 9, "score": None,
        "open_interest_direction": "not_inferable_from_oi_alone",
        "funding_is_policy_rate": False,
    }
    observed, age = _valid_time(observed_at_ms), _valid_nonnegative_int(max_age_ms)
    context = (_validated_derivatives_market_context(expected_market_context)
               if expected_market_context is not None else None)
    if (observed is None or age is None
            or (expected_instrument_id is not None
                and (not isinstance(expected_instrument_id, str)
                     or not expected_instrument_id.strip()))
            or (expected_market_context is not None and context is None)
            or (context is not None and expected_instrument_id is not None
                and expected_instrument_id != context["instrument_id"])):
        return {
            **base, "status": "invalid_request", "funding": None,
            "open_interest": None, "liquidations": [],
            "liquidation_totals": [], "score": None,
        }

    rejected = {
        "invalid": 0, "future": 0, "stale": 0,
        "instrument_mismatch": 0, "market_context_mismatch": 0,
        "duplicate": 0,
    }

    def source_rows(value: Any) -> list[dict]:
        if value is None:
            return []
        if not isinstance(value, (list, tuple)):
            rejected["invalid"] += 1
            return []
        rows = []
        for row in value:
            if not isinstance(row, dict):
                rejected["invalid"] += 1
            else:
                rows.append(row)
        return rows

    funding_input = source_rows(funding)
    oi_input = source_rows(open_interest)
    liquidation_input = source_rows(liquidations)
    all_inputs = funding_input + oi_input + liquidation_input

    # When no explicit instrument is supplied, a single consistent ID may be
    # inferred. A payload containing multiple instruments is never combined.
    effective_instrument_id = context["instrument_id"] if context else expected_instrument_id
    if effective_instrument_id is None:
        observed_ids = {
            row.get("instrument_id") for row in all_inputs
            if isinstance(row.get("instrument_id"), str) and row.get("instrument_id").strip()
        }
        if len(observed_ids) > 1:
            return {
                **base, "status": "invalid_data", "funding": None,
                "open_interest": None, "liquidations": [],
                "liquidation_totals": [], "score": None,
                "rejected": {**rejected, "instrument_mismatch": len(observed_ids)},
                "market_context_status": "mixed_instruments_rejected",
                "instrument_identity_checked": False,
            }
        if observed_ids:
            effective_instrument_id = next(iter(observed_ids))

    def validate_row(row: dict) -> int | None:
        state = _time_state(row, observed, age)
        if state != "valid":
            rejected["future" if state == "future" else
                     ("stale" if state == "stale" else "invalid")] += 1
            return None
        if not _matching_instrument(row, effective_instrument_id):
            rejected["instrument_mismatch"] += 1
            return None
        if context is not None and not _row_matches_derivatives_context(row, context):
            rejected["market_context_mismatch"] += 1
            return None
        return _ts(row)

    def valid_observations(rows: list[dict], value_key: str,
                           *, nonnegative: bool = False) -> list[dict]:
        result = []
        for row in rows:
            timestamp = validate_row(row)
            if timestamp is None:
                continue
            unit = _valid_unit(row.get("unit"))
            amount = _num(row.get(value_key))
            if unit is None or amount is None or (nonnegative and amount < 0):
                rejected["invalid"] += 1
                continue
            result.append({
                **row, "_timestamp": timestamp,
                "_amount": amount, "_unit": unit,
            })
        return result

    def deduplicate_snapshots(rows: list[dict]) -> tuple[list[dict], set[int]]:
        """Deduplicate identical timestamp+unit snapshots; quarantine conflicts."""
        grouped: dict[tuple[int, str], list[dict]] = {}
        for row in rows:
            grouped.setdefault((row["_timestamp"], row["_unit"]), []).append(row)
        accepted, ambiguous = [], set()
        for (timestamp, _unit), group in sorted(grouped.items()):
            values = {row["_amount"] for row in group}
            if len(values) != 1:
                ambiguous.add(timestamp)
                rejected["invalid"] += 1
                continue
            if len(group) > 1:
                rejected["duplicate"] += len(group) - 1
            accepted.append(group[0])
        return accepted, ambiguous

    funding_rows = valid_observations(funding_input, "rate")
    funding_rows, funding_ambiguous = deduplicate_snapshots(funding_rows)
    funding_out = None
    if funding_rows:
        latest_timestamp = max(row["_timestamp"] for row in funding_rows)
        latest_rows = [row for row in funding_rows
                       if row["_timestamp"] == latest_timestamp]
        latest_units = {row["_unit"] for row in latest_rows}
        if latest_timestamp not in funding_ambiguous and len(latest_units) == 1:
            latest = latest_rows[0]
            funding_out = {
                "rate": latest["_amount"], "unit": latest["_unit"],
                "timestamp_ms": latest["_timestamp"],
            }
        else:
            rejected["invalid"] += 1

    oi_rows = valid_observations(oi_input, "value", nonnegative=True)
    oi_rows, oi_ambiguous = deduplicate_snapshots(oi_rows)
    oi_out = None
    if oi_rows:
        latest_timestamp = max(row["_timestamp"] for row in oi_rows)
        latest_rows = [row for row in oi_rows
                       if row["_timestamp"] == latest_timestamp]
        latest_units = {row["_unit"] for row in latest_rows}
        if latest_timestamp not in oi_ambiguous and len(latest_units) == 1:
            latest = latest_rows[0]
            oi_out = {
                "value": latest["_amount"], "unit": latest["_unit"],
                "timestamp_ms": latest["_timestamp"],
                "change": None, "change_pct": None, "history_points": 1,
            }
            same_unit = sorted(
                (row for row in oi_rows if row["_unit"] == latest["_unit"]),
                key=lambda item: item["_timestamp"],
            )
            if len(same_unit) >= 2:
                first = same_unit[0]
                change = latest["_amount"] - first["_amount"]
                change_pct = (
                    change / first["_amount"] * 100.0
                    if first["_amount"] > 0 and math.isfinite(change) else None
                )
                if change_pct is not None and not math.isfinite(change_pct):
                    change_pct = None
                oi_out.update({
                    "change": change if math.isfinite(change) else None,
                    "change_pct": change_pct,
                    "history_points": len(same_unit),
                    "change_window_start_ms": first["_timestamp"],
                })
        else:
            rejected["invalid"] += 1

    liquidation_rows = []
    seen_ids: dict[str, tuple] = {}
    conflicting_ids: set[str] = set()
    for row in liquidation_input:
        timestamp = validate_row(row)
        if timestamp is None:
            continue
        quantity = _positive(row, "quantity")
        unit = _valid_unit(row.get("unit"))
        side_raw = row.get("side", "unknown")
        side = side_raw.strip().lower() if isinstance(side_raw, str) else ""
        source_side_code = row.get("source_side_code")
        if (quantity is None or unit is None or side not in ("long", "short", "unknown")
                or (source_side_code is not None
                    and (isinstance(source_side_code, bool)
                         or source_side_code not in (0, 1)))):
            rejected["invalid"] += 1
            continue
        bankruptcy_price = None
        if row.get("bankruptcy_price") is not None:
            bankruptcy_price = _positive(row, "bankruptcy_price")
            if bankruptcy_price is None:
                rejected["invalid"] += 1
                continue
        event_id = row.get("liquidation_id")
        if event_id is not None:
            if (isinstance(event_id, bool)
                    or not isinstance(event_id, (str, int))
                    or (isinstance(event_id, str) and not event_id.strip())
                    or (isinstance(event_id, int) and event_id < 0)):
                rejected["invalid"] += 1
                continue
            key = str(event_id)
            fingerprint = (
                timestamp, quantity, unit, side, row.get("instrument_id"),
                row.get("venue"), row.get("contract_type"),
                row.get("quote_currency"), row.get("contract_multiplier"),
                bankruptcy_price, source_side_code,
            )
            if key in seen_ids:
                if seen_ids[key] != fingerprint:
                    conflicting_ids.add(key)
                    rejected["invalid"] += 1
                else:
                    rejected["duplicate"] += 1
                continue
            seen_ids[key] = fingerprint
        liquidation_rows.append({
            "side": side, "quantity": quantity, "unit": unit,
            "timestamp_ms": timestamp,
            "liquidation_id": str(event_id) if event_id is not None else None,
            "bankruptcy_price": bankruptcy_price,
            "source_side_code": source_side_code,
        })

    if conflicting_ids:
        liquidation_rows = [
            row for row in liquidation_rows
            if row["liquidation_id"] not in conflicting_ids
        ]

    totals: dict[tuple[str, str], list[float]] = {}
    for row in liquidation_rows:
        totals.setdefault((row["unit"], row["side"]), []).append(row["quantity"])
    liquidation_totals = []
    for (unit, side), amounts in sorted(totals.items()):
        total = _safe_sum(amounts)
        if total is None:
            rejected["invalid"] += 1
        liquidation_totals.append({
            "unit": unit, "side": side, "quantity": total,
            "event_count": len(amounts),
        })

    available = any((funding_out is not None, oi_out is not None, liquidation_rows))
    # A timestamp-valid but anonymous derivatives payload cannot be certified as
    # evidence for a particular Radar instrument. Keep descriptive metrics for
    # audit, but prevent the lesson from presenting itself as fully available.
    identity_unverified = effective_instrument_id is None
    market_context_unverified = context is None
    status = ("insufficient_data" if not available else
              ("partial" if any(rejected.values()) or market_context_unverified else "available"))
    market_context_status = (
        "verified" if context is not None else
        ("instrument_id_checked" if effective_instrument_id is not None else "unverified")
    )
    return {
        **base, "status": status, "funding": funding_out,
        "open_interest": oi_out, "liquidations": liquidation_rows,
        "liquidation_totals": liquidation_totals,
        "rejected": rejected,
        "conflicting_liquidation_ids_excluded": len(conflicting_ids),
        "instrument_identity_checked": effective_instrument_id is not None,
        "instrument_identity_unverified": identity_unverified,
        "market_context_unverified": market_context_unverified,
        "market_context_status": market_context_status,
        "market_context": context,
        "coverage": {
            "funding_available": funding_out is not None,
            "open_interest_available": oi_out is not None,
            "liquidation_event_count": len(liquidation_rows),
            "all_three_streams_available": (
                funding_out is not None and oi_out is not None
                and bool(liquidation_rows)
            ),
        },
        "score": None,
    }


def analyze_cryptostruct_derivatives_archive(
    header: Any,
    events: Any,
    *,
    observed_at_ns: int,
    max_age_ns: int = 300_000_000_000,
) -> dict:
    """Replay native CryptoStruct funding, liquidation and OI events offline.

    Adapter/receive timestamps are used for point-in-time ordering. Liquidation
    rows retain their per-event exchange timestamp when present. The source's
    generic liquidation side code is deliberately not interpreted as long/short.
    """
    base = {
        "version": VERSION, "lesson": 9, "score": None,
        "archive_adapter": "cryptostruct_native_derivatives_jsonl",
        "archive_timestamp_basis": "adapter_timestamp_ns",
        "funding_is_policy_rate": False,
        "open_interest_direction": "not_inferable_from_oi_alone",
    }
    if not isinstance(header, dict) or not isinstance(header.get("instrument"), dict):
        return {**base, "status": "invalid_header", "funding": None,
                "open_interest": None, "liquidations": []}
    if not isinstance(events, (list, tuple)):
        return {**base, "status": "invalid_request", "funding": None,
                "open_interest": None, "liquidations": []}

    instrument = header["instrument"]
    instrument_id = instrument.get("id")
    code = _valid_unit(instrument.get("code"))
    venue = _valid_unit(instrument.get("exchange_code"))
    contract_type = _valid_unit(instrument.get("type"))
    underlyings = header.get("underlyings")
    multiplier = _num(instrument.get("multiplier"))
    if (isinstance(instrument_id, bool) or not isinstance(instrument_id, int)
            or code is None or venue is None or contract_type is None
            or not isinstance(underlyings, list) or multiplier is None
            or multiplier <= 0):
        return {**base, "status": "invalid_instrument_metadata",
                "funding": None, "open_interest": None, "liquidations": []}
    if (contract_type.lower() == "spot"
            or instrument.get("is_inverse") is not False
            or instrument.get("is_quanto") is not False):
        return {**base, "status": "unsupported_contract_math",
                "funding": None, "open_interest": None, "liquidations": [],
                "instrument_metadata": {
                    "id": instrument_id, "code": code, "venue": venue,
                    "contract_type": contract_type,
                    "is_inverse": instrument.get("is_inverse"),
                    "is_quanto": instrument.get("is_quanto"),
                    "contract_multiplier": multiplier,
                }}
    underlying_by_id = {
        row.get("id"): row for row in underlyings
        if isinstance(row, dict) and not isinstance(row.get("id"), bool)
    }
    base_underlying = underlying_by_id.get(instrument.get("base_underlying_id"))
    quote_underlying = underlying_by_id.get(instrument.get("counter_underlying_id"))
    base_currency = (_valid_unit(base_underlying.get("code"))
                     if base_underlying else None)
    quote_currency = (_valid_unit(quote_underlying.get("code"))
                      if quote_underlying else None)
    if base_currency is None or quote_currency is None:
        return {**base, "status": "invalid_instrument_underlyings",
                "funding": None, "open_interest": None, "liquidations": []}

    observed = _valid_time(observed_at_ns)
    max_age = _valid_nonnegative_int(max_age_ns)
    if observed is None or max_age is None:
        return {**base, "status": "invalid_request", "funding": None,
                "open_interest": None, "liquidations": []}

    raw_interval = instrument.get("funding_interval")
    interval_seconds = _integer(raw_interval)
    funding_interval_ms = (
        interval_seconds * 1000
        if interval_seconds is not None and interval_seconds > 0 else None
    )
    context = {
        "venue": venue,
        "instrument_id": code,
        "contract_type": contract_type,
        "quote_currency": quote_currency,
        "contract_multiplier": multiplier,
    }
    row_context = {
        "venue": venue, "instrument_id": code,
        "contract_type": contract_type, "quote_currency": quote_currency,
        "contract_multiplier": multiplier,
    }
    rejected = {
        "malformed_event": 0, "instrument_mismatch": 0, "invalid_funding": 0,
        "invalid_open_interest": 0, "invalid_liquidation": 0,
        "future": 0, "stale": 0,
    }
    chain = {
        "funding": {"events": 0, "gaps": 0, "first_predecessor": None,
                    "last_event_id": None},
        "liquidations": {"events": 0, "gaps": 0, "first_predecessor": None,
                         "last_event_id": None},
        "open_interest": {"events": 0, "gaps": 0, "first_predecessor": None,
                          "last_event_id": None},
    }
    funding_by_next: dict[int, dict] = {}
    conflicting_funding_next: set[int] = set()
    funding_duplicate_count = 0
    funding_revision_count = 0
    funding_conflict_count = 0
    instrument_state_error_count = 0
    instrument_state_ready_count = 0
    oi_zero_placeholder_count = 0
    funding_rows = []
    oi_rows = []
    liquidation_rows = []

    def valid_stream_clock(adapter_ts: Any) -> int | None:
        timestamp = _valid_time(adapter_ts)
        if timestamp is None:
            return None
        if timestamp > observed:
            rejected["future"] += 1
            return None
        if observed - timestamp > max_age:
            rejected["stale"] += 1
            return None
        return timestamp

    def check_chain(message: list, stream_name: str) -> bool:
        stream = chain[stream_name]
        previous_id, event_id = message[2], message[3]
        if (not isinstance(previous_id, str) or not isinstance(event_id, str)
                or not event_id.strip()):
            rejected["malformed_event"] += 1
            return False
        if stream["events"] == 0 or stream["last_event_id"] is None:
            stream["first_predecessor"] = previous_id
        elif previous_id != stream["last_event_id"]:
            stream["gaps"] += 1
        stream["events"] += 1
        stream["last_event_id"] = event_id
        return True

    for raw in events:
        if not isinstance(raw, (list, tuple)) or not raw:
            rejected["malformed_event"] += 1
            continue
        msg_type = raw[0]
        if msg_type == 5:
            if len(raw) >= 5 and raw[1] == instrument_id:
                if raw[3] == "ERROR":
                    instrument_state_error_count += 1
                    for stream_name in ("liquidations", "open_interest"):
                        chain[stream_name]["last_event_id"] = None
                elif raw[3] == "READY":
                    instrument_state_ready_count += 1
                else:
                    rejected["malformed_event"] += 1
            continue
        if msg_type not in (9, 17, 18):
            continue
        if len(raw) < 7:
            rejected["malformed_event"] += 1
            continue
        if raw[1] != instrument_id:
            rejected["instrument_mismatch"] += 1
            continue
        adapter_ts_ns = valid_stream_clock(raw[4])
        if adapter_ts_ns is None:
            continue
        timestamp_ms = adapter_ts_ns // 1_000_000
        event_id = raw[3]

        if msg_type == 9:
            if not check_chain(raw, "funding"):
                continue
            if funding_interval_ms is None:
                rejected["invalid_funding"] += 1
                continue
            data = raw[6]
            if not isinstance(data, (list, tuple)) or len(data) < 2:
                rejected["invalid_funding"] += 1
                continue
            rate = _num(data[0])
            next_funding_ns = _valid_time(data[1])
            predicted = _num(data[2]) if len(data) > 2 and data[2] is not None else None
            if rate is None or next_funding_ns is None:
                rejected["invalid_funding"] += 1
                continue
            record = {
                **row_context, "timestamp_ms": timestamp_ms,
                "rate": rate, "unit": f"fraction_per_{interval_seconds}s",
                "next_funding_timestamp_ms": next_funding_ns // 1_000_000,
                "predicted_rate": predicted,
            }
            key = next_funding_ns
            if key in conflicting_funding_next:
                continue
            if key in funding_by_next:
                existing = funding_by_next[key]
                if timestamp_ms > existing["timestamp_ms"]:
                    # Funding is periodically republished as current state.
                    # Keep the latest publication for the same settlement interval.
                    funding_by_next[key] = record
                    funding_revision_count += 1
                elif timestamp_ms < existing["timestamp_ms"]:
                    funding_duplicate_count += 1
                elif (existing["rate"] == rate
                      and existing.get("predicted_rate") == predicted):
                    funding_duplicate_count += 1
                else:
                    funding_by_next.pop(key, None)
                    conflicting_funding_next.add(key)
                    funding_conflict_count += 1
                    rejected["invalid_funding"] += 1
                continue
            funding_by_next[key] = record

        elif msg_type == 18:
            if not check_chain(raw, "open_interest"):
                continue
            value = _num(raw[6])
            # OI messages may publish a zero before the first valid snapshot
            # after subscription/reconnect. The format reference identifies
            # that leading zero as "not received yet", not true zero OI.
            if value == 0:
                oi_zero_placeholder_count += 1
                continue
            if value is None or value < 0:
                rejected["invalid_open_interest"] += 1
                continue
            oi_rows.append({
                **row_context, "timestamp_ms": timestamp_ms,
                "value": value, "unit": "contracts",
            })

        elif msg_type == 17:
            if not check_chain(raw, "liquidations"):
                continue
            data = raw[6]
            if not isinstance(data, (list, tuple)):
                rejected["invalid_liquidation"] += 1
                continue
            for index, item in enumerate(data):
                if not isinstance(item, (list, tuple)) or len(item) < 4:
                    rejected["invalid_liquidation"] += 1
                    continue
                side_code = item[0]
                bankruptcy_price = _positive({"price": item[1]}, "price")
                quantity = _positive({"quantity": item[2]}, "quantity")
                exchange_ts_ns = _integer(item[3])
                if (isinstance(side_code, bool) or side_code not in (0, 1)
                        or bankruptcy_price is None or quantity is None
                        or exchange_ts_ns is None or exchange_ts_ns < 0):
                    rejected["invalid_liquidation"] += 1
                    continue
                effective_ts_ns = exchange_ts_ns if exchange_ts_ns > 0 else adapter_ts_ns
                if effective_ts_ns > observed:
                    rejected["future"] += 1
                    continue
                if observed - effective_ts_ns > max_age:
                    rejected["stale"] += 1
                    continue
                base_quantity = quantity * multiplier
                if not math.isfinite(base_quantity) or base_quantity <= 0:
                    rejected["invalid_liquidation"] += 1
                    continue
                liquidation_rows.append({
                    **row_context,
                    "timestamp_ms": effective_ts_ns // 1_000_000,
                    "quantity": quantity, "unit": "contracts",
                    # The source specification does not define whether side
                    # identifies the liquidated position or forced order.
                    "side": "unknown", "source_side_code": side_code,
                    "bankruptcy_price": bankruptcy_price,
                    "liquidation_id": f"{event_id}:{index}",
                    "base_units_quantity": base_quantity,
                })

    funding_rows = list(funding_by_next.values())
    funding_rows.sort(key=lambda row: row["timestamp_ms"])
    oi_rows.sort(key=lambda row: row["timestamp_ms"])
    normalized = analyze_derivatives_context(
        funding_rows, oi_rows, liquidation_rows,
        observed_at_ms=observed // 1_000_000,
        max_age_ms=max_age // 1_000_000,
        expected_market_context=context,
    )
    if normalized.get("funding") is not None:
        current_next = funding_rows[-1]
        normalized["funding"]["next_funding_timestamp_ms"] = (
            current_next["next_funding_timestamp_ms"]
        )
        normalized["funding"]["predicted_rate"] = current_next["predicted_rate"]
        normalized["funding"]["funding_interval_ms"] = funding_interval_ms
    if normalized.get("open_interest") is not None:
        base_value = normalized["open_interest"]["value"] * multiplier
        normalized["open_interest"]["base_units_value"] = (
            base_value if math.isfinite(base_value) else None
        )
    for row in normalized.get("liquidations", []):
        base_quantity = row["quantity"] * multiplier
        row["base_units_quantity"] = (
            base_quantity if math.isfinite(base_quantity) else None
        )

    chain_gaps = sum(stream["gaps"] for stream in chain.values())
    all_streams = (
        normalized.get("funding") is not None
        and normalized.get("open_interest") is not None
        and bool(normalized.get("liquidations"))
    )
    any_stream = (
        normalized.get("funding") is not None
        or normalized.get("open_interest") is not None
        or bool(normalized.get("liquidations"))
    )
    quality_issues = (
        any(rejected.values()) or chain_gaps > 0
        or instrument_state_error_count > 0
        or funding_conflict_count > 0
        or normalized.get("status") == "partial"
    )
    status = (
        "insufficient_data" if not any_stream else
        ("available" if all_streams and not quality_issues else "partial")
    )
    return {
        **base, **normalized, "status": status,
        "archive_market_context": context,
        "archive_market_context_status": "header_structurally_validated",
        "instrument_metadata": {
            "id": instrument_id, "code": code, "venue": venue,
            "contract_type": contract_type, "base_currency": base_currency,
            "quote_currency": quote_currency,
            "contract_multiplier": multiplier,
            "funding_interval_seconds": interval_seconds,
        },
        "funding_interval_ms": funding_interval_ms,
        "funding_duplicate_count": funding_duplicate_count,
        "funding_revision_count": funding_revision_count,
        "funding_conflict_count": funding_conflict_count,
        "instrument_state_error_count": instrument_state_error_count,
        "instrument_state_ready_count": instrument_state_ready_count,
        "open_interest_zero_placeholder_count": oi_zero_placeholder_count,
        "stream_chains": chain,
        "stream_chain_gaps": chain_gaps,
        "archive_rejected": rejected,
        "coverage": {
            "funding": normalized.get("funding") is not None,
            "open_interest": normalized.get("open_interest") is not None,
            "liquidations": bool(normalized.get("liquidations")),
            "all_three_streams": all_streams,
        },
        "open_interest_unit_semantics": "venue_contract_units",
        "open_interest_base_unit_multiplier_applied": multiplier,
        "liquidation_side_interpretation": "unknown_not_defined_by_source_spec",
        "liquidation_price_semantics": "bankruptcy_price_not_execution_price",
        "liquidation_coverage_semantics": "recorded_events_only_not_guaranteed_complete",
        "archive_provenance": (
            "CryptoStruct native file header and event messages; "
            "structural validation only, not independent provider authentication"
        ),
        "score": None,
    }

def analyze_market_breadth(
    assets: Any,
    *,
    observed_at_ms: int,
    btc_symbol: str = "BTC",
    max_age_ms: int = 86400000,
    universe_metadata: dict | None = None,
) -> dict:
    """Lesson 10: point-in-time breadth; true market dominance needs a complete universe."""
    base = {"version": VERSION, "lesson": 10, "score": None,
            "universe_is_point_in_time": True}
    observed, age = _valid_time(observed_at_ms), _valid_nonnegative_int(max_age_ms)
    if (observed is None or age is None or not isinstance(btc_symbol, str)
            or not btc_symbol.strip()):
        return {**base, "status": "invalid_request"}

    candidates = []
    rejected = {"invalid": 0, "future": 0, "stale": 0, "not_listed": 0,
                "future_availability": 0}
    for row in _rows(assets):
        state = _time_state(row, observed, age)
        if state != "valid":
            rejected["future" if state == "future" else
                     ("stale" if state == "stale" else "invalid")] += 1
            continue
        if row.get("is_listed") is not True:
            rejected["not_listed"] += 1
            continue
        symbol_raw = row.get("symbol")
        symbol = symbol_raw.strip().upper() if isinstance(symbol_raw, str) else ""
        return_pct = _num(row.get("return_pct"))
        if not symbol or return_pct is None:
            rejected["invalid"] += 1
            continue
        availability_supplied = row.get("available_at_ms") is not None
        available_at = _valid_time(row.get("available_at_ms")) if availability_supplied else None
        if availability_supplied and (
                available_at is None or available_at < _ts(row)):
            rejected["invalid"] += 1
            continue
        if available_at is not None and available_at > observed:
            rejected["future_availability"] += 1
            continue
        cap_raw = row.get("market_cap")
        market_cap = _num(cap_raw) if cap_raw is not None else None
        if cap_raw is not None and (market_cap is None or market_cap <= 0):
            market_cap = None
            rejected["invalid"] += 1
        candidates.append({
            "symbol": symbol, "return_pct": return_pct,
            "timestamp_ms": _ts(row), "market_cap": market_cap,
            "availability_verified": available_at is not None,
        })

    if not candidates:
        return {**base, "status": "insufficient_universe", "asset_count": 0,
                "rejected": rejected, "universe_complete": False}

    newest = max(item["timestamp_ms"] for item in candidates)
    selected = [item for item in candidates if item["timestamp_ms"] == newest]
    duplicate_symbols = len(selected) - len({item["symbol"] for item in selected})
    if duplicate_symbols:
        return {**base, "status": "invalid_data", "asset_count": len(selected),
                "duplicate_symbol_count": duplicate_symbols, "rejected": rejected,
                "universe_complete": False, "btc_dominance_pct": None}

    returns = [item["return_pct"] for item in selected]
    btc = next((item["return_pct"] for item in selected
                if item["symbol"] == btc_symbol.strip().upper()), None)
    caps = [item for item in selected if item["market_cap"] is not None]
    total_cap = _safe_sum([item["market_cap"] for item in caps])
    btc_cap_values = [item["market_cap"] for item in caps
                      if item["symbol"] == btc_symbol.strip().upper()]
    btc_cap = _safe_sum(btc_cap_values) if btc_cap_values else None

    meta = universe_metadata if isinstance(universe_metadata, dict) else {}
    expected_count = _valid_nonnegative_int(meta.get("expected_member_count"))
    meta_time = _valid_time(meta.get("snapshot_timestamp_ms"))
    available_time = _valid_time(meta.get("available_at_ms"))
    universe_id = _valid_unit(meta.get("universe_id"))
    source = _valid_unit(meta.get("source"))
    universe_complete = (
        meta.get("is_complete") is True
        and expected_count is not None and expected_count == len(selected)
        and meta_time == newest
        and available_time is not None and newest <= available_time <= observed
        and universe_id is not None and source is not None
        and rejected["invalid"] == 0 and rejected["future_availability"] == 0
        and rejected["future"] == 0 and rejected["stale"] == 0
        and all(item["availability_verified"] for item in selected)
        and duplicate_symbols == 0
    )

    if len(selected) < 2:
        return {**base, "status": "insufficient_universe",
                "asset_count": len(selected), "rejected": rejected,
                "universe_complete": False, "universe_timestamp_ms": newest}

    ratio = None
    advancers = sum(value > 0 for value in returns)
    decliners = sum(value < 0 for value in returns)
    if decliners > 0:
        ratio = advancers / decliners
    dominance = None
    if (universe_complete and len(caps) == len(selected) and total_cap is not None
            and total_cap > 0 and btc_cap is not None):
        dominance = btc_cap / total_cap * 100.0
        if not math.isfinite(dominance):
            dominance = None

    return {
        **base, "status": "available" if universe_complete else "partial",
        "asset_count": len(selected), "advancers": advancers,
        "decliners": decliners,
        "unchanged": sum(value == 0 for value in returns),
        "advance_decline_ratio": ratio,
        "median_return_pct": statistics.median(returns),
        "btc_return_pct": btc,
        "relative_breadth_vs_btc_pct": (
            statistics.median(returns) - btc if btc is not None else None),
        "btc_dominance_pct": dominance,
        "universe_timestamp_ms": newest,
        "universe_id": universe_id, "universe_source": source,
        "universe_complete": universe_complete,
        "universe_metadata_validation": "structural_only_not_provider_authentication",
        "expected_member_count": expected_count,
        "rejected": rejected, "duplicate_symbol_count": 0,
        "score": None,
    }


def analyze_crypto_lob_stream_archive(
    snapshot_rows: Any,
    depth_rows: Any,
    trade_rows: Any,
    *,
    observed_at_ms: int,
    expected_market_context: dict,
    max_age_ms: int = 5000,
    max_depth: int = 1000,
) -> dict:
    """Adapt crypto-lob-stream Parquet row schemas into the offline Lesson 8 engine.

    timestamp_ms is intentionally the shared local receive clock. exchange_ts
    is preserved as provenance but never mixed into receive-time ordering.
    """
    base = {
        "version": VERSION, "lesson": 8, "score": None,
        "archive_adapter": "crypto_lob_stream",
        "archive_timestamp_basis": "timestamp_ms_local_receive",
        "archive_sequence_semantics": "real_exchange_update_ids_required",
        "exchange_ts_used_for_alignment": False,
    }
    context = _validated_market_context(expected_market_context)
    observed = _valid_time(observed_at_ms)
    age = _valid_nonnegative_int(max_age_ms)
    depth_limit = _valid_nonnegative_int(max_depth)
    if (context is None or observed is None or age is None
            or depth_limit is None or depth_limit < 1
            or not all(isinstance(rows, (list, tuple))
                       for rows in (snapshot_rows, depth_rows, trade_rows))):
        return {**base, "status": "invalid_request", "trade_count": 0,
                "book": {"status": "unavailable"}, "score": None}

    expected_exchange = context["venue"].lower()
    expected_asset = context["instrument_id"]
    # This replay requires genuine exchange update IDs, not timestamp fallbacks.
    sequence_backed_venues = {
        "binance", "binance_futures", "okx", "okx_swap",
        "bybit", "bybit_linear",
    }
    if expected_exchange not in sequence_backed_venues:
        return {**base, "status": "unsupported_sequence_semantics",
                "trade_count": 0, "book": {"status": "unsupported_sequence_semantics"},
                "archive_market_verified": True,
                "archive_sequence_semantics": "real_exchange_update_ids_required"}

    def same_market(row: dict) -> bool:
        exchange = _valid_unit(row.get("exchange"))
        asset = _valid_unit(row.get("asset"))
        return (exchange is not None and exchange.lower() == expected_exchange
                and asset == expected_asset)

    raw_counts = {
        "snapshot_rows": len(snapshot_rows),
        "depth_rows": len(depth_rows),
        "trade_rows": len(trade_rows),
    }
    rejected = {"malformed_snapshot": 0, "malformed_depth": 0,
                "malformed_trade": 0, "invalid_exchange_ts": 0,
                "market_mismatch": 0, "missing_exchange_ts_schema": 0}
    exchange_ts_depth_present = 0
    exchange_ts_depth_null = 0
    snapshot_groups: dict[tuple[int, int], dict] = {}
    for row in snapshot_rows:
        if not isinstance(row, dict):
            rejected["malformed_snapshot"] += 1
            continue
        if not same_market(row):
            rejected["market_mismatch"] += 1
            continue
        timestamp = _valid_time(row.get("timestamp_ms"))
        anchor = _integer(row.get("last_update_id"))
        side = row.get("side")
        price, quantity = _positive(row, "price"), _positive(row, "quantity")
        if (timestamp is None or anchor is None or anchor < 0
                or side not in ("bid", "ask") or price is None or quantity is None):
            rejected["malformed_snapshot"] += 1
            continue
        if timestamp > observed:
            continue
        key = (timestamp, anchor)
        group = snapshot_groups.setdefault(key, {"bids": [], "asks": []})
        group["bids" if side == "bid" else "asks"].append([price, quantity])

    if rejected["malformed_snapshot"]:
        return {**base, "status": "invalid_snapshot_rows", "trade_count": 0,
                "book": {"status": "invalid_snapshot_rows"},
                "archive_raw_counts": raw_counts, "archive_rejected": rejected}
    if not snapshot_groups:
        return {**base, "status": "insufficient_data", "trade_count": 0,
                "book": {"status": "snapshot_not_found_before_observation"},
                "archive_raw_counts": raw_counts, "archive_rejected": rejected}

    snapshot_key = max(snapshot_groups, key=lambda key: (key[0], key[1]))
    selected = snapshot_groups[snapshot_key]
    if not selected["bids"] or not selected["asks"]:
        return {**base, "status": "invalid_snapshot_levels", "trade_count": 0,
                "book": {"status": "invalid_snapshot_levels"},
                "archive_snapshot_timestamp_ms": snapshot_key[0],
                "archive_snapshot_last_update_id": snapshot_key[1]}
    for side in ("bids", "asks"):
        prices = [level[0] for level in selected[side]]
        if len(prices) != len(set(prices)):
            return {**base, "status": "invalid_snapshot_levels", "trade_count": 0,
                    "book": {"status": "duplicate_snapshot_price_levels"},
                    "archive_snapshot_timestamp_ms": snapshot_key[0],
                    "archive_snapshot_last_update_id": snapshot_key[1]}

    snapshot = {
        **context, "timestamp_ms": snapshot_key[0],
        "last_update_id": snapshot_key[1],
        "bids": selected["bids"], "asks": selected["asks"],
    }

    normalized_depth = []
    for row in depth_rows:
        if not isinstance(row, dict):
            rejected["malformed_depth"] += 1
            continue
        if not same_market(row):
            rejected["market_mismatch"] += 1
            continue
        if "exchange_ts" not in row:
            rejected["missing_exchange_ts_schema"] += 1
        elif row.get("exchange_ts") is None:
            exchange_ts_depth_null += 1
        else:
            exchange_ts_depth_present += 1
            if _valid_time(row.get("exchange_ts")) is None:
                rejected["invalid_exchange_ts"] += 1
                continue
        normalized_depth.append({
            **context,
            "timestamp_ms": row.get("timestamp_ms"),
            "exchange_ts": row.get("exchange_ts"),
            "side": row.get("side"),
            "price": row.get("price"),
            "quantity": row.get("quantity"),
            "first_update_id": row.get("first_update_id"),
            "last_update_id": row.get("last_update_id"),
        })

    normalized_trades = []
    exchange_ts_present = 0
    exchange_ts_null = 0
    for row in trade_rows:
        if not isinstance(row, dict):
            rejected["malformed_trade"] += 1
            continue
        if not same_market(row):
            rejected["market_mismatch"] += 1
            continue
        if "exchange_ts" not in row:
            rejected["missing_exchange_ts_schema"] += 1
        elif row.get("exchange_ts") is None:
            exchange_ts_null += 1
        else:
            exchange_ts_present += 1
            if _valid_time(row.get("exchange_ts")) is None:
                rejected["invalid_exchange_ts"] += 1
                continue
        buyer_maker = row.get("buyer_maker")
        aggressor_side = ("sell" if buyer_maker else "buy") if isinstance(buyer_maker, bool) else ""
        normalized_trades.append({
            **context,
            "timestamp_ms": row.get("timestamp_ms"),
            "exchange_ts": row.get("exchange_ts"),
            "price": row.get("price"),
            "quantity": row.get("quantity"),
            "trade_id": row.get("trade_id"),
            "aggressor_side": aggressor_side,
        })

    if rejected["missing_exchange_ts_schema"]:
        return {**base, "status": "unsupported_archive_timestamp_schema",
                "trade_count": 0, "book": {"status": "timestamp_schema_unverified"},
                "archive_raw_counts": raw_counts, "archive_rejected": rejected,
                "archive_snapshot_timestamp_ms": snapshot_key[0],
                "archive_snapshot_last_update_id": snapshot_key[1]}

    result = analyze_order_flow(
        normalized_trades, snapshot, observed_at_ms=observed,
        max_age_ms=age, expected_instrument_id=context["instrument_id"],
        expected_market_context=context, depth_events=normalized_depth,
    )
    result.update({
        "archive_adapter": base["archive_adapter"],
        "archive_timestamp_basis": base["archive_timestamp_basis"],
        "exchange_ts_used_for_alignment": False,
        "archive_sequence_semantics": "real_exchange_update_ids_required",
        "archive_raw_counts": raw_counts,
        "archive_rejected": rejected,
        "archive_snapshot_timestamp_ms": snapshot_key[0],
        "archive_snapshot_last_update_id": snapshot_key[1],
        "archive_exchange_ts_present_trade_rows": exchange_ts_present,
        "archive_exchange_ts_null_trade_rows": exchange_ts_null,
        "archive_exchange_ts_present_depth_rows": exchange_ts_depth_present,
        "archive_exchange_ts_null_depth_rows": exchange_ts_depth_null,
        "archive_market_verified": True,
        "archive_depth_row_count_adapted": len(normalized_depth),
        "archive_trade_row_count_adapted": len(normalized_trades),
    })
    if (any(rejected.values()) and result.get("status") == "available"):
        result["status"] = "partial"
    return result


def run_context(payload: dict) -> dict:
    """Produce a read-only sidecar; never alter Radar candidates or ranking."""
    if not isinstance(payload, dict):
        return {"version": VERSION, "status": "invalid_input", "score_1_to_10": None}
    observed = _valid_time(payload.get("observed_at_ms"))
    if observed is None:
        return {"version": VERSION, "status": "invalid_request", "score_1_to_10": None}

    expected_interval = payload.get("expected_interval_ms")
    instrument_id = payload.get("instrument_id")
    native_archive_payload = payload.get("order_flow_cryptostruct_native_archive")
    archive_payload = payload.get("order_flow_archive")
    if isinstance(native_archive_payload, dict):
        order_flow_result = analyze_cryptostruct_native_archive(
            native_archive_payload.get("header"),
            native_archive_payload.get("events"),
            observed_at_ns=native_archive_payload.get("observed_at_ns"),
            max_book_age_ns=native_archive_payload.get(
                "max_book_age_ns", 86_400_000_000_000),
            max_trade_age_ms=native_archive_payload.get("max_trade_age_ms", 86400000),
            max_depth=native_archive_payload.get("max_depth", 1000),
        )
    elif isinstance(archive_payload, dict):
        order_flow_result = analyze_crypto_lob_stream_archive(
            archive_payload.get("snapshot_rows"),
            archive_payload.get("depth_rows"),
            archive_payload.get("trade_rows"),
            observed_at_ms=observed,
            expected_market_context=archive_payload.get("market_context"),
            max_age_ms=archive_payload.get("max_age_ms", 5000),
            max_depth=archive_payload.get("max_depth", 1000),
        )
    else:
        order_flow_result = analyze_order_flow(
            payload.get("trades"), payload.get("orderbook"),
            observed_at_ms=observed,
            max_age_ms=payload.get("order_flow_max_age_ms", 5000),
            expected_instrument_id=instrument_id,
            expected_market_context=payload.get("order_flow_market_context"),
            depth_events=payload.get("order_flow_depth_events"))
    derivatives_archive_payload = payload.get("derivatives_cryptostruct_native_archive")
    if isinstance(derivatives_archive_payload, dict):
        derivatives_result = analyze_cryptostruct_derivatives_archive(
            derivatives_archive_payload.get("header"),
            derivatives_archive_payload.get("events"),
            observed_at_ns=derivatives_archive_payload.get("observed_at_ns"),
            max_age_ns=derivatives_archive_payload.get(
                "max_age_ns", 300_000_000_000),
        )
    else:
        derivatives_result = analyze_derivatives_context(
            payload.get("funding"), payload.get("open_interest"),
            payload.get("liquidations"), observed_at_ms=observed,
            max_age_ms=payload.get("derivatives_max_age_ms", 300000),
            expected_instrument_id=instrument_id,
            expected_market_context=payload.get("derivatives_market_context"))
    return {
        "version": VERSION, "status": "shadow_only", "read_only": True,
        "real_orders_enabled": False, "radar_mutation": False,
        "candidate_membership_mutation": False, "candidate_order_mutation": False,
        "candidate_rank_mutation": False,
        "lessons": {
            "6": analyze_volatility_regime(
                payload.get("bars", []), observed_at_ms=observed,
                expected_interval_ms=expected_interval),
            "7": build_support_resistance_zones(
                payload.get("bars", []), observed_at_ms=observed,
                expected_interval_ms=expected_interval),
            "8": order_flow_result,
            "9": derivatives_result,
            "10": analyze_market_breadth(
                payload.get("assets"), observed_at_ms=observed,
                btc_symbol=payload.get("breadth_btc_symbol", "BTC"),
                max_age_ms=payload.get("breadth_max_age_ms", 86400000),
                universe_metadata=payload.get("universe_metadata")),
        },
        "score_1_to_10": None, "verdict": "NOT_EVALUATED",
    }
