"""Read-only research extensions for Storm Genesis lessons 21-24.

21: confirmed multi-timeframe structure breaks (BOS/CHoCH).
22: cross-venue quote integrity and dislocation.
23: on-chain/network activity regime.
24: historical outcome labels and leakage-safe walk-forward validation.

No live data is fetched here. Inputs must be supplied with provenance and
point-in-time timestamps. These routines never place orders or activate scoring.
"""
from __future__ import annotations

import math
from statistics import median
from typing import Any

VERSION = "storm-genesis-research-v1"


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _integer(value: Any, *, minimum: int = 1) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = int(value.strip(), 10)
        except (TypeError, ValueError, OverflowError):
            return None
    elif isinstance(value, float) and math.isfinite(value) and value.is_integer():
        parsed = int(value)
    else:
        return None
    return parsed if parsed >= minimum else None


def _number(value: Any, *, minimum: float | None = None) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(parsed) or (minimum is not None and parsed < minimum):
        return None
    return parsed


def _base(lesson: int, status: str, observed_at_ms: int | None) -> dict:
    return {
        "version": VERSION, "lesson": lesson, "status": status,
        "score": None, "stance": "unknown",
        "observed_at_ms": observed_at_ms,
        "available_at_ms": None, "source_id": None, "source_ids": [],
        "evidence_ids": [], "event_ids": [],
        "read_only": True, "real_orders_enabled": False,
    }


def _median_or_none(values: list[float]) -> float | None:
    try:
        return float(median(values)) if values else None
    except (OverflowError, ValueError, TypeError):
        return None


def _time_metadata(feed: Any, observed_at_ms: int) -> dict:
    if not isinstance(feed, dict):
        return {"valid": False, "reason": "feed_metadata_required"}
    source = _text(feed.get("source_id"))
    feed_observed = _integer(feed.get("observed_at_ms"))
    available = _integer(feed.get("available_at_ms"))
    valid = (
        source is not None and feed_observed is not None and available is not None
        and feed_observed <= observed_at_ms
        and available <= observed_at_ms
        and available >= feed_observed
    )
    return {
        "valid": valid, "source_id": source,
        "observed_at_ms": feed_observed, "available_at_ms": available,
        "reason": None if valid else "invalid_feed_point_in_time_metadata",
    }


def _timeframe_interval_ms(value: Any) -> int | None:
    """Parse fixed-duration timeframe IDs; calendar months are intentionally unsupported."""
    label = _text(value)
    if not label or len(label) < 2:
        return None
    amount = _integer(label[:-1])
    unit = label[-1]
    if unit == "M":  # calendar month is variable-length, unlike minute
        return None
    unit = unit.lower()
    multipliers = {
        "s": 1_000, "m": 60_000, "h": 3_600_000,
        "d": 86_400_000, "w": 604_800_000,
    }
    multiplier = multipliers.get(unit)
    if amount is None or multiplier is None:
        return None
    return amount * multiplier


def _confirmed_pivots(bars: list[dict], left: int, right: int) -> tuple[list[dict], list[dict]]:
    highs: list[dict] = []
    lows: list[dict] = []
    for index in range(left, len(bars) - right):
        window = bars[index-left:index+right+1]
        high = bars[index]["high"]
        low = bars[index]["low"]
        if (high >= max(row["high"] for row in window)
                and any(high > row["high"] for row in window if row is not bars[index])):
            highs.append({
                "index": index, "time_ms": bars[index]["close_time_ms"],
                "confirmed_at_ms": bars[index + right]["close_time_ms"],
                "price": high,
            })
        if (low <= min(row["low"] for row in window)
                and any(low < row["low"] for row in window if row is not bars[index])):
            lows.append({
                "index": index, "time_ms": bars[index]["close_time_ms"],
                "confirmed_at_ms": bars[index + right]["close_time_ms"],
                "price": low,
            })
    return highs, lows


def _trend_from_pivots(highs: list[dict], lows: list[dict]) -> str:
    if len(highs) < 2 or len(lows) < 2:
        return "unknown"
    higher_highs = highs[-1]["price"] > highs[-2]["price"]
    higher_lows = lows[-1]["price"] > lows[-2]["price"]
    lower_highs = highs[-1]["price"] < highs[-2]["price"]
    lower_lows = lows[-1]["price"] < lows[-2]["price"]
    if higher_highs and higher_lows:
        return "bullish"
    if lower_highs and lower_lows:
        return "bearish"
    return "range_or_mixed"


def _analyze_timeframe_structure(
    frame: Any, *, observed_at_ms: int, left: int, right: int, max_age_ms: int,
) -> dict:
    if not isinstance(frame, dict):
        return {"status": "invalid_input", "bias": "unknown", "reason": "timeframe_object_required"}
    timeframe = _text(frame.get("timeframe_id"))
    instrument = _text(frame.get("instrument_id"))
    quote = _text(frame.get("quote_currency"))
    venue = _text(frame.get("venue_id"))
    instrument_type = _text(frame.get("instrument_type"))
    availability_semantics = _text(frame.get("availability_semantics"))
    source = _text(frame.get("source_id"))
    interval = _integer(frame.get("interval_ms"))
    feed_observed = _integer(frame.get("observed_at_ms"))
    feed_available = _integer(frame.get("available_at_ms"))
    raw_bars = frame.get("bars")
    if (None in (timeframe, instrument, quote, venue, instrument_type,
                 availability_semantics, source, interval, feed_observed, feed_available)
            or not isinstance(raw_bars, (list, tuple))
            or len(raw_bars) < left + right + 5):
        return {"status": "insufficient_data", "bias": "unknown",
                "timeframe_id": timeframe, "source_id": source,
                "reason": "timeframe_market_identity_provenance_and_sufficient_bars_required"}
    if availability_semantics not in {"provider_observed", "bar_close_time_proxy"}:
        return {"status": "invalid_data", "bias": "unknown",
                "timeframe_id": timeframe, "source_id": source,
                "reason": "availability_semantics_must_be_explicit"}
    if instrument_type not in {"spot", "linear_perpetual", "inverse_perpetual", "dated_future"}:
        return {"status": "invalid_data", "bias": "unknown",
                "timeframe_id": timeframe, "source_id": source,
                "reason": "unsupported_instrument_type"}
    expected_interval = _timeframe_interval_ms(timeframe)
    if expected_interval is None or interval != expected_interval:
        return {"status": "invalid_data", "bias": "unknown",
                "timeframe_id": timeframe, "source_id": source,
                "reason": "timeframe_id_interval_mismatch_or_unsupported"}
    if (feed_observed > observed_at_ms or feed_available > observed_at_ms
            or feed_available < feed_observed):
        return {"status": "invalid_data", "bias": "unknown",
                "timeframe_id": timeframe, "source_id": source,
                "reason": "timeframe_feed_time_invalid"}

    bars = []
    seen = set()
    for raw in raw_bars:
        if not isinstance(raw, dict):
            return {"status": "invalid_data", "bias": "unknown",
                    "timeframe_id": timeframe, "reason": "bar_must_be_object"}
        open_time = _integer(raw.get("open_time_ms"))
        close_time = _integer(raw.get("close_time_ms"))
        available = _integer(raw.get("available_at_ms"))
        op = _number(raw.get("open"), minimum=0.0)
        high = _number(raw.get("high"), minimum=0.0)
        low = _number(raw.get("low"), minimum=0.0)
        close = _number(raw.get("close"), minimum=0.0)
        volume = _number(raw.get("volume"), minimum=0.0)
        if (None in (open_time, close_time, available, op, high, low, close, volume)
                or op <= 0 or high <= 0 or low <= 0 or close <= 0
                or close_time <= open_time or close_time - open_time != interval
                or high < max(op, close, low) or low > min(op, close, high)
                or close_time > observed_at_ms or available < close_time
                or available > observed_at_ms):
            return {"status": "invalid_data", "bias": "unknown",
                    "timeframe_id": timeframe, "reason": "bar_ohlcv_or_point_in_time_invalid"}
        if open_time in seen:
            return {"status": "invalid_data", "bias": "unknown",
                    "timeframe_id": timeframe, "reason": "duplicate_bar_timestamp"}
        seen.add(open_time)
        bars.append({
            "open_time_ms": open_time, "close_time_ms": close_time,
            "open": op, "high": high, "low": low, "close": close, "volume": volume,
            "available_at_ms": available,
        })
    bars.sort(key=lambda row: row["open_time_ms"])
    if any(
        current["open_time_ms"] - previous["open_time_ms"] != interval
        for previous, current in zip(bars, bars[1:])
    ):
        return {"status": "partial", "bias": "unknown",
                "timeframe_id": timeframe, "source_id": source,
                "reason": "timeframe_gap_or_irregular_spacing"}
    latest_close = bars[-1]["close_time_ms"]
    latest_available = bars[-1]["available_at_ms"]
    if feed_available < latest_available or feed_observed < latest_close:
        return {"status": "invalid_data", "bias": "unknown",
                "timeframe_id": timeframe, "source_id": source,
                "reason": "feed_metadata_precedes_latest_bar_availability"}
    if observed_at_ms - latest_close > max_age_ms:
        return {"status": "partial", "bias": "unknown",
                "timeframe_id": timeframe, "source_id": source,
                "reason": "latest_closed_bar_stale"}

    highs, lows = _confirmed_pivots(bars, left, right)
    if len(highs) < 2 or len(lows) < 2:
        return {"status": "insufficient_history", "bias": "unknown",
                "timeframe_id": timeframe, "source_id": source,
                "reason": "two_confirmed_highs_and_lows_required"}
    trend = _trend_from_pivots(highs, lows)
    previous_close, latest = bars[-2]["close"], bars[-1]["close"]
    last_high, last_low = highs[-1], lows[-1]
    bullish_break = previous_close <= last_high["price"] < latest
    bearish_break = previous_close >= last_low["price"] > latest
    if bullish_break and bearish_break:
        return {"status": "invalid_data", "bias": "unknown",
                "timeframe_id": timeframe, "source_id": source,
                "reason": "simultaneous_breakout_conflict"}
    if bullish_break:
        kind = "CHOCH" if trend == "bearish" else "BOS"
        bias = "bullish"
    elif bearish_break:
        kind = "CHOCH" if trend == "bullish" else "BOS"
        bias = "bearish"
    else:
        kind = "none"
        bias = trend if trend in ("bullish", "bearish") else "neutral"
    break_event = None
    if kind != "none":
        break_event = (
            f"structure:{instrument}:{timeframe}:{bars[-1]['close_time_ms']}:"
            f"{kind.lower()}:{bias}"
        )
    evidence_id = f"mtf-structure:{instrument}:{timeframe}:{bars[-1]['close_time_ms']}"
    return {
        "status": "available", "timeframe_id": timeframe,
        "instrument_id": instrument, "quote_currency": quote,
        "venue_id": venue, "instrument_type": instrument_type,
        "availability_semantics": availability_semantics,
        "source_id": source, "interval_ms": interval,
        "latest_close_time_ms": latest_close,
        "available_at_ms": latest_available,
        "latest_close": latest,
        "confirmed_swing_high": last_high,
        "confirmed_swing_low": last_low,
        "trend_from_confirmed_swings": trend,
        "break_type": kind, "bias": bias,
        "break_level": last_high["price"] if bullish_break else (last_low["price"] if bearish_break else None),
        "event_id": break_event, "evidence_id": evidence_id,
        "confirmed_pivot_lookahead_bars": right,
        "pivot_confirmation_rule": "pivot_only_after_right_bars_close",
        "lookahead_safe": True,
    }


def analyze_multi_timeframe_structure(
    timeframes: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """Detect confirmed BOS/CHoCH and compare biases across timeframes."""
    now = _integer(observed_at_ms)
    if now is None or not isinstance(timeframes, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(21, "invalid_request", now),
                "reason": "timeframes_and_policy_required"}
    left = _integer(policy.get("left_bars"))
    right = _integer(policy.get("right_bars"))
    max_age = _integer(policy.get("max_bar_age_ms"))
    min_timeframes = _integer(policy.get("min_timeframes"))
    candidate_side = _text(policy.get("candidate_side"))
    if None in (left, right, max_age, min_timeframes) or min_timeframes < 2:
        return {**_base(21, "invalid_request", now),
                "reason": "explicit_swing_age_and_min_timeframe_policy_required"}
    if candidate_side not in (None, "long", "short"):
        return {**_base(21, "invalid_request", now),
                "reason": "candidate_side_must_be_long_or_short_when_supplied"}
    if len(timeframes) > 8:
        return {**_base(21, "invalid_request", now), "reason": "too_many_timeframes"}
    results = [
        _analyze_timeframe_structure(
            frame, observed_at_ms=now, left=left, right=right, max_age_ms=max_age
        )
        for frame in timeframes
    ]
    valid = [row for row in results if row.get("status") == "available"]
    # A spot instrument and its perpetual contract are not the same market.
    # Different venues are also kept separate inside one MTF structure packet.
    identities = {
        (row["instrument_id"], row["quote_currency"],
         row["venue_id"], row["instrument_type"]) for row in valid
    }
    # Aliases such as 1h and 60m are the same timeframe, not two independent frames.
    duplicate_frames = len({row["interval_ms"] for row in valid}) != len(valid)
    if len(identities) > 1 or duplicate_frames:
        return {
            **_base(21, "invalid_data", now),
            "reason": "timeframes_must_share_instrument_quote_venue_market_type_and_unique_intervals",
            "timeframes": results,
        }
    if len(valid) < min_timeframes:
        return {
            **_base(21, "partial", now),
            "reason": "minimum_valid_timeframe_coverage_not_met",
            "timeframes": results, "valid_timeframe_count": len(valid),
        }
    biases = [row["bias"] for row in valid]
    bullish = bool(biases) and all(item == "bullish" for item in biases)
    bearish = bool(biases) and all(item == "bearish" for item in biases)
    conflict = "bullish" in biases and "bearish" in biases
    if conflict:
        alignment, market_bias = "divergent_timeframes", "unknown"
    elif bullish:
        alignment, market_bias = "aligned_bullish", "bullish"
    elif bearish:
        alignment, market_bias = "aligned_bearish", "bearish"
    elif all(item == "neutral" for item in biases):
        alignment, market_bias = "no_directional_alignment", "neutral"
    else:
        alignment, market_bias = "incomplete_timeframe_alignment", "unknown"
    if market_bias == "neutral":
        stance = "neutral"
    elif candidate_side is None or market_bias == "unknown":
        stance = "unknown"
    elif ((candidate_side == "long" and market_bias == "bullish")
          or (candidate_side == "short" and market_bias == "bearish")):
        stance = "supports"
    else:
        stance = "contradicts"
    latest_available = max(row["available_at_ms"] for row in valid)
    sources = sorted({row["source_id"] for row in valid})
    events = sorted({row["event_id"] for row in valid if row["event_id"]})
    evidences = sorted({row["evidence_id"] for row in valid})
    status = "available" if len(valid) == len(results) else "partial"
    return {
        **_base(21, status, now),
        "available_at_ms": latest_available,
        "venue_id": valid[0]["venue_id"],
        "instrument_type": valid[0]["instrument_type"],
        "availability_semantics": sorted({row["availability_semantics"] for row in valid}),
        "source_id": sources[0] if len(sources) == 1 else None,
        "source_ids": sources, "evidence_ids": evidences,
        "event_ids": events, "stance": stance,
        "candidate_side": candidate_side, "market_bias": market_bias,
        "alignment": alignment, "conflict": conflict,
        "valid_timeframe_count": len(valid),
        "required_timeframe_count": min_timeframes,
        "timeframes": results,
        "does_not_change_measurement_formulas": True,
        "lookahead_safe": all(row.get("lookahead_safe") is True for row in valid),
    }


def analyze_cross_venue_integrity(
    snapshots: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """Measure same-instrument venue dispersion, spread, and mark/index divergence."""
    now = _integer(observed_at_ms)
    if now is None or not isinstance(snapshots, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(22, "invalid_request", now),
                "reason": "venue_snapshots_and_policy_required"}
    min_venues = _integer(policy.get("min_venues"))
    max_age = _integer(policy.get("max_age_ms"))
    max_skew = _integer(policy.get("max_snapshot_skew_ms"))
    max_dispersion = _number(policy.get("max_mid_dispersion_bps"), minimum=0.0)
    max_spread = _number(policy.get("max_spread_bps"), minimum=0.0)
    max_mark_index = _number(policy.get("max_mark_index_deviation_bps"), minimum=0.0)
    if None in (min_venues, max_age, max_skew, max_dispersion, max_spread, max_mark_index) \
            or min_venues < 2:
        return {**_base(22, "invalid_request", now),
                "reason": "explicit_venue_integrity_thresholds_required"}

    rejected = {"malformed": 0, "future_or_unavailable": 0,
                "stale": 0, "identity_mismatch": 0, "duplicate_venue": 0}
    valid = []
    instrument_identity = None
    venue_ids = set()
    sources = set()
    for row in snapshots:
        if not isinstance(row, dict):
            rejected["malformed"] += 1
            continue
        venue = _text(row.get("venue_id"))
        venue_key = venue.casefold() if venue is not None else None
        instrument = _text(row.get("instrument_id"))
        quote = _text(row.get("quote_currency"))
        instrument_type = _text(row.get("instrument_type"))
        settlement_currency = _text(row.get("settlement_currency"))
        contract_id = _text(row.get("contract_id"))
        source = _text(row.get("source_id"))
        stamp = _integer(row.get("timestamp_ms"))
        available = _integer(row.get("available_at_ms"))
        bid = _number(row.get("bid"), minimum=0.0)
        ask = _number(row.get("ask"), minimum=0.0)
        mark = _number(row.get("mark_price"), minimum=0.0) if row.get("mark_price") is not None else None
        index = _number(row.get("index_price"), minimum=0.0) if row.get("index_price") is not None else None
        supported_instrument_types = {
            "spot", "linear_perpetual", "inverse_perpetual", "dated_future",
        }
        if (None in (venue, instrument, quote, instrument_type, source, stamp, available, bid, ask)
                or instrument_type not in supported_instrument_types
                or bid <= 0 or ask <= bid
                or (row.get("mark_price") is not None and (mark is None or mark <= 0))
                or (row.get("index_price") is not None and (index is None or index <= 0))
                or (instrument_type != "spot" and not settlement_currency)
                or (instrument_type == "dated_future" and not contract_id)):
            rejected["malformed"] += 1
            continue
        if instrument_type == "spot":
            settlement_currency = settlement_currency or quote
        requires_mark_index = instrument_type != "spot"
        if requires_mark_index and (mark is None or index is None):
            rejected["malformed"] += 1
            continue
        if stamp > now or available > now or available < stamp:
            rejected["future_or_unavailable"] += 1
            continue
        if now - stamp > max_age:
            rejected["stale"] += 1
            continue
        # Spot, linear/inverse perpetuals and dated contracts are not interchangeable.
        identity = (instrument, quote, instrument_type, settlement_currency, contract_id)
        if instrument_identity is not None and identity != instrument_identity:
            rejected["identity_mismatch"] += 1
            continue
        if venue_key in venue_ids:
            rejected["duplicate_venue"] += 1
            continue
        # Avoid overflow in bid + ask while preserving the midpoint.
        mid = bid + (ask - bid) / 2.0
        spread = (ask - bid) / mid * 10_000.0
        mark_index = None
        if mark is not None and index is not None:
            mark_index = abs(mark - index) / index * 10_000.0
        if (not math.isfinite(mid) or mid <= 0
                or not math.isfinite(spread)
                or (mark_index is not None and not math.isfinite(mark_index))):
            rejected["malformed"] += 1
            continue
        if instrument_identity is None:
            instrument_identity = identity
        venue_ids.add(venue_key)
        sources.add(source)
        valid.append({
            "venue_id": venue, "instrument_id": instrument,
            "quote_currency": quote, "instrument_type": instrument_type,
            "settlement_currency": settlement_currency,
            "contract_id": contract_id, "source_id": source,
            "timestamp_ms": stamp, "available_at_ms": available,
            "bid": bid, "ask": ask, "mid": mid,
            "spread_bps": spread, "mark_index_deviation_bps": mark_index,
        })
    if len(valid) < min_venues:
        return {
            **_base(22, "partial", now),
            "source_ids": sorted(sources),
            "reason": "minimum_venue_coverage_not_met",
            "valid_venue_count": len(valid), "venue_count": len(valid),
            "required_venue_count": min_venues,
            "rejected": rejected,
        }
    stamps = [row["timestamp_ms"] for row in valid]
    if max(stamps) - min(stamps) > max_skew:
        return {
            **_base(22, "partial", now), "source_ids": sorted(sources),
            "reason": "cross_venue_snapshot_time_skew_exceeded",
            "snapshot_skew_ms": max(stamps) - min(stamps),
            "rejected": rejected,
        }
    mids = [row["mid"] for row in valid]
    median_mid = _median_or_none(mids)
    if median_mid is None or not math.isfinite(median_mid) or median_mid <= 0:
        return {**_base(22, "invalid_data", now),
                "reason": "invalid_cross_venue_median_price"}
    dispersion = (max(mids) - min(mids)) / median_mid * 10_000.0
    worst_spread = max(row["spread_bps"] for row in valid)
    mark_values = [
        row["mark_index_deviation_bps"] for row in valid
        if row["mark_index_deviation_bps"] is not None
    ]
    worst_mark_index = max(mark_values) if mark_values else None
    mark_index_coverage = len(mark_values)
    if (not all(math.isfinite(x) for x in (dispersion, worst_spread))
            or (worst_mark_index is not None and not math.isfinite(worst_mark_index))):
        return {**_base(22, "invalid_data", now),
                "reason": "non_finite_venue_integrity_metric"}
    mark_index_required = instrument_identity[2] != "spot"
    if any(rejected.values()):
        status = "partial"
        stance = "unknown"
        integrity = "venue_rows_rejected_or_conflicted"
    elif mark_index_required and mark_index_coverage < min_venues:
        status = "partial"
        stance = "unknown"
        integrity = "insufficient_mark_index_coverage"
    elif dispersion > max_dispersion or worst_spread > max_spread or (
            mark_index_required and worst_mark_index > max_mark_index):
        status = "available"
        stance = "contradicts"
        integrity = "venue_dislocation_or_quote_integrity_stress"
    else:
        status = "available"
        stance = "supports"
        integrity = "cross_venue_quotes_within_configured_limits"
    return {
        **_base(22, status, now),
        "available_at_ms": max(row["available_at_ms"] for row in valid),
        "source_id": next(iter(sources)) if len(sources) == 1 else None,
        "source_ids": sorted(sources),
        "evidence_ids": [f"venue-integrity:{row['venue_id']}:{row['timestamp_ms']}" for row in valid],
        "instrument_id": instrument_identity[0],
        "quote_currency": instrument_identity[1],
        "instrument_type": instrument_identity[2],
        "settlement_currency": instrument_identity[3],
        "contract_id": instrument_identity[4],
        "mark_index_required": mark_index_required,
        "venue_count": len(valid), "venue_ids": sorted(venue_ids),
        "median_mid": median_mid, "mid_dispersion_bps": dispersion,
        "worst_spread_bps": worst_spread,
        "worst_mark_index_deviation_bps": worst_mark_index,
        "mark_index_coverage": mark_index_coverage,
        "integrity_state": integrity, "rejected": rejected,
        "stance": stance,
    }


def analyze_onchain_network_activity(
    observations: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """Compare current network-activity windows with prior non-overlapping windows."""
    now = _integer(observed_at_ms)
    if now is None or not isinstance(observations, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(23, "invalid_request", now),
                "reason": "onchain_observations_and_policy_required"}
    raw_metrics = policy.get("required_metrics")
    metrics = ([_text(item) for item in raw_metrics]
               if isinstance(raw_metrics, (list, tuple)) else None)
    current_count = _integer(policy.get("current_period_count"))
    baseline_count = _integer(policy.get("baseline_period_count"))
    max_age = _integer(policy.get("max_age_ms"))
    positive_threshold = _number(policy.get("positive_change_pct"), minimum=0.0)
    negative_threshold = _number(policy.get("negative_change_pct"), minimum=0.0)
    min_samples = _integer(policy.get("min_samples_per_window"))
    if (not isinstance(metrics, list) or not metrics
            or any(item is None for item in metrics)
            or len(set(metrics)) != len(metrics)
            or None in (current_count, baseline_count, max_age,
                        positive_threshold, negative_threshold, min_samples)
            or min_samples > min(current_count or 0, baseline_count or 0)
            or positive_threshold <= 0 or negative_threshold <= 0):
        return {**_base(23, "invalid_request", now),
                "reason": "explicit_metric_window_and_change_policy_required"}

    rejected = {"malformed": 0, "future_or_unavailable": 0,
                "stale": 0, "duplicate_period": 0,
                "unit_or_identity_mismatch": 0, "source_mismatch": 0,
                "period_gap": 0, "metric_window_mismatch": 0}
    grouped: dict[tuple, dict[int, dict]] = {}
    conflicted_periods: set[tuple[str, str, int]] = set()
    metric_units: dict[str, str] = {}
    metric_sources: dict[str, str] = {}
    observation_locations: dict[tuple[str, str, str], tuple[tuple[str, str], int]] = {}
    conflicted_observation_ids: set[tuple[str, str, str]] = set()
    sources = set()
    asset_chain = None
    for row in observations:
        if not isinstance(row, dict):
            rejected["malformed"] += 1
            continue
        metric = _text(row.get("metric"))
        if metric is None:
            rejected["malformed"] += 1
            continue
        if metric not in metrics:
            continue
        asset = _text(row.get("asset_id"))
        chain = _text(row.get("chain_id"))
        source = _text(row.get("source_id"))
        unit = _text(row.get("unit"))
        observation_id = _text(row.get("observation_id"))
        start = _integer(row.get("period_start_ms"))
        end = _integer(row.get("period_end_ms"))
        available = _integer(row.get("available_at_ms"))
        value = _number(row.get("value"), minimum=0.0)
        if None in (metric, asset, chain, source, unit, observation_id, start, end, available, value) or end <= start:
            rejected["malformed"] += 1
            continue
        if end > now or available > now or available < end:
            rejected["future_or_unavailable"] += 1
            continue
        if now - end > max_age:
            rejected["stale"] += 1
            continue
        identity = (asset, chain)
        if asset_chain is None:
            asset_chain = identity
        if identity != asset_chain:
            rejected["unit_or_identity_mismatch"] += 1
            continue
        prior_unit = metric_units.setdefault(metric, unit)
        if prior_unit != unit:
            rejected["unit_or_identity_mismatch"] += 1
            continue
        prior_source = metric_sources.setdefault(metric, source)
        if prior_source != source:
            rejected["source_mismatch"] += 1
            continue
        observation_key = (metric, source, observation_id)
        if observation_key in conflicted_observation_ids:
            continue
        if observation_key in observation_locations:
            rejected["duplicate_period"] += 1
            old_key, old_start = observation_locations.pop(observation_key)
            grouped.get(old_key, {}).pop(old_start, None)
            conflicted_observation_ids.add(observation_key)
            continue
        key = (metric, unit)
        period_key = (metric, unit, start)
        if period_key in conflicted_periods:
            continue
        periods = grouped.setdefault(key, {})
        if start in periods:
            rejected["duplicate_period"] += 1
            periods.pop(start, None)
            conflicted_periods.add(period_key)
            continue
        periods[start] = {
            "observation_id": observation_id, "metric": metric,
            "asset_id": asset, "chain_id": chain, "source_id": source,
            "unit": unit, "period_start_ms": start, "period_end_ms": end,
            "available_at_ms": available, "value": value,
        }
        observation_locations[observation_key] = (key, start)
        sources.add(source)

    summaries = {}
    evidence_ids = []
    event_ids = []
    metric_windows = {}
    for (metric, unit), periods in sorted(grouped.items()):
        if metric not in metrics:
            continue
        rows = [periods[key] for key in sorted(periods)]
        if (len(rows) < current_count + baseline_count
                or baseline_count < min_samples or current_count < min_samples):
            summaries[metric] = {"status": "insufficient_history", "unit": unit}
            continue
        chosen = rows[-(current_count + baseline_count):]
        lengths = [row["period_end_ms"] - row["period_start_ms"] for row in chosen]
        if len(set(lengths)) != 1 or any(
            current["period_start_ms"] != previous["period_end_ms"]
            for previous, current in zip(chosen, chosen[1:])
        ):
            rejected["period_gap"] += 1
            summaries[metric] = {"status": "partial", "unit": unit,
                                 "reason": "periods_must_be_contiguous_and_equal"}
            continue
        metric_windows[metric] = tuple(
            (row["period_start_ms"], row["period_end_ms"]) for row in chosen
        )
        baseline = chosen[:baseline_count]
        current = chosen[baseline_count:]
        baseline_median = _median_or_none([row["value"] for row in baseline])
        current_median = _median_or_none([row["value"] for row in current])
        if baseline_median is None or baseline_median <= 0 or current_median is None:
            summaries[metric] = {"status": "invalid_data", "unit": unit,
                                 "reason": "positive_baseline_and_current_values_required"}
            continue
        change_pct = (current_median / baseline_median - 1.0) * 100.0
        if not math.isfinite(change_pct):
            summaries[metric] = {"status": "invalid_data", "unit": unit,
                                 "reason": "non_finite_activity_change"}
            continue
        if change_pct >= positive_threshold:
            stance = "supports"
            state = "expanding"
        elif change_pct <= -negative_threshold:
            stance = "contradicts"
            state = "contracting"
        else:
            stance = "neutral"
            state = "stable"
        summaries[metric] = {
            "status": "available", "unit": unit,
            "baseline_median": baseline_median,
            "current_median": current_median,
            "change_pct": change_pct, "activity_state": state,
            "stance": stance,
            "observation_ids": [row["observation_id"] for row in chosen],
        }
        evidence_ids.extend(f"onchain:{row['observation_id']}" for row in chosen)
        event_ids.extend(
            f"onchain-period:{row['chain_id']}:{row['metric']}:{row['period_start_ms']}"
            for row in chosen
        )
    required_summaries = [summaries.get(metric) for metric in metrics]
    all_available = all(
        isinstance(item, dict) and item.get("status") == "available"
        for item in required_summaries
    )
    metric_period_alignment_valid = (
        all(metric in metric_windows for metric in metrics)
        and len({metric_windows[metric] for metric in metrics}) == 1
    )
    if not metric_period_alignment_valid and all_available:
        rejected["metric_window_mismatch"] += 1
    if not all_available or any(rejected.values()) or not metric_period_alignment_valid:
        status, stance, state = "partial", "unknown", "incomplete_network_evidence"
    else:
        metric_stances = [item["stance"] for item in required_summaries]
        if all(item == "supports" for item in metric_stances):
            stance, state = "supports", "broad_activity_expansion"
        elif all(item == "contradicts" for item in metric_stances):
            stance, state = "contradicts", "broad_activity_contraction"
        elif all(item == "neutral" for item in metric_stances):
            stance, state = "neutral", "broad_activity_stable"
        else:
            stance, state = "unknown", "mixed_metric_activity"
        status = "available"
    # Recompute provenance after duplicate/conflicting observations have been removed.
    required_grouped = [
        periods for (metric, _unit), periods in grouped.items() if metric in metrics
    ]
    sources = {
        row["source_id"] for periods in required_grouped for row in periods.values()
    }
    remaining_identities = {
        (row["asset_id"], row["chain_id"])
        for periods in required_grouped for row in periods.values()
    }
    asset_chain = next(iter(remaining_identities)) if len(remaining_identities) == 1 else None
    return {
        **_base(23, status, now),
        "available_at_ms": max((row["available_at_ms"] for rows in required_grouped
                                 for row in rows.values()), default=None),
        "source_id": next(iter(sources)) if len(sources) == 1 else None,
        "source_ids": sorted(sources),
        "evidence_ids": sorted(set(evidence_ids)),
        "event_ids": sorted(set(event_ids)),
        "asset_id": asset_chain[0] if asset_chain else None,
        "chain_id": asset_chain[1] if asset_chain else None,
        "required_metrics": list(metrics), "metric_summaries": summaries,
        "metric_period_alignment_valid": metric_period_alignment_valid,
        "activity_state": state, "stance": stance,
        "rejected": rejected,
        "does_not_claim_wallet_identity_or_exchange_netflow": True,
    }


def evaluate_walk_forward_outcomes(
    samples: Any, *, observed_at_ms: int, policy: dict,
    dataset_metadata: dict,
) -> dict:
    """Create hindsight labels and audit chronological OOS split without calibration.

    Outcomes are labeled only after exit data became available. The training/OOS
    split is chronological, then overlapping training outcomes are purged with
    an explicit embargo. This routine does not fit a model or activate a score.
    """
    now = _integer(observed_at_ms)
    if (now is None or not isinstance(samples, (list, tuple))
            or not isinstance(policy, dict) or not isinstance(dataset_metadata, dict)):
        return {**_base(24, "invalid_request", now),
                "reason": "samples_policy_and_dataset_metadata_required"}

    train_fraction = _number(policy.get("train_fraction"), minimum=0.5)
    min_train = _integer(policy.get("min_train_samples"))
    min_oos = _integer(policy.get("min_oos_samples"))
    embargo = _integer(policy.get("embargo_ms"), minimum=0)
    positive_label = _number(policy.get("positive_label_threshold_bps"), minimum=0.0)
    negative_label = _number(policy.get("negative_label_threshold_bps"), minimum=0.0)
    min_oos_positive = _integer(policy.get("min_oos_positive"))
    min_oos_negative = _integer(policy.get("min_oos_negative"))
    min_oos_instruments = _integer(policy.get("min_oos_instruments"))
    dataset_version = _text(dataset_metadata.get("dataset_version"))
    universe_snapshot = _text(dataset_metadata.get("universe_snapshot_id"))
    label_version = _text(dataset_metadata.get("label_policy_version"))
    universe_controlled = dataset_metadata.get("survivorship_controlled") is True
    dataset_available = _integer(dataset_metadata.get("available_at_ms"))
    if (None in (train_fraction, min_train, min_oos, embargo,
                 positive_label, negative_label, min_oos_positive,
                 min_oos_negative, min_oos_instruments, dataset_available)
            or train_fraction >= 1.0 or positive_label <= 0 or negative_label <= 0
            or None in (dataset_version, universe_snapshot, label_version)
            or dataset_available > now):
        return {**_base(24, "invalid_request", now),
                "reason": "explicit_chronological_oos_and_dataset_provenance_policy_required"}

    rejected = {"malformed": 0, "future_or_unavailable": 0,
                "duplicate_id": 0, "conflicting_duplicate": 0}
    by_id: dict[str, dict] = {}
    conflicted_ids = set()
    for raw in samples:
        if not isinstance(raw, dict):
            rejected["malformed"] += 1
            continue
        sample_id = _text(raw.get("sample_id"))
        candidate = _text(raw.get("candidate_id"))
        candidate_side = _text(raw.get("candidate_side"))
        instrument = _text(raw.get("instrument_id"))
        source = _text(raw.get("source_id"))
        contract_model = _text(raw.get("contract_model"))
        cost_scope = _text(raw.get("cost_scope"))
        decision = _integer(raw.get("decision_time_ms"))
        decision_available = _integer(raw.get("decision_available_at_ms"))
        entry_time = _integer(raw.get("entry_time_ms"))
        exit_time = _integer(raw.get("exit_time_ms"))
        outcome_available = _integer(raw.get("outcome_available_at_ms"))
        entry = _number(raw.get("entry_price"), minimum=0.0)
        exit_price = _number(raw.get("exit_price"), minimum=0.0)
        cost = _number(raw.get("total_cost_bps"), minimum=0.0)
        if (None in (sample_id, candidate, candidate_side, instrument, source,
                     contract_model, cost_scope, decision, decision_available,
                     entry_time, exit_time, outcome_available, entry, exit_price, cost)
                or candidate_side not in ("long", "short")
                or contract_model not in ("spot", "linear")
                or (contract_model == "spot" and candidate_side == "short")
                or cost_scope != "all_in_bps"
                or entry <= 0 or exit_price <= 0):
            rejected["malformed"] += 1
            continue
        if (decision_available > decision or entry_time < decision
                or exit_time <= entry_time or exit_time > now
                or outcome_available < exit_time or outcome_available > now
                or decision > now):
            rejected["future_or_unavailable"] += 1
            continue
        gross = (
            (exit_price / entry - 1.0) * 10_000.0
            if candidate_side == "long"
            else (entry - exit_price) / entry * 10_000.0
        )
        net = gross - cost
        if not math.isfinite(gross) or not math.isfinite(net):
            rejected["malformed"] += 1
            continue
        signature = (
            candidate, candidate_side, instrument, decision, decision_available, entry_time,
            exit_time, outcome_available, entry, exit_price, cost, source,
            contract_model, cost_scope,
        )
        if sample_id in conflicted_ids:
            continue
        previous = by_id.get(sample_id)
        if previous is not None:
            rejected["duplicate_id"] += 1
            if previous["signature"] != signature:
                rejected["conflicting_duplicate"] += 1
                by_id.pop(sample_id, None)
                conflicted_ids.add(sample_id)
            continue
        if net >= positive_label:
            label = "positive"
        elif net <= -negative_label:
            label = "negative"
        else:
            label = "neutral"
        by_id[sample_id] = {
            "sample_id": sample_id, "candidate_id": candidate,
            "candidate_side": candidate_side,
            "instrument_id": instrument, "source_id": source,
            "contract_model": contract_model, "cost_scope": cost_scope,
            "decision_time_ms": decision, "decision_available_at_ms": decision_available,
            "entry_time_ms": entry_time, "exit_time_ms": exit_time,
            "outcome_available_at_ms": outcome_available,
            "gross_return_bps": gross, "total_cost_bps": cost,
            "net_return_bps": net, "label": label,
            "signature": signature,
        }
    ordered = sorted(by_id.values(), key=lambda row: (row["decision_time_ms"], row["sample_id"]))
    sources = {row["source_id"] for row in ordered}
    counts = {"positive": 0, "negative": 0, "neutral": 0}
    for row in ordered:
        counts[row["label"]] += 1

    # Split by unique decision timestamps, not individual rows. All assets and
    # candidates observed at the same decision instant stay on the same side.
    decision_times = sorted({row["decision_time_ms"] for row in ordered})
    split_time_index = int(math.floor(len(decision_times) * train_fraction))
    first_oos_decision = (
        decision_times[split_time_index] if split_time_index < len(decision_times) else None
    )
    raw_train = [
        row for row in ordered
        if first_oos_decision is not None and row["decision_time_ms"] < first_oos_decision
    ]
    oos = [
        row for row in ordered
        if first_oos_decision is not None and row["decision_time_ms"] >= first_oos_decision
    ]
    purge_boundary = first_oos_decision - embargo if first_oos_decision is not None else None
    train = [
        row for row in raw_train
        if purge_boundary is not None
        and row["outcome_available_at_ms"] < purge_boundary
    ]
    purged_count = len(raw_train) - len(train)
    purged_sample_ids = [row["sample_id"] for row in raw_train if row not in train]
    oos_instruments = sorted({row["instrument_id"] for row in oos})
    oos_returns = [row["net_return_bps"] for row in oos]
    directional_oos = [row for row in oos if row["label"] != "neutral"]
    oos_positive_count = sum(1 for row in oos if row["label"] == "positive")
    oos_negative_count = sum(1 for row in oos if row["label"] == "negative")
    oos_class_covered = (
        oos_positive_count >= min_oos_positive
        and oos_negative_count >= min_oos_negative
    )
    # Divide before summing so large but individually finite returns do not
    # overflow an otherwise representable arithmetic mean.
    mean_oos = (
        sum(value / len(oos_returns) for value in oos_returns)
        if oos_returns else None
    )
    if mean_oos is not None and not math.isfinite(mean_oos):
        mean_oos = None
    hit_rate = (
        sum(1 for row in directional_oos if row["label"] == "positive") / len(directional_oos)
        if directional_oos else None
    )
    split_valid = (
        len(train) >= min_train and len(oos) >= min_oos
        and first_oos_decision is not None
        and all(row["decision_time_ms"] >= first_oos_decision for row in oos)
        and all(row["outcome_available_at_ms"] < purge_boundary for row in train)
    )
    outcome_clean = not any(rejected.values())
    oos_instrument_coverage = len(oos_instruments) >= min_oos_instruments
    validation_pass = (
        split_valid and outcome_clean and universe_controlled
        and bool(ordered) and oos_instrument_coverage and oos_class_covered
    )
    reasons = []
    if not split_valid:
        reasons.append("CHRONOLOGICAL_TRAIN_OOS_SPLIT_INSUFFICIENT_OR_NOT_PURGED")
    if not outcome_clean:
        reasons.append("OUTCOME_ROWS_REJECTED_OR_CONFLICTED")
    if not universe_controlled:
        reasons.append("SURVIVORSHIP_CONTROL_NOT_VERIFIED")
    if not oos_class_covered:
        reasons.append("OOS_POSITIVE_AND_NEGATIVE_CLASS_COVERAGE_INSUFFICIENT")
    if not oos_instrument_coverage:
        reasons.append("OOS_INSTRUMENT_COVERAGE_INSUFFICIENT")
    if not ordered:
        reasons.append("NO_VALID_HISTORICAL_OUTCOME_SAMPLES")
    status = "available" if validation_pass else "partial"
    public_rows = [
        {key: value for key, value in row.items() if key != "signature"}
        for row in ordered
    ]
    return {
        **_base(24, status, now),
        "available_at_ms": max(
            [dataset_available] + [row["outcome_available_at_ms"] for row in ordered]
        ),
        "source_id": next(iter(sources)) if len(sources) == 1 else None,
        "source_ids": sorted(sources),
        "evidence_ids": [f"outcome:{row['sample_id']}" for row in ordered],
        "event_ids": [f"outcome-event:{row['sample_id']}" for row in ordered],
        "dataset": {
            "dataset_version": dataset_version,
            "universe_snapshot_id": universe_snapshot,
            "label_policy_version": label_version,
            "survivorship_controlled": universe_controlled,
            "available_at_ms": dataset_available,
        },
        "label_counts": counts,
        "sample_count": len(ordered),
        "chronological_split": {
            "train_fraction_requested": train_fraction,
            "split_unit": "unique_decision_timestamp",
            "decision_timestamp_count": len(decision_times),
            "raw_train_decision_timestamp_count": len({
                row["decision_time_ms"] for row in raw_train
            }),
            "oos_decision_timestamp_count": len({
                row["decision_time_ms"] for row in oos
            }),
            "raw_train_count": len(raw_train),
            "raw_train_sample_ids": [row["sample_id"] for row in raw_train],
            "purged_train_count": purged_count,
            "train_count_after_purge": len(train),
            "train_sample_ids_after_purge": [row["sample_id"] for row in train],
            "purged_sample_ids": purged_sample_ids,
            "oos_sample_ids": [row["sample_id"] for row in oos],
            "train_purge_uses_outcome_available_time": True,
            "same_decision_timestamp_never_split": True,
            "oos_count": len(oos),
            "first_oos_decision_time_ms": first_oos_decision,
            "purge_embargo_ms": embargo,
            "purge_boundary_ms": purge_boundary,
            "oos_instrument_count": len(oos_instruments),
            "required_oos_instrument_count": min_oos_instruments,
            "oos_instrument_coverage": oos_instrument_coverage,
            "oos_instrument_ids": oos_instruments,
        },
        "oos_metrics": {
            "mean_net_return_bps": mean_oos,
            "directional_hit_rate": hit_rate,
            "metric_semantics": "positive_outcome_share_among_non_neutral_candidate_side_oos_rows",
            "not_model_prediction_accuracy": True,
            "directional_oos_count": len(directional_oos),
            "positive_oos_count": oos_positive_count,
            "negative_oos_count": oos_negative_count,
            "required_positive_oos_count": min_oos_positive,
            "required_negative_oos_count": min_oos_negative,
            "label_counts": {
                label: sum(1 for row in oos if row["label"] == label)
                for label in ("positive", "negative", "neutral")
            },
        },
        "validation_gate": "pass" if validation_pass else "blocked",
        "validation_ready": validation_pass,
        "calibration_activated": False,
        "score_probability_calibration_available": False,
        "samples": public_rows,
        "rejected": rejected,
        "reason_codes": reasons,
        "stance": "neutral",
        "score": None,
    }


def run_lessons_21_to_24(payload: dict, *, observed_at_ms: int) -> dict:
    """Run the four research extensions with explicit caller-supplied data."""
    now = _integer(observed_at_ms)
    if now is None or not isinstance(payload, dict):
        return {"status": "invalid_request", "lessons": {}}
    mtf = payload.get("lesson_21_payload")
    if not isinstance(mtf, dict):
        mtf = {}
    venue = payload.get("lesson_22_payload")
    if not isinstance(venue, dict):
        venue = {}
    onchain = payload.get("lesson_23_payload")
    if not isinstance(onchain, dict):
        onchain = {}
    outcomes = payload.get("lesson_24_payload")
    if not isinstance(outcomes, dict):
        outcomes = {}
    lessons = {
        "21": analyze_multi_timeframe_structure(
            mtf.get("timeframes", []), observed_at_ms=now,
            policy=mtf.get("policy", {}),
        ),
        "22": analyze_cross_venue_integrity(
            venue.get("snapshots", []), observed_at_ms=now,
            policy=venue.get("policy", {}),
        ),
        "23": analyze_onchain_network_activity(
            onchain.get("observations", []), observed_at_ms=now,
            policy=onchain.get("policy", {}),
        ),
        "24": evaluate_walk_forward_outcomes(
            outcomes.get("samples", []), observed_at_ms=now,
            policy=outcomes.get("policy", {}),
            dataset_metadata=outcomes.get("dataset_metadata", {}),
        ),
    }
    return {
        "version": VERSION, "status": "shadow_only", "mode": "SHADOW_ONLY",
        "read_only": True, "real_orders_enabled": False,
        "lessons": lessons,
    }
