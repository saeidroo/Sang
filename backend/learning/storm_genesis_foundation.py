"""Executable foundation for Storm Genesis lessons 2-5.

All routines are deterministic, read-only and dependency-free. They accept normalized
OHLCV observations, preserve missing data as missing, and never emit a trade instruction.
Candle and swing features are only available after their source bars have closed.
"""
from __future__ import annotations

import json
import math
import statistics
import sys
from typing import Any, Sequence

VERSION = "storm-genesis-foundation-v1"


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def _integer(value: Any) -> int | None:
    """Parse an exact integer without routing large Python integers through float."""
    if isinstance(value, bool):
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


def _quantile(values: Sequence[float], probability: float) -> float | None:
    if not values:
        return None
    if isinstance(probability, bool) or not isinstance(probability, (int, float)):
        return None
    p = float(probability)
    if not math.isfinite(p) or not 0.0 <= p <= 1.0:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * p
    lo = int(math.floor(position))
    hi = int(math.ceil(position))
    if lo == hi:
        return ordered[lo]
    weight = position - lo
    left, right = ordered[lo], ordered[hi]
    scale = max(abs(left), abs(right))
    if scale == 0.0:
        return 0.0
    value = scale * math.fsum(((left / scale) * (1.0 - weight),
                               (right / scale) * weight))
    return value if math.isfinite(value) else None


def _safe_median(values: Sequence[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    left, right = ordered[middle - 1], ordered[middle]
    scale = max(abs(left), abs(right))
    if scale == 0.0:
        return 0.0
    result = scale * math.fsum((left / scale / 2.0, right / scale / 2.0))
    return result if math.isfinite(result) else None


def normalize_ohlcv(
    bars: Any,
    *,
    observed_at_ms: int,
    expected_interval_ms: int | None = None,
    require_closed: bool = True,
    close_time_semantics: str = "exclusive",
) -> dict:
    """Normalize OHLCV into UTC millisecond bars with an exclusive close boundary.

    Input close_time_ms may be explicitly declared inclusive or exclusive. Inclusive
    provider timestamps are converted to the canonical exclusive boundary by +1 ms.
    If close_time_ms is absent, it is derived only when an exact interval is supplied.
    No gaps are filled and no unclosed candle is accepted when require_closed=True.
    """
    now = _integer(observed_at_ms)
    interval = _integer(expected_interval_ms) if expected_interval_ms is not None else None
    if (now is None or now <= 0
            or (expected_interval_ms is not None and (interval is None or interval <= 0))
            or not isinstance(require_closed, bool)
            or close_time_semantics not in ("exclusive", "inclusive")):
        return {"status": "invalid_request", "bars": [],
                "quality": {"reason": "invalid_time_interval_or_close_time_semantics"}}
    if not isinstance(bars, (list, tuple)):
        return {"status": "invalid_input", "bars": [],
                "quality": {"reason": "bars_must_be_a_sequence"}}

    parsed: dict[int, dict] = {}
    conflicts: set[int] = set()
    rejected = {
        "malformed": 0, "invalid_ohlc": 0, "invalid_volume": 0, "future_open": 0,
        "unclosed": 0, "conflicting_duplicate": 0, "exact_duplicate": 0,
        "close_time_unknown": 0, "invalid_quote_volume": 0,
        "invalid_trade_count": 0, "invalid_taker_buy_volume": 0,
        "invalid_taker_sell_volume": 0, "invalid_side_volume": 0,
        "invalid_side_trade_count": 0,
    }
    for raw in bars:
        if not isinstance(raw, dict):
            rejected["malformed"] += 1
            continue
        stamp = _integer(raw.get("open_time_ms"))
        op, hi, lo, cl = (_number(raw.get(k)) for k in ("open", "high", "low", "close"))
        vol = _number(raw.get("volume"))
        if stamp is None or stamp <= 0 or any(v is None or v <= 0 for v in (op, hi, lo, cl)):
            rejected["malformed"] += 1
            continue
        if hi < max(op, cl, lo) or lo > min(op, cl, hi):
            rejected["invalid_ohlc"] += 1
            continue
        if vol is None or vol < 0:
            rejected["invalid_volume"] += 1
            continue
        if stamp > now:
            rejected["future_open"] += 1
            continue

        # Derive a close boundary only when the provider omitted the field.
        # An explicitly supplied null is malformed evidence, not permission to
        # manufacture a close time from the expected interval.
        if "close_time_ms" not in raw:
            close_time = stamp + interval if interval is not None else None
        else:
            supplied_close = _integer(raw.get("close_time_ms"))
            if supplied_close is None:
                rejected["malformed"] += 1
                continue
            close_time = supplied_close + (1 if close_time_semantics == "inclusive" else 0)

        if close_time is None:
            if require_closed:
                rejected["close_time_unknown"] += 1
                continue
        elif close_time <= stamp or (interval is not None and close_time - stamp != interval):
            rejected["malformed"] += 1
            continue
        if require_closed and close_time is not None and close_time > now:
            rejected["unclosed"] += 1
            continue

        quote_raw = raw.get("quote_volume")
        quote_volume = _number(quote_raw) if quote_raw is not None else None
        if quote_raw is not None and (quote_volume is None or quote_volume < 0):
            rejected["invalid_quote_volume"] += 1
            quote_volume = None
        count_raw = raw.get("trade_count")
        trade_count = _integer(count_raw) if count_raw is not None else None
        if count_raw is not None and (trade_count is None or trade_count < 0):
            rejected["invalid_trade_count"] += 1
            trade_count = None
        taker_raw = raw.get("taker_buy_base_volume")
        taker_buy = _number(taker_raw) if taker_raw is not None else None
        if taker_raw is not None and (taker_buy is None or taker_buy < 0 or taker_buy > vol):
            rejected["invalid_taker_buy_volume"] += 1
            taker_buy = None
        taker_sell_raw = raw.get("taker_sell_base_volume")
        taker_sell = _number(taker_sell_raw) if taker_sell_raw is not None else None
        if taker_sell_raw is not None and (
            taker_sell is None or taker_sell < 0 or taker_sell > vol
        ):
            rejected["invalid_taker_sell_volume"] += 1
            taker_sell = None
        if taker_sell_raw is not None and taker_buy_raw is None:
            rejected["invalid_side_volume"] += 1
            taker_sell = None
        elif taker_buy is not None and taker_sell is not None and not math.isclose(
            taker_buy + taker_sell, vol, rel_tol=1e-10, abs_tol=1e-12,
        ):
            rejected["invalid_side_volume"] += 1
            taker_buy = taker_sell = None

        buy_count_raw = raw.get("buy_trade_count")
        sell_count_raw = raw.get("sell_trade_count")
        buy_trade_count = _integer(buy_count_raw) if buy_count_raw is not None else None
        sell_trade_count = _integer(sell_count_raw) if sell_count_raw is not None else None
        if buy_count_raw is not None or sell_count_raw is not None:
            valid_side_counts = (
                buy_trade_count is not None and buy_trade_count >= 0
                and sell_trade_count is not None and sell_trade_count >= 0
                and trade_count is not None
                and buy_trade_count + sell_trade_count == trade_count
            )
            if not valid_side_counts:
                rejected["invalid_side_trade_count"] += 1
                buy_trade_count = sell_trade_count = None

        row = {
            "open_time_ms": stamp, "close_time_ms": close_time,
            "open": op, "high": hi, "low": lo, "close": cl, "volume": vol,
            "quote_volume": quote_volume, "trade_count": trade_count,
            "taker_buy_base_volume": taker_buy,
        }
        if taker_sell_raw is not None and taker_sell is not None:
            row["taker_sell_base_volume"] = taker_sell
        if buy_trade_count is not None and sell_trade_count is not None:
            row["buy_trade_count"] = buy_trade_count
            row["sell_trade_count"] = sell_trade_count
        previous = parsed.get(stamp)
        if previous is None and stamp not in conflicts:
            parsed[stamp] = row
        elif previous == row:
            rejected["exact_duplicate"] += 1
        else:
            parsed.pop(stamp, None)
            conflicts.add(stamp)
            rejected["conflicting_duplicate"] += 1

    ordered = [parsed[k] for k in sorted(parsed)]
    gaps = []
    if interval is not None:
        for previous, current in zip(ordered, ordered[1:]):
            delta = current["open_time_ms"] - previous["open_time_ms"]
            if delta != interval:
                gap = {
                    "after_ms": previous["open_time_ms"],
                    "before_ms": current["open_time_ms"],
                    "delta_ms": delta,
                }
                if delta > interval and delta % interval == 0:
                    gap["missing_intervals"] = delta // interval - 1
                    gap["reason"] = "missing_intervals"
                else:
                    gap["missing_intervals"] = None
                    gap["reason"] = "irregular_or_overlapping_interval"
                gaps.append(gap)

    any_rejections = any(rejected.values())
    if ordered:
        status = ("available" if interval is not None and not any_rejections and not gaps
                  else "partial")
    elif not bars:
        status = "insufficient_data"
    else:
        status = "invalid_data"
    return {
        "status": status, "bars": ordered,
        "quality": {
            "input_count": len(bars), "accepted_count": len(ordered),
            "rejected": rejected, "gaps": gaps, "gap_count": len(gaps),
            "expected_interval_ms": interval,
            "interval_spacing_verified": interval is not None,
            "observed_at_ms": now, "require_closed": require_closed,
            "close_time_semantics_input": close_time_semantics,
            "close_time_semantics_output": "exclusive",
            "first_open_time_ms": ordered[0]["open_time_ms"] if ordered else None,
            "last_open_time_ms": ordered[-1]["open_time_ms"] if ordered else None,
            "first_close_time_ms": ordered[0]["close_time_ms"] if ordered else None,
            "last_close_time_ms": ordered[-1]["close_time_ms"] if ordered else None,
            "no_synthetic_fill": True,
        },
    }



def analyze_candles(normalized: dict) -> dict:
    """Compute candle geometry only from closed, normalized OHLCV bars."""
    base = {"version": VERSION, "lesson": 2, "candle_count": 0, "candles": []}
    if not isinstance(normalized, dict) or not isinstance(normalized.get("bars"), (list, tuple)):
        return {**base, "status": "invalid_input", "reason": "normalized_bars_required",
                "time_integrity": {}}
    source_status = normalized.get("status", "invalid_input")
    quality = normalized.get("quality")
    if not isinstance(quality, dict):
        return {**base, "status": "invalid_data", "reason": "normalization_quality_must_be_object",
                "time_integrity": {}}
    if source_status not in ("available", "partial", "insufficient_data"):
        status = source_status if source_status in ("invalid_data", "invalid_request", "invalid_input") else "invalid_input"
        return {**base, "status": status, "reason": "source_normalization_not_usable",
                "time_integrity": quality}
    observed = _integer(quality.get("observed_at_ms"))
    if quality.get("require_closed") is not True or observed is None or observed <= 0:
        return {**base, "status": "invalid_input", "reason": "closed_bar_proof_required",
                "time_integrity": quality}
    expected_raw = quality.get("expected_interval_ms")
    expected_interval = _integer(expected_raw) if expected_raw is not None else None
    if expected_raw is not None and (expected_interval is None or expected_interval <= 0):
        return {**base, "status": "invalid_data", "reason": "invalid_normalized_expected_interval",
                "time_integrity": quality}
    if not normalized["bars"]:
        return {**base, "status": "insufficient_data", "time_integrity": quality}
    gap_count = quality.get("gap_count", 0)
    gaps_metadata = quality.get("gaps", [])
    if (isinstance(gap_count, bool) or not isinstance(gap_count, int) or gap_count < 0
            or not isinstance(gaps_metadata, list) or len(gaps_metadata) != gap_count):
        return {**base, "status": "invalid_data", "reason": "invalid_normalization_gap_metadata",
                "time_integrity": quality}
    rejected_metadata = quality.get("rejected", {})
    if not isinstance(rejected_metadata, dict) or any(
            isinstance(count, bool) or not isinstance(count, int) or count < 0
            for count in rejected_metadata.values()):
        return {**base, "status": "invalid_data", "reason": "invalid_normalization_rejection_metadata",
                "time_integrity": quality}
    if source_status == "available" and (
            gap_count > 0 or any(rejected_metadata.values())):
        return {**base, "status": "invalid_data", "reason": "normalization_status_conflicts_with_quality_metadata",
                "time_integrity": quality}
    if gap_count and expected_interval is None:
        return {**base, "status": "invalid_data", "reason": "gap_metadata_requires_expected_interval",
                "time_integrity": quality}

    output = []
    actual_gap_count = 0
    actual_gap_metadata = []
    previous_open_ts = None
    previous_close_ts = None
    for index, bar in enumerate(normalized["bars"]):
        if not isinstance(bar, dict):
            return {**base, "status": "invalid_data", "reason": f"bar_{index}_must_be_object",
                    "time_integrity": quality}
        op, hi, lo, cl = (_number(bar.get(k)) for k in ("open", "high", "low", "close"))
        volume = _number(bar.get("volume"))
        open_ts, close_ts = _integer(bar.get("open_time_ms")), _integer(bar.get("close_time_ms"))
        if (any(v is None or v <= 0 for v in (op, hi, lo, cl))
                or hi < max(op, cl, lo) or lo > min(op, cl, hi)
                or volume is None or volume < 0
                or open_ts is None or close_ts is None
                or open_ts <= 0 or close_ts <= open_ts or close_ts > observed):
            return {**base, "status": "invalid_data", "reason": f"bar_{index}_failed_candle_validation",
                    "time_integrity": quality}
        if expected_interval is not None and close_ts - open_ts != expected_interval:
            return {**base, "status": "invalid_data", "reason": f"bar_{index}_interval_mismatch",
                    "time_integrity": quality}
        if previous_open_ts is not None:
            delta = open_ts - previous_open_ts
            if delta <= 0:
                return {**base, "status": "invalid_data", "reason": "bar_open_timestamps_not_increasing",
                        "time_integrity": quality}
            if previous_close_ts is not None and open_ts < previous_close_ts:
                return {**base, "status": "invalid_data", "reason": "overlapping_candle_windows",
                        "time_integrity": quality}
            if expected_interval is not None:
                if delta < expected_interval:
                    return {**base, "status": "invalid_data", "reason": "candle_interval_overlap_or_irregularity",
                            "time_integrity": quality}
                if delta > expected_interval:
                    if delta % expected_interval != 0:
                        return {**base, "status": "invalid_data", "reason": "candle_interval_irregularity",
                                "time_integrity": quality}
                    actual_gap_count += 1
                    actual_gap_metadata.append({
                        "after_ms": previous_open_ts, "before_ms": open_ts,
                        "delta_ms": delta, "missing_intervals": delta // expected_interval - 1,
                        "reason": "missing_intervals",
                    })
        previous_open_ts, previous_close_ts = open_ts, close_ts

        span = hi - lo
        body = cl - op
        invalid_numeric_fields = []

        def safe_percent(value: float, field_name: str) -> float | None:
            result = (value / op) * 100.0
            if not math.isfinite(result):
                invalid_numeric_fields.append(field_name)
                return None
            return result

        body_pct = safe_percent(body, "body_pct_of_open")
        range_pct = safe_percent(span, "range_pct_of_open")
        upper_wick_pct = safe_percent(hi - max(op, cl), "upper_wick_pct_of_open")
        lower_wick_pct = safe_percent(min(op, cl) - lo, "lower_wick_pct_of_open")
        output.append({
            "open_time_ms": open_ts, "close_time_ms": close_ts,
            "direction": "bullish" if cl > op else ("bearish" if cl < op else "doji"),
            "body_pct_of_open": body_pct, "range_pct_of_open": range_pct,
            "body_to_range": abs(body) / span if span > 0 else None,
            "upper_wick_pct_of_open": upper_wick_pct,
            "lower_wick_pct_of_open": lower_wick_pct,
            "close_location": (cl - lo) / span if span > 0 else None,
            "volume": volume, "invalid_numeric_fields": invalid_numeric_fields,
        })
    if expected_interval is not None and (
            actual_gap_count != gap_count or actual_gap_metadata != gaps_metadata):
        return {**base, "status": "invalid_data", "reason": "normalization_gap_metadata_mismatch",
                "time_integrity": quality}
    result_status = "partial" if source_status == "partial" or gap_count else "available"
    return {**base, "status": result_status, "candle_count": len(output),
            "candles": output, "time_integrity": quality}



def resample_ohlcv(normalized: dict, *, base_interval_ms: int, target_interval_ms: int) -> dict:
    """Aggregate fully closed, UTC-aligned source candles; never fill missing bars."""
    base = _integer(base_interval_ms)
    target = _integer(target_interval_ms)
    if base is None or target is None or base <= 0 or target <= base or target % base:
        return {"status": "invalid_request", "bars": [],
                "reason": "target_must_be_a_multiple_of_base"}
    expected_per = target // base
    if expected_per > 10_000:
        return {"status": "invalid_request", "bars": [],
                "reason": "resample_factor_exceeds_safe_limit"}
    if not isinstance(normalized, dict) or not isinstance(normalized.get("bars"), (list, tuple)):
        return {"status": "invalid_input", "bars": [], "reason": "normalized_bars_required"}
    source_status = normalized.get("status", "invalid_input")
    source_quality = normalized.get("quality")
    if source_status not in ("available", "partial", "insufficient_data"):
        status = source_status if source_status in ("invalid_input", "invalid_request", "invalid_data") else "invalid_input"
        return {"status": status, "bars": [], "reason": "source_normalization_not_usable"}
    if not isinstance(source_quality, dict):
        return {"status": "invalid_data", "bars": [],
                "reason": "normalization_quality_must_be_object"}
    if source_status == "insufficient_data":
        return {"status": "insufficient_data", "bars": [], "quality": {
            "base_interval_ms": base, "target_interval_ms": target,
            "source_status": source_status, "source_quality": source_quality,
            "no_synthetic_fill": True}}
    if source_quality.get("require_closed") is not True:
        return {"status": "invalid_input", "bars": [], "reason": "closed_bar_proof_required"}
    observed = _integer(source_quality.get("observed_at_ms"))
    if observed is None or observed <= 0:
        return {"status": "invalid_data", "bars": [], "reason": "normalization_observation_time_missing"}
    source_expected = source_quality.get("expected_interval_ms")
    if source_expected is not None and _integer(source_expected) != base:
        return {"status": "invalid_request", "bars": [],
                "reason": "base_interval_must_match_source_normalization"}
    gap_count = source_quality.get("gap_count", 0)
    gaps_metadata = source_quality.get("gaps", [])
    rejected_metadata = source_quality.get("rejected", {})
    if (isinstance(gap_count, bool) or not isinstance(gap_count, int) or gap_count < 0
            or not isinstance(gaps_metadata, list) or len(gaps_metadata) != gap_count):
        return {"status": "invalid_data", "bars": [], "reason": "invalid_normalization_gap_metadata"}
    if not isinstance(rejected_metadata, dict) or any(
            isinstance(count, bool) or not isinstance(count, int) or count < 0
            for count in rejected_metadata.values()):
        return {"status": "invalid_data", "bars": [], "reason": "invalid_normalization_rejection_metadata"}
    if source_status == "available" and (gap_count > 0 or any(rejected_metadata.values())):
        return {"status": "invalid_data", "bars": [],
                "reason": "normalization_status_conflicts_with_quality_metadata"}
    if gap_count and source_expected is None:
        return {"status": "invalid_data", "bars": [],
                "reason": "gap_metadata_requires_expected_interval"}
    source = normalized["bars"]
    if not source:
        return {"status": "insufficient_data", "bars": [], "quality": {
            "base_interval_ms": base, "target_interval_ms": target,
            "source_status": source_status, "source_quality": source_quality,
            "no_synthetic_fill": True}}

    grouped: dict[int, dict[int, dict]] = {}
    previous_open_ts = None
    previous_close_ts = None
    actual_gap_count = 0
    actual_gap_metadata = []
    for index, bar in enumerate(source):
        if not isinstance(bar, dict):
            return {"status": "invalid_data", "bars": [],
                    "reason": f"source_bar_{index}_must_be_object"}
        stamp = _integer(bar.get("open_time_ms"))
        close_stamp = _integer(bar.get("close_time_ms"))
        op, hi, lo, cl, vol = (_number(bar.get(key)) for key in
                               ("open", "high", "low", "close", "volume"))
        if (stamp is None or close_stamp is None or stamp <= 0
                or close_stamp - stamp != base or close_stamp > observed
                or any(value is None or value <= 0 for value in (op, hi, lo, cl))
                or hi < max(op, cl, lo) or lo > min(op, cl, hi)
                or vol is None or vol < 0):
            return {"status": "invalid_data", "bars": [],
                    "reason": f"source_bar_{index}_failed_validation"}
        if previous_open_ts is not None:
            if stamp <= previous_open_ts:
                reason = ("duplicate_source_open_timestamp" if stamp == previous_open_ts
                          else "source_open_timestamps_not_increasing")
                return {"status": "invalid_data", "bars": [], "reason": reason}
            if previous_close_ts is not None and stamp < previous_close_ts:
                return {"status": "invalid_data", "bars": [], "reason": "overlapping_source_candles"}
            delta = stamp - previous_open_ts
            if delta > base:
                if delta % base != 0:
                    return {"status": "invalid_data", "bars": [],
                            "reason": "irregular_source_interval_gap"}
                actual_gap_count += 1
                actual_gap_metadata.append({
                    "after_ms": previous_open_ts, "before_ms": stamp,
                    "delta_ms": delta, "missing_intervals": delta // base - 1,
                    "reason": "missing_intervals",
                })
            elif delta != base:
                return {"status": "invalid_data", "bars": [],
                        "reason": "source_interval_overlap_or_irregularity"}
        if stamp % base:
            return {"status": "invalid_data", "bars": [],
                    "reason": f"source_bar_{index}_not_base_aligned"}

        quote_raw = bar.get("quote_volume")
        quote = _number(quote_raw) if quote_raw is not None else None
        if quote_raw is not None and (quote is None or quote < 0):
            return {"status": "invalid_data", "bars": [],
                    "reason": f"source_bar_{index}_invalid_quote_volume"}
        count_raw = bar.get("trade_count")
        count = _integer(count_raw) if count_raw is not None else None
        if count_raw is not None and (count is None or count < 0):
            return {"status": "invalid_data", "bars": [],
                    "reason": f"source_bar_{index}_invalid_trade_count"}
        taker_raw = bar.get("taker_buy_base_volume")
        taker = _number(taker_raw) if taker_raw is not None else None
        if taker_raw is not None and (taker is None or taker < 0 or taker > vol):
            return {"status": "invalid_data", "bars": [],
                    "reason": f"source_bar_{index}_invalid_taker_buy_volume"}
        taker_sell_raw = bar.get("taker_sell_base_volume")
        taker_sell = _number(taker_sell_raw) if taker_sell_raw is not None else None
        if taker_sell_raw is not None and (
            taker_sell is None or taker_sell < 0 or taker_sell > vol or taker is None
            or not math.isclose(taker + taker_sell, vol, rel_tol=1e-10, abs_tol=1e-12)
        ):
            return {"status": "invalid_data", "bars": [],
                    "reason": f"source_bar_{index}_invalid_side_volume"}
        buy_count_raw = bar.get("buy_trade_count")
        sell_count_raw = bar.get("sell_trade_count")
        buy_trade_count = _integer(buy_count_raw) if buy_count_raw is not None else None
        sell_trade_count = _integer(sell_count_raw) if sell_count_raw is not None else None
        if buy_count_raw is not None or sell_count_raw is not None:
            if (buy_trade_count is None or buy_trade_count < 0
                    or sell_trade_count is None or sell_trade_count < 0
                    or count is None or buy_trade_count + sell_trade_count != count):
                return {"status": "invalid_data", "bars": [],
                        "reason": f"source_bar_{index}_invalid_side_trade_count"}

        row = {
            "open_time_ms": stamp, "close_time_ms": close_stamp,
            "open": op, "high": hi, "low": lo, "close": cl, "volume": vol,
            "quote_volume": quote, "trade_count": count,
            "taker_buy_base_volume": taker,
        }
        if taker_sell is not None:
            row["taker_sell_base_volume"] = taker_sell
        if buy_trade_count is not None and sell_trade_count is not None:
            row["buy_trade_count"] = buy_trade_count
            row["sell_trade_count"] = sell_trade_count
        bucket = (stamp // target) * target
        members = grouped.setdefault(bucket, {})
        if stamp in members:
            return {"status": "invalid_data", "bars": [],
                    "reason": "duplicate_source_open_timestamp"}
        members[stamp] = row
        previous_open_ts, previous_close_ts = stamp, close_stamp

    if actual_gap_count != gap_count or actual_gap_metadata != gaps_metadata:
        return {"status": "invalid_data", "bars": [],
                "reason": "normalization_gap_metadata_mismatch"}

    result = []
    incomplete = 0
    numeric_overflow = 0
    for bucket in sorted(grouped):
        members = grouped[bucket]
        expected = [bucket + i * base for i in range(expected_per)]
        if any(stamp not in members for stamp in expected):
            incomplete += 1
            continue
        items = [members[stamp] for stamp in expected]
        try:
            volume_sum = math.fsum(x["volume"] for x in items)
            quote_values = [x["quote_volume"] for x in items]
            count_values = [x["trade_count"] for x in items]
            taker_values = [x["taker_buy_base_volume"] for x in items]
            taker_sell_values = [x.get("taker_sell_base_volume") for x in items]
            buy_count_values = [x.get("buy_trade_count") for x in items]
            sell_count_values = [x.get("sell_trade_count") for x in items]
            quote_sum = math.fsum(quote_values) if all(x is not None for x in quote_values) else None
            taker_sum = math.fsum(taker_values) if all(x is not None for x in taker_values) else None
            taker_sell_sum = math.fsum(taker_sell_values) if all(x is not None for x in taker_sell_values) else None
            buy_count_sum = sum(buy_count_values) if all(x is not None for x in buy_count_values) else None
            sell_count_sum = sum(sell_count_values) if all(x is not None for x in sell_count_values) else None
        except (OverflowError, ValueError):
            numeric_overflow += 1
            continue
        if (not math.isfinite(volume_sum)
                or (quote_sum is not None and not math.isfinite(quote_sum))
                or (taker_sum is not None and not math.isfinite(taker_sum))
                or (taker_sell_sum is not None and not math.isfinite(taker_sell_sum))):
            numeric_overflow += 1
            continue
        result_bar = {
            "open_time_ms": bucket, "close_time_ms": bucket + target,
            "open": items[0]["open"], "high": max(x["high"] for x in items),
            "low": min(x["low"] for x in items), "close": items[-1]["close"],
            "volume": volume_sum,
            "quote_volume": quote_sum,
            "trade_count": sum(count_values) if all(x is not None for x in count_values) else None,
            "taker_buy_base_volume": taker_sum,
        }
        if taker_sell_sum is not None:
            result_bar["taker_sell_base_volume"] = taker_sell_sum
        if buy_count_sum is not None and sell_count_sum is not None:
            result_bar["buy_trade_count"] = buy_count_sum
            result_bar["sell_trade_count"] = sell_count_sum
        result.append(result_bar)

    quality_is_partial = source_status == "partial" or gap_count > 0
    status = ("available" if result and not quality_is_partial and not incomplete and not numeric_overflow
              else ("partial" if result else "insufficient_data"))
    return {
        "status": status, "bars": result,
        "quality": {
            "base_interval_ms": base, "target_interval_ms": target,
            "expected_bars_per_candle": expected_per, "complete_candles": len(result),
            "incomplete_buckets_dropped": incomplete, "numeric_overflow_buckets_dropped": numeric_overflow,
            "source_status": source_status, "source_quality": source_quality,
            "no_synthetic_fill": True,
        },
    }



def analyze_return_risk(closes: Any, *, timestamps_ms: Any = None,
                        expected_interval_ms: int | None = None,
                        observed_at_ms: int | None = None,
                        confidence: float = 0.95, min_returns: int = 100) -> dict:
    """Compute historical risk from close-observation timestamps (not candle open times).

    Each timestamp_ms must mark when its corresponding close became observable,
    such as the exclusive candle-close boundary. observed_at_ms is the evaluation
    cutoff; equality is allowed because the close is observable at that boundary.
    """
    if not isinstance(closes, (list, tuple)):
        return {"status": "invalid_input", "reason": "closes_must_be_a_sequence", "score": None}
    confidence_value = (_number(confidence)
                        if isinstance(confidence, (int, float)) and not isinstance(confidence, bool)
                        else None)
    if (confidence_value is None or not 0.5 < confidence_value < 1.0
            or isinstance(min_returns, bool) or not isinstance(min_returns, int) or min_returns < 2):
        return {"status": "invalid_request", "reason": "invalid_confidence_or_minimum", "score": None}
    confidence = confidence_value
    expected_interval = _integer(expected_interval_ms)
    if expected_interval is None or expected_interval <= 0:
        return {"status": "invalid_request", "reason": "positive_expected_interval_required", "score": None}
    observation_time = _integer(observed_at_ms)
    if observation_time is None or observation_time <= 0:
        return {"status": "invalid_request", "reason": "positive_observation_time_required", "score": None}
    if not isinstance(timestamps_ms, (list, tuple)) or len(timestamps_ms) != len(closes):
        return {"status": "invalid_request", "reason": "matching_timestamps_required", "score": None}
    stamps = [_integer(x) for x in timestamps_ms]
    if any(x is None or x <= 0 for x in stamps):
        return {"status": "invalid_data", "reason": "timestamps_must_be_positive_integers", "score": None}
    if any(current <= previous for previous, current in zip(stamps, stamps[1:])):
        return {"status": "invalid_data", "reason": "timestamps_must_be_strictly_increasing", "score": None}
    if stamps and stamps[-1] > observation_time:
        return {"status": "invalid_data", "reason": "timestamp_after_observation", "score": None}
    if any(current - previous != expected_interval for previous, current in zip(stamps, stamps[1:])):
        return {"status": "invalid_data", "reason": "timestamps_must_match_expected_interval", "score": None}
    values = [_number(x) for x in closes]
    if any(x is None or x <= 0 for x in values):
        return {"status": "invalid_data", "reason": "close_must_be_positive_finite", "score": None}
    price_ratios = [values[i] / values[i - 1] for i in range(1, len(values))]
    if any(not math.isfinite(value) for value in price_ratios):
        return {"status": "invalid_data", "reason": "return_ratio_overflow", "score": None}
    if any(value <= 0 for value in price_ratios):
        return {"status": "invalid_data", "reason": "return_ratio_underflow", "score": None}
    returns = [value - 1.0 for value in price_ratios]
    if any(value <= -1.0 for value in returns):
        return {"status": "invalid_data", "reason": "return_ratio_precision_underflow", "score": None}
    if not returns:
        has_observation = bool(stamps)
        return {"status": "insufficient_data", "sample_size": 0, "score": None,
                "timestamp_order_verified": has_observation,
                "timestamp_spacing_verified": len(stamps) >= 2,
                "timestamp_semantics": "price_observation_time_ms",
                "expected_interval_ms": expected_interval,
                "observation_time_ms": observation_time,
                "point_in_time_verified": has_observation,
                "first_timestamp_ms": stamps[0] if stamps else None,
                "last_timestamp_ms": stamps[-1] if stamps else None}

    log_equity = 0.0
    peak_log_equity = 0.0
    max_dd = 0.0
    max_drawdown_rounds_to_full_loss = False
    cumulative_logs = []
    for ret in returns:
        if ret <= -1.0:
            log_equity = -math.inf
            max_dd = 1.0
            cumulative_logs.append(-math.inf)
            continue
        log_change = math.log1p(ret)
        cumulative_logs.append(log_change)
        if log_equity != -math.inf:
            log_equity += log_change
            peak_log_equity = max(peak_log_equity, log_equity)
            log_gap = log_equity - peak_log_equity
            drawdown = 1.0 if log_gap < -745.0 else 1.0 - math.exp(log_gap)
            if drawdown == 1.0:
                max_drawdown_rounds_to_full_loss = True
            max_dd = max(max_dd, drawdown)

    numeric_warnings = []
    if max_drawdown_rounds_to_full_loss:
        numeric_warnings.append("max_drawdown_rounds_to_full_loss")
    if any(value == -math.inf for value in cumulative_logs):
        cumulative_return = -1.0
    else:
        try:
            total_log_return = math.fsum(cumulative_logs)
            if total_log_return > math.log(sys.float_info.max):
                cumulative_return = None
                numeric_warnings.append("cumulative_return_out_of_float_range")
            else:
                cumulative_return = math.expm1(total_log_return)
                if not math.isfinite(cumulative_return):
                    cumulative_return = None
                    numeric_warnings.append("cumulative_return_out_of_float_range")
                elif cumulative_return == -1.0 and math.isfinite(total_log_return):
                    numeric_warnings.append("cumulative_return_rounds_to_total_loss")
        except (OverflowError, ValueError):
            cumulative_return = None
            numeric_warnings.append("cumulative_return_numeric_failure")

    def stable_mean(items: list[float]) -> float | None:
        if not items:
            return None
        scale = max(abs(x) for x in items)
        if scale == 0:
            return 0.0
        return scale * (math.fsum(x / scale for x in items) / len(items))

    mean_return = stable_mean(returns)
    if len(returns) > 1:
        scale = max(abs(x) for x in returns)
        volatility = (scale * statistics.stdev([x / scale for x in returns])) if scale else 0.0
        if not math.isfinite(volatility):
            volatility = None
            numeric_warnings.append("volatility_out_of_float_range")
    else:
        volatility = None

    losses = [-x for x in returns]
    var = _quantile(losses, confidence)
    if var is None:
        numeric_warnings.append("historical_var_numeric_failure")
    ordered_losses = sorted(losses, reverse=True)
    tail_mass = len(ordered_losses) * (1.0 - confidence)
    nearest_tail_mass = round(tail_mass)
    if nearest_tail_mass >= 1 and math.isclose(tail_mass, nearest_tail_mass, rel_tol=0.0, abs_tol=1e-12):
        tail_mass = float(nearest_tail_mass)
    full_tail_count = int(math.floor(tail_mass))
    fractional_tail_weight = tail_mass - full_tail_count
    tail_scale = max((abs(x) for x in ordered_losses), default=0.0)
    if tail_scale > 0 and tail_mass > 0:
        weighted_tail_sum = math.fsum(
            ordered_losses[i] / tail_scale for i in range(full_tail_count)
        )
        if fractional_tail_weight > 0 and full_tail_count < len(ordered_losses):
            weighted_tail_sum += (
                ordered_losses[full_tail_count] / tail_scale
            ) * fractional_tail_weight
        cvar = tail_scale * (weighted_tail_sum / tail_mass)
        if not math.isfinite(cvar):
            cvar = None
            numeric_warnings.append("historical_cvar_numeric_failure")
    else:
        cvar = 0.0 if tail_mass > 0 else None
    downside = [min(0.0, r) for r in returns]
    downside_scale = max((abs(x) for x in downside), default=0.0)
    downside_deviation = (downside_scale * math.sqrt(
        math.fsum((x / downside_scale) ** 2 for x in downside) / len(downside)
    )) if downside_scale else 0.0
    if not math.isfinite(downside_deviation):
        downside_deviation = None
        numeric_warnings.append("downside_deviation_out_of_float_range")

    enough = len(returns) >= min_returns
    required_metrics = (
        cumulative_return, mean_return, volatility, downside_deviation, var, cvar
    )
    metrics_complete = all(value is not None and math.isfinite(value)
                           for value in required_metrics)
    result_status = ("insufficient_data" if not enough else
                     ("available" if metrics_complete and not numeric_warnings else "partial"))
    return {"version": VERSION, "lesson": 3, "status": result_status,
            "sample_size": len(returns), "returns": returns,
            "cumulative_return": cumulative_return, "mean_return": mean_return,
            "volatility_sample": volatility, "downside_deviation": downside_deviation,
            "max_drawdown": max_dd, "historical_var_loss": var, "historical_cvar_loss": cvar,
            "cvar_tail_mass": tail_mass,
            "confidence": confidence, "minimum_returns_required": min_returns,
            "timestamp_order_verified": True, "timestamp_spacing_verified": True,
            "timestamp_semantics": "price_observation_time_ms",
            "expected_interval_ms": expected_interval,
            "observation_time_ms": observation_time, "point_in_time_verified": True,
            "first_timestamp_ms": stamps[0], "last_timestamp_ms": stamps[-1],
            "numeric_warnings": numeric_warnings,
            "score": None, "trade_instruction": None,
            "limitations": ["Historical VaR/CVaR are sample-dependent and do not bound future losses.",
                            "No costs, funding, slippage or execution model are included."]}



def analyze_volume_quality(
    bars: Any,
    *,
    baseline_window: int = 20,
    spread_bps: float | None = None,
    bid_depth_quote: float | None = None,
    ask_depth_quote: float | None = None,
    observed_at_ms: int | None = None,
    instrument_identity_key: str | None = None,
    liquidity_evidence: dict | None = None,
    max_liquidity_age_ms: int = 5_000,
    expected_interval_ms: int | None = None,
) -> dict:
    """Describe volume without skipping bad bars or hiding temporal uncertainty."""
    if (isinstance(baseline_window, bool) or not isinstance(baseline_window, int)
            or baseline_window < 2):
        return {"status": "invalid_request", "lesson": 4, "score": None,
                "reason": "baseline_window_must_be_integer_at_least_2"}
    expected_interval = _integer(expected_interval_ms) if expected_interval_ms is not None else None
    if expected_interval_ms is not None and (expected_interval is None or expected_interval <= 0):
        return {"status": "invalid_request", "lesson": 4, "score": None,
                "reason": "expected_interval_must_be_positive_integer"}
    if (isinstance(max_liquidity_age_ms, bool) or not isinstance(max_liquidity_age_ms, int)
            or max_liquidity_age_ms < 0):
        return {"status": "invalid_request", "lesson": 4, "score": None,
                "reason": "max_liquidity_age_must_be_nonnegative_integer"}

    source_status = "available"
    source_quality: dict = {}
    upstream_optional_rejections: dict = {}
    is_normalized_input = isinstance(bars, dict)
    if is_normalized_input:
        source_status = bars.get("status", "invalid_input")
        source_quality = bars.get("quality")
        if not isinstance(source_quality, dict):
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": "normalization_quality_must_be_object"}
        if source_status not in ("available", "partial", "insufficient_data"):
            status = source_status if source_status in ("invalid_input", "invalid_request", "invalid_data") else "invalid_input"
            return {"status": status, "lesson": 4, "score": None,
                    "reason": "source_normalization_not_usable", "time_integrity": source_quality}
        upstream_gap_count = source_quality.get("gap_count", 0)
        upstream_gaps = source_quality.get("gaps", [])
        upstream_rejected = source_quality.get("rejected", {})
        if (isinstance(upstream_gap_count, bool) or not isinstance(upstream_gap_count, int)
                or upstream_gap_count < 0 or not isinstance(upstream_gaps, list)
                or len(upstream_gaps) != upstream_gap_count):
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": "invalid_normalization_gap_metadata", "time_integrity": source_quality}
        if not isinstance(upstream_rejected, dict) or any(
                isinstance(count, bool) or not isinstance(count, int) or count < 0
                for count in upstream_rejected.values()):
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": "invalid_normalization_rejection_metadata", "time_integrity": source_quality}
        upstream_optional_rejections = upstream_rejected
        if source_status == "available" and (
                upstream_gap_count > 0 or any(upstream_rejected.values())):
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": "normalization_status_conflicts_with_quality_metadata",
                    "time_integrity": source_quality}
        if upstream_gap_count:
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": "upstream_candle_gap", "time_integrity": source_quality}
        source_interval = source_quality.get("expected_interval_ms")
        if source_interval is not None:
            source_interval = _integer(source_interval)
            if source_interval is None or source_interval <= 0:
                return {"status": "invalid_data", "lesson": 4, "score": None,
                        "reason": "invalid_upstream_expected_interval", "time_integrity": source_quality}
            if expected_interval is not None and expected_interval != source_interval:
                return {"status": "invalid_request", "lesson": 4, "score": None,
                        "reason": "expected_interval_conflicts_with_normalizer", "time_integrity": source_quality}
            expected_interval = source_interval
        if source_status == "insufficient_data":
            return {"status": "insufficient_data", "lesson": 4, "score": None,
                    "time_integrity": source_quality}
        if source_quality.get("require_closed") is not True:
            return {"status": "invalid_input", "lesson": 4, "score": None,
                    "reason": "closed_bar_proof_required", "time_integrity": source_quality}
        observed_from_source = _integer(source_quality.get("observed_at_ms"))
        if observed_from_source is None or observed_from_source <= 0:
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": "normalization_observation_time_missing", "time_integrity": source_quality}
        if observed_at_ms is not None and _integer(observed_at_ms) != observed_from_source:
            return {"status": "invalid_request", "lesson": 4, "score": None,
                    "reason": "observation_time_conflicts_with_normalizer", "time_integrity": source_quality}
        observed_at_ms = observed_from_source
        closed_bars_verified = True
        bars = bars.get("bars", [])

    if not isinstance(bars, (list, tuple)):
        return {"status": "invalid_input", "lesson": 4, "score": None,
                "reason": "bars_must_be_a_sequence"}
    if not bars:
        return {"status": "insufficient_data", "lesson": 4, "valid_bars": 0, "score": None,
                "time_integrity": source_quality}

    has_time_fields = any(
        isinstance(row, dict) and
        (row.get("open_time_ms") is not None or row.get("close_time_ms") is not None)
        for row in bars
    )
    time_order_verified = False
    time_spacing_verified = False
    closed_bars_verified = False
    timestamps: list[int] = []
    if has_time_fields:
        if any(not isinstance(row, dict) for row in bars):
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": "timestamped_bars_must_be_objects", "time_integrity": source_quality}
        open_presence = [row.get("open_time_ms") is not None for row in bars]
        close_presence = [row.get("close_time_ms") is not None for row in bars]
        if any(open_presence) and not all(open_presence):
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": "mixed_open_timestamp_availability", "time_integrity": source_quality}
        if any(close_presence) and not all(close_presence):
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": "mixed_close_timestamp_availability", "time_integrity": source_quality}
        if not any(open_presence) and not all(close_presence):
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": "timestamp_fields_inconsistent", "time_integrity": source_quality}
        time_key = "close_time_ms" if all(close_presence) else "open_time_ms"
        timestamps = [_integer(row.get(time_key)) for row in bars]
        if any(stamp is None or stamp <= 0 for stamp in timestamps):
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": "bar_timestamps_must_be_positive_integers", "time_integrity": source_quality}
        if any(current <= previous for previous, current in zip(timestamps, timestamps[1:])):
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": "bar_timestamps_must_be_strictly_increasing", "time_integrity": source_quality}
        time_order_verified = True
        if observed_at_ms is not None:
            now = _integer(observed_at_ms)
            if now is None or now <= 0:
                return {"status": "invalid_request", "lesson": 4, "score": None,
                        "reason": "observed_at_ms_must_be_positive_integer",
                        "time_integrity": source_quality}
            if all(close_presence) and timestamps[-1] > now:
                return {"status": "invalid_data", "lesson": 4, "score": None,
                        "reason": "bar_timestamp_after_observation", "time_integrity": source_quality}
            if all(open_presence) and not all(close_presence) and expected_interval is not None:
                if timestamps[-1] + expected_interval > now:
                    return {"status": "invalid_data", "lesson": 4, "score": None,
                            "reason": "bar_close_after_observation", "time_integrity": source_quality}
        if expected_interval is not None:
            if any(current - previous != expected_interval
                   for previous, current in zip(timestamps, timestamps[1:])):
                return {"status": "invalid_data", "lesson": 4, "score": None,
                        "reason": "bar_timestamps_must_match_expected_interval",
                        "time_integrity": source_quality}
            time_spacing_verified = True
        if all(open_presence) and all(close_presence):
            for index, row in enumerate(bars):
                open_stamp = _integer(row.get("open_time_ms"))
                close_stamp = _integer(row.get("close_time_ms"))
                if (open_stamp is None or close_stamp is None or close_stamp <= open_stamp
                        or (expected_interval is not None
                            and close_stamp - open_stamp != expected_interval)):
                    return {"status": "invalid_data", "lesson": 4, "score": None,
                            "reason": f"bar_{index}_invalid_open_close_interval",
                            "time_integrity": source_quality}
        if observed_at_ms is not None:
            if all(close_presence):
                closed_bars_verified = True
            elif all(open_presence) and expected_interval is not None:
                closed_bars_verified = True

    parsed = []
    invalid_quote_volume_count = 0
    invalid_quote_volume_reasons = []
    invalid_trade_count_count = 0
    invalid_trade_count_reasons = []
    invalid_taker_buy_count = 0
    invalid_taker_buy_reasons = []
    invalid_taker_sell_count = 0
    invalid_taker_sell_reasons = []
    invalid_side_volume_count = 0
    invalid_side_volume_reasons = []
    invalid_side_trade_count_count = 0
    invalid_side_trade_count_reasons = []
    for index, row in enumerate(bars):
        if not isinstance(row, dict):
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": f"bar_{index}_must_be_object", "time_integrity": source_quality}
        price = _number(row.get("close"))
        volume = _number(row.get("volume"))
        if price is None or price <= 0 or volume is None or volume < 0:
            reason = ("timestamped_bar_failed_value_validation" if has_time_fields
                      else f"bar_{index}_failed_value_validation")
            return {"status": "invalid_data", "lesson": 4, "score": None,
                    "reason": reason, "invalid_bar_count": 1,
                    "time_integrity": source_quality}
        quote_raw = row.get("quote_volume")
        quote = _number(quote_raw) if quote_raw is not None else None
        if quote_raw is not None:
            invalid_reason = None
            if quote is None:
                invalid_reason = "quote_volume_non_numeric_or_nonfinite"
            elif quote < 0:
                invalid_reason = "quote_volume_negative"
            elif (volume == 0 and quote > 0) or (volume > 0 and quote == 0):
                # With a positive close price, base and quote traded amounts
                # cannot have opposite zero/nonzero states. Keep OHLCV usable,
                # but exclude the inconsistent optional quote metric.
                invalid_reason = "quote_base_zero_mismatch"
            if invalid_reason is not None:
                quote = None
                invalid_quote_volume_count += 1
                invalid_quote_volume_reasons.append({
                    "bar_index": index, "reason": invalid_reason,
                })
        trade_count_raw = row.get("trade_count")
        trade_count = _integer(trade_count_raw) if trade_count_raw is not None else None
        if trade_count_raw is not None:
            trade_count_reason = None
            if trade_count is None or trade_count < 0:
                trade_count_reason = "trade_count_must_be_nonnegative_integer"
            elif trade_count > (2**53 - 1):
                trade_count_reason = "trade_count_exceeds_exact_float_integer_range"
            elif (trade_count == 0) != (volume == 0):
                trade_count_reason = "trade_count_volume_zero_mismatch"
            if trade_count_reason is not None:
                invalid_trade_count_count += 1
                invalid_trade_count_reasons.append({
                    "bar_index": index, "reason": trade_count_reason,
                })
                trade_count = None

        taker_buy_raw = row.get("taker_buy_base_volume")
        taker_buy = _number(taker_buy_raw) if taker_buy_raw is not None else None
        if taker_buy_raw is not None and (
            taker_buy is None or taker_buy < 0 or taker_buy > volume
        ):
            invalid_taker_buy_count += 1
            invalid_taker_buy_reasons.append({
                "bar_index": index, "reason": "taker_buy_base_volume_out_of_range",
            })
            taker_buy = None

        taker_sell_raw = row.get("taker_sell_base_volume")
        taker_sell = _number(taker_sell_raw) if taker_sell_raw is not None else None
        if taker_sell_raw is not None and (
            taker_sell is None or taker_sell < 0 or taker_sell > volume
        ):
            invalid_taker_sell_count += 1
            invalid_taker_sell_reasons.append({
                "bar_index": index, "reason": "taker_sell_base_volume_out_of_range",
            })
            taker_sell = None
        if taker_sell_raw is not None and taker_buy_raw is None:
            invalid_side_volume_count += 1
            invalid_side_volume_reasons.append({
                "bar_index": index, "reason": "taker_sell_without_taker_buy",
            })
            taker_sell = None
        elif taker_buy is not None and taker_sell is not None and not math.isclose(
            taker_buy + taker_sell, volume, rel_tol=1e-10, abs_tol=1e-12,
        ):
            invalid_side_volume_count += 1
            invalid_side_volume_reasons.append({
                "bar_index": index, "reason": "taker_buy_sell_volume_mismatch",
            })
            taker_buy = taker_sell = None

        buy_count_raw = row.get("buy_trade_count")
        sell_count_raw = row.get("sell_trade_count")
        buy_trade_count = _integer(buy_count_raw) if buy_count_raw is not None else None
        sell_trade_count = _integer(sell_count_raw) if sell_count_raw is not None else None
        if buy_count_raw is not None or sell_count_raw is not None:
            if (buy_trade_count is None or buy_trade_count < 0
                    or sell_trade_count is None or sell_trade_count < 0
                    or buy_trade_count > (2**53 - 1) or sell_trade_count > (2**53 - 1)
                    or trade_count is None or buy_trade_count + sell_trade_count != trade_count):
                invalid_side_trade_count_count += 1
                invalid_side_trade_count_reasons.append({
                    "bar_index": index, "reason": "buy_sell_trade_count_mismatch_or_invalid",
                })
                buy_trade_count = sell_trade_count = None

        parsed_bar = {
            "close": price, "volume": volume, "quote_volume": quote,
            "trade_count": trade_count, "taker_buy_base_volume": taker_buy,
            "taker_sell_base_volume": taker_sell,
            "buy_trade_count": buy_trade_count, "sell_trade_count": sell_trade_count,
        }
        parsed.append(parsed_bar)

    if len(parsed) < 2:
        return {"status": "insufficient_data", "lesson": 4, "valid_bars": len(parsed),
                "score": None, "time_order_verified": time_order_verified,
                "time_spacing_verified": time_spacing_verified, "time_integrity": source_quality}
    last = parsed[-1]
    previous = parsed[max(0, len(parsed) - baseline_window - 1):-1]
    volumes = [x["volume"] for x in previous]
    median_volume = _safe_median(volumes)
    baseline_sample_count = len(volumes)
    baseline_complete = baseline_sample_count >= baseline_window

    invalid_numeric_outputs = []

    def safe_ratio(numerator: float | None, denominator: float | None,
                   field_name: str) -> float | None:
        if numerator is None or denominator is None:
            return None
        if denominator <= 0:
            invalid_numeric_outputs.append(f"{field_name}_denominator_nonpositive")
            return None
        value = numerator / denominator
        if not math.isfinite(value):
            invalid_numeric_outputs.append(field_name)
            return None
        return value

    relative_volume = safe_ratio(last["volume"], median_volume, "relative_volume")
    prior_trade_counts = [x["trade_count"] for x in previous if x["trade_count"] is not None]
    median_prior_trade_count = _safe_median(prior_trade_counts)
    trade_count_baseline_sample_count = len(prior_trade_counts)
    trade_count_baseline_complete = trade_count_baseline_sample_count >= baseline_window
    relative_trade_count = safe_ratio(
        _number(last["trade_count"]) if last["trade_count"] is not None else None,
        median_prior_trade_count, "relative_trade_count",
    )
    trade_count_change_ratio = safe_ratio(
        float(last["trade_count"]) if last["trade_count"] is not None else None,
        _number(parsed[-2]["trade_count"]) if parsed[-2]["trade_count"] is not None else None,
        "trade_count_change",
    )
    trade_count_change = (
        trade_count_change_ratio - 1.0 if trade_count_change_ratio is not None else None
    )
    if trade_count_change is not None and not math.isfinite(trade_count_change):
        invalid_numeric_outputs.append("trade_count_change")
        trade_count_change = None

    previous_quote = [x["quote_volume"] for x in previous if x["quote_volume"] is not None]
    median_quote = _safe_median(previous_quote)
    quote_baseline_sample_count = len(previous_quote)
    quote_baseline_complete = quote_baseline_sample_count >= baseline_window
    relative_quote_volume = safe_ratio(last["quote_volume"], median_quote, "relative_quote_volume")
    price_ratio = safe_ratio(last["close"], parsed[-2]["close"], "latest_price_return")
    price_return = price_ratio - 1.0 if price_ratio is not None else None
    if price_return is not None and not math.isfinite(price_return):
        invalid_numeric_outputs.append("latest_price_return")
        price_return = None
    volume_ratio = safe_ratio(last["volume"], parsed[-2]["volume"], "volume_change")
    volume_change = volume_ratio - 1.0 if volume_ratio is not None else None
    if volume_change is not None and not math.isfinite(volume_change):
        invalid_numeric_outputs.append("volume_change")
        volume_change = None

    divergence = None
    if (price_return is not None and volume_change is not None
            and price_return != 0 and volume_change != 0):
        divergence = "price_up_volume_down" if price_return > 0 and volume_change < 0 else (
            "price_down_volume_up" if price_return < 0 and volume_change > 0 else None)

    invalid_liquidity_fields = []

    def nonnegative_optional(value: Any, field_name: str) -> float | None:
        if value is None:
            return None
        parsed_value = _number(value)
        if parsed_value is None or parsed_value < 0:
            invalid_liquidity_fields.append(field_name)
            return None
        return parsed_value

    spread = nonnegative_optional(spread_bps, "spread_bps")
    bid_depth = nonnegative_optional(bid_depth_quote, "bid_depth_quote")
    ask_depth = nonnegative_optional(ask_depth_quote, "ask_depth_quote")
    supplied_liquidity = any(x is not None for x in (spread_bps, bid_depth_quote, ask_depth_quote))
    provenance_status = "not_supplied"
    provenance_summary = None
    if supplied_liquidity:
        if liquidity_evidence is None:
            provenance_status = "missing"
        elif not isinstance(liquidity_evidence, dict):
            provenance_status = "invalid_metadata"
        elif (_integer(observed_at_ms) is None or _integer(observed_at_ms) <= 0
              or not isinstance(instrument_identity_key, str) or not instrument_identity_key.strip()):
            provenance_status = "missing_context"
        else:
            evidence = liquidity_evidence
            source = evidence.get("source")
            evidence_identity = evidence.get("instrument_identity_key")
            evidence_ts = _integer(evidence.get("timestamp_ms"))
            received_ts = _integer(evidence.get("received_at_ms"))
            if (not isinstance(source, str) or not source.strip()
                    or not isinstance(evidence_identity, str) or not evidence_identity.strip()
                    or evidence_ts is None or received_ts is None):
                provenance_status = "invalid_metadata"
            elif evidence_identity.strip() != instrument_identity_key.strip():
                provenance_status = "instrument_mismatch"
            elif evidence_ts > _integer(observed_at_ms):
                provenance_status = "future"
            elif received_ts > _integer(observed_at_ms):
                provenance_status = "receive_time_future"
            elif received_ts < evidence_ts:
                provenance_status = "clock_inconsistent"
            elif _integer(observed_at_ms) - evidence_ts > max_liquidity_age_ms:
                provenance_status = "stale"
            else:
                provenance_status = "validated"
                provenance_summary = {
                    "source": source.strip(), "timestamp_ms": evidence_ts,
                    "received_at_ms": received_ts,
                    "age_ms": _integer(observed_at_ms) - evidence_ts,
                    "instrument_identity_key": evidence_identity.strip(),
                }
        if provenance_status != "validated":
            spread = bid_depth = ask_depth = None

    depth_imbalance = None
    if bid_depth is not None and ask_depth is not None:
        depth_scale = max(bid_depth, ask_depth)
        if depth_scale > 0:
            bid_scaled, ask_scaled = bid_depth / depth_scale, ask_depth / depth_scale
            depth_imbalance = (bid_scaled - ask_scaled) / (bid_scaled + ask_scaled)

    # Report spread and depth coverage independently. A validated one-sided book
    # is not a complete depth observation, and an all-zero book has no defined
    # bid/ask imbalance. A one-sided positive-vs-zero book is still measurable.
    spread_supplied = spread_bps is not None
    depth_supplied = bid_depth_quote is not None or ask_depth_quote is not None
    spread_component_status = (
        "not_supplied" if not spread_supplied else
        ("unavailable" if provenance_status != "validated" else
         ("partial" if "spread_bps" in invalid_liquidity_fields else "available"))
    )
    depth_component_status = (
        "not_supplied" if not depth_supplied else
        ("unavailable" if provenance_status != "validated" else
         ("partial" if bid_depth is None or ask_depth is None or depth_imbalance is None
          else "available"))
    )

    upstream_invalid_quote_count = upstream_optional_rejections.get("invalid_quote_volume", 0)
    upstream_invalid_trade_count = upstream_optional_rejections.get("invalid_trade_count", 0)
    upstream_invalid_taker_buy_count = upstream_optional_rejections.get("invalid_taker_buy_volume", 0)
    upstream_invalid_taker_sell_count = upstream_optional_rejections.get("invalid_taker_sell_volume", 0)
    upstream_invalid_side_volume_count = upstream_optional_rejections.get("invalid_side_volume", 0)
    upstream_invalid_side_trade_count_count = upstream_optional_rejections.get("invalid_side_trade_count", 0)
    total_invalid_quote_volume_count = invalid_quote_volume_count + upstream_invalid_quote_count
    total_invalid_trade_count_count = invalid_trade_count_count + upstream_invalid_trade_count
    total_invalid_taker_buy_count = invalid_taker_buy_count + upstream_invalid_taker_buy_count
    total_invalid_taker_sell_count = invalid_taker_sell_count + upstream_invalid_taker_sell_count
    total_invalid_side_volume_count = invalid_side_volume_count + upstream_invalid_side_volume_count
    total_invalid_side_trade_count_count = invalid_side_trade_count_count + upstream_invalid_side_trade_count_count

    quote_data_present = any(
        item["quote_volume"] is not None for item in parsed
    )
    quote_component_status = (
        "not_supplied" if not quote_data_present and total_invalid_quote_volume_count == 0 else
        ("available" if quote_baseline_complete
         and last["quote_volume"] is not None
         and relative_quote_volume is not None
         and total_invalid_quote_volume_count == 0 else "partial")
    )
    trade_count_data_present = any(item["trade_count"] is not None for item in parsed)
    trade_count_component_status = (
        "not_supplied" if not trade_count_data_present and total_invalid_trade_count_count == 0 else
        ("available" if trade_count_baseline_complete
         and last["trade_count"] is not None
         and relative_trade_count is not None
         and trade_count_change is not None
         and total_invalid_trade_count_count == 0 else "partial")
    )
    taker_buy_data_present = any(
        item["taker_buy_base_volume"] is not None for item in parsed
    )
    explicit_taker_sell_rows = [
        item for item in parsed if item["taker_sell_base_volume"] is not None
    ]
    explicit_taker_sell_coverage = len(explicit_taker_sell_rows) / len(parsed) if parsed else 0.0
    taker_buy_ratio = safe_ratio(
        last["taker_buy_base_volume"], last["volume"], "taker_buy_ratio"
    )
    taker_buy_imbalance = (
        2.0 * taker_buy_ratio - 1.0 if taker_buy_ratio is not None else None
    )
    explicit_taker_sell_volume = last["taker_sell_base_volume"]
    taker_sell_base_volume = (
        explicit_taker_sell_volume if explicit_taker_sell_volume is not None else
        (last["volume"] - last["taker_buy_base_volume"]
         if last["taker_buy_base_volume"] is not None else None)
    )
    taker_sell_volume_source = (
        "provided" if explicit_taker_sell_volume is not None else
        ("derived_from_total_minus_buy" if taker_sell_base_volume is not None else "not_supplied")
    )
    taker_flow_component_status = (
        "not_supplied" if not taker_buy_data_present and total_invalid_taker_buy_count == 0
        and total_invalid_taker_sell_count == 0 and total_invalid_side_volume_count == 0 else
        ("available" if taker_buy_ratio is not None
         and total_invalid_taker_buy_count == 0
         and total_invalid_taker_sell_count == 0
         and total_invalid_side_volume_count == 0
         and (not explicit_taker_sell_rows or len(explicit_taker_sell_rows) == len(parsed))
         else "partial")
    )
    buy_sell_count_rows = [
        item for item in parsed
        if item["buy_trade_count"] is not None and item["sell_trade_count"] is not None
    ]
    buy_sell_trade_count_coverage = len(buy_sell_count_rows) / len(parsed) if parsed else 0.0
    latest_buy_trade_count = last["buy_trade_count"]
    latest_sell_trade_count = last["sell_trade_count"]
    buy_sell_trade_count_component_status = (
        "not_supplied" if not buy_sell_count_rows and total_invalid_side_trade_count_count == 0 else
        ("available" if latest_buy_trade_count is not None and latest_sell_trade_count is not None
         and latest_buy_trade_count + latest_sell_trade_count == last["trade_count"]
         and total_invalid_side_trade_count_count == 0
         and len(buy_sell_count_rows) == len(parsed) else "partial")
    )
    buy_trade_share = (
        latest_buy_trade_count / last["trade_count"]
        if latest_buy_trade_count is not None and last["trade_count"] else None
    )
    buy_sell_trade_imbalance = (
        (latest_buy_trade_count - latest_sell_trade_count) / last["trade_count"]
        if latest_buy_trade_count is not None and latest_sell_trade_count is not None
        and last["trade_count"] else None
    )
    liquidity_component_status = (
        "not_supplied" if not supplied_liquidity else
        ("unavailable" if provenance_status != "validated" else
         ("partial" if invalid_liquidity_fields
          or "partial" in (spread_component_status, depth_component_status)
          else "available"))
    )
    required_metric_missing = [
        name for name, value in (
            ("relative_volume", relative_volume),
            ("volume_change", volume_change),
            ("latest_price_return", price_return),
        )
        if value is None
    ]
    quality_is_partial = (
        source_status == "partial" or invalid_quote_volume_count > 0
        or not time_order_verified or (has_time_fields and not time_spacing_verified)
        or not closed_bars_verified or not baseline_complete
        or bool(invalid_numeric_outputs) or bool(required_metric_missing)
        or quote_component_status == "partial"
        or trade_count_component_status == "partial"
        or taker_flow_component_status == "partial"
        or buy_sell_trade_count_component_status == "partial"
        or liquidity_component_status in ("partial", "unavailable")
    )
    status = "partial" if quality_is_partial else "available"
    return {
        "version": VERSION, "lesson": 4, "status": status,
        "valid_bars": len(parsed), "invalid_bar_count": 0,
        "invalid_quote_volume_count": total_invalid_quote_volume_count,
        "invalid_quote_volume_reasons": invalid_quote_volume_reasons,
        "invalid_trade_count_count": total_invalid_trade_count_count,
        "invalid_trade_count_reasons": invalid_trade_count_reasons,
        "invalid_taker_buy_count": total_invalid_taker_buy_count,
        "invalid_taker_buy_reasons": invalid_taker_buy_reasons,
        "invalid_taker_sell_count": total_invalid_taker_sell_count,
        "invalid_taker_sell_reasons": invalid_taker_sell_reasons,
        "invalid_side_volume_count": total_invalid_side_volume_count,
        "invalid_side_volume_reasons": invalid_side_volume_reasons,
        "invalid_side_trade_count_count": total_invalid_side_trade_count_count,
        "invalid_side_trade_count_reasons": invalid_side_trade_count_reasons,
        "upstream_optional_rejections": {
            "invalid_quote_volume": upstream_invalid_quote_count,
            "invalid_trade_count": upstream_invalid_trade_count,
            "invalid_taker_buy_volume": upstream_invalid_taker_buy_count,
            "invalid_taker_sell_volume": upstream_invalid_taker_sell_count,
            "invalid_side_volume": upstream_invalid_side_volume_count,
            "invalid_side_trade_count": upstream_invalid_side_trade_count_count,
        },
        "time_integrity": source_quality,
        "time_order_verified": time_order_verified,
        "time_spacing_verified": time_spacing_verified,
        "closed_bars_verified": closed_bars_verified,
        "expected_interval_ms": expected_interval,
        "latest_price_return": price_return,
        "latest_base_volume": last["volume"], "median_prior_base_volume": median_volume,
        "baseline_window_requested": baseline_window,
        "baseline_sample_count": baseline_sample_count,
        "baseline_complete": baseline_complete,
        "relative_volume": relative_volume,
        "latest_quote_volume": last["quote_volume"],
        "median_prior_quote_volume": median_quote,
        "quote_baseline_sample_count": quote_baseline_sample_count,
        "quote_baseline_complete": quote_baseline_complete,
        "quote_component_status": quote_component_status,
        "relative_quote_volume": relative_quote_volume,
        "latest_trade_count": last["trade_count"],
        "median_prior_trade_count": median_prior_trade_count,
        "trade_count_baseline_sample_count": trade_count_baseline_sample_count,
        "trade_count_baseline_complete": trade_count_baseline_complete,
        "relative_trade_count": relative_trade_count,
        "trade_count_change": trade_count_change,
        "trade_count_component_status": trade_count_component_status,
        "latest_taker_buy_base_volume": last["taker_buy_base_volume"],
        "latest_taker_sell_base_volume": taker_sell_base_volume,
        "taker_sell_volume_source": taker_sell_volume_source,
        "explicit_taker_sell_volume_coverage": explicit_taker_sell_coverage,
        "latest_buy_trade_count": latest_buy_trade_count,
        "latest_sell_trade_count": latest_sell_trade_count,
        "buy_sell_trade_count_coverage": buy_sell_trade_count_coverage,
        "buy_trade_share": buy_trade_share,
        "buy_sell_trade_imbalance": buy_sell_trade_imbalance,
        "buy_sell_trade_count_component_status": buy_sell_trade_count_component_status,
        "taker_buy_ratio": taker_buy_ratio,
        "taker_buy_imbalance": taker_buy_imbalance,
        "taker_flow_component_status": taker_flow_component_status,
        "volume_change": volume_change, "price_volume_divergence": divergence,
        "spread_bps": spread, "bid_depth_quote": bid_depth, "ask_depth_quote": ask_depth,
        "depth_imbalance": depth_imbalance,
        "spread_component_status": spread_component_status,
        "depth_component_status": depth_component_status,
        "invalid_liquidity_fields": invalid_liquidity_fields,
        "liquidity_component_status": liquidity_component_status,
        "liquidity_provenance_status": provenance_status,
        "liquidity_evidence": provenance_summary,
        "invalid_numeric_outputs": invalid_numeric_outputs,
        "required_metric_missing": required_metric_missing,
        "score": None,
        "limitations": [
            "Base volume is not comparable across different instruments without unit normalization.",
            "A partial historical baseline is explicitly identified; its ratios are less stable.",
            "Displayed depth is not guaranteed executable liquidity.",
            "OHLCV cannot identify wash trading or the beneficial owner of trades.",
        ],
    }



def detect_swings(
    bars: Any,
    *,
    left_bars: int = 2,
    right_bars: int = 2,
    expected_interval_ms: int | None = None,
    observed_at_ms: int | None = None,
) -> dict:
    """Emit only unique confirmed pivots from a fully closed, regular OHLCV series."""
    expected_interval = _integer(expected_interval_ms)
    observed = _integer(observed_at_ms)
    if (not isinstance(bars, (list, tuple))
            or isinstance(left_bars, bool) or not isinstance(left_bars, int) or left_bars < 1
            or isinstance(right_bars, bool) or not isinstance(right_bars, int) or right_bars < 1
            or expected_interval is None or expected_interval <= 0
            or observed is None or observed <= 0):
        return {
            "status": "invalid_request", "lesson": 5, "swings": [],
            "reason": "positive_interval_and_observation_time_required",
            "lookahead_safe": False, "interval_integrity": False,
        }

    validated = []
    previous_open = None
    previous_close = None
    for index, row in enumerate(bars):
        if not isinstance(row, dict):
            return {"status": "invalid_data", "lesson": 5, "swings": [],
                    "reason": f"bar_{index}_must_be_object", "lookahead_safe": False,
                    "interval_integrity": False}
        op, hi, lo, cl = (_number(row.get(key)) for key in ("open", "high", "low", "close"))
        volume = _number(row.get("volume"))
        stamp = _integer(row.get("open_time_ms"))
        close_stamp = _integer(row.get("close_time_ms"))
        if (any(value is None or value <= 0 for value in (op, hi, lo, cl))
                or hi < max(op, cl, lo) or lo > min(op, cl, hi)
                or volume is None or volume < 0
                or stamp is None or close_stamp is None or stamp <= 0
                or close_stamp - stamp != expected_interval or close_stamp > observed):
            return {"status": "invalid_data", "lesson": 5, "swings": [],
                    "reason": f"bar_{index}_failed_closed_ohlcv_validation",
                    "lookahead_safe": False, "interval_integrity": False}
        if previous_open is not None:
            if stamp - previous_open != expected_interval:
                return {"status": "invalid_data", "lesson": 5, "swings": [],
                        "reason": "unexpected_bar_interval", "lookahead_safe": False,
                        "interval_integrity": False}
            if previous_close is not None and stamp < previous_close:
                return {"status": "invalid_data", "lesson": 5, "swings": [],
                        "reason": "overlapping_candle_windows", "lookahead_safe": False,
                        "interval_integrity": False}
        validated.append({
            "open_time_ms": stamp, "close_time_ms": close_stamp,
            "high": hi, "low": lo,
        })
        previous_open, previous_close = stamp, close_stamp

    minimum_bars = left_bars + right_bars + 1
    if len(validated) < minimum_bars:
        return {
            "version": VERSION, "lesson": 5, "status": "insufficient_data",
            "swings": [], "swing_high_count": 0, "swing_low_count": 0,
            "structure": "insufficient_structure", "interval_integrity": True,
            "expected_interval_ms": expected_interval, "lookahead_safe": True,
            "bars_received": len(validated), "bars_required": minimum_bars,
            "score": None,
        }

    swings = []
    for index in range(left_bars, len(validated) - right_bars):
        window = validated[index - left_bars:index + right_bars + 1]
        high = validated[index]["high"]
        low = validated[index]["low"]
        confirm_index = index + right_bars
        confirm_time = validated[confirm_index]["close_time_ms"]
        if confirm_time <= validated[index]["open_time_ms"]:
            return {"status": "invalid_data", "lesson": 5, "swings": [],
                    "reason": "confirmation_must_follow_pivot_time",
                    "lookahead_safe": False, "interval_integrity": False}
        highs = [item["high"] for item in window]
        lows = [item["low"] for item in window]
        if high == max(highs) and highs.count(high) == 1:
            swings.append({
                "type": "swing_high", "index": index, "price": high,
                "pivot_open_time_ms": validated[index]["open_time_ms"],
                "confirmed_at_ms": confirm_time,
                "confirmation_delay_bars": right_bars,
            })
        if low == min(lows) and lows.count(low) == 1:
            swings.append({
                "type": "swing_low", "index": index, "price": low,
                "pivot_open_time_ms": validated[index]["open_time_ms"],
                "confirmed_at_ms": confirm_time,
                "confirmation_delay_bars": right_bars,
            })

    swings.sort(key=lambda item: (item["index"], item["type"]))
    high_swings = [item for item in swings if item["type"] == "swing_high"]
    low_swings = [item for item in swings if item["type"] == "swing_low"]
    trend = "insufficient_structure"
    if len(high_swings) >= 2 and len(low_swings) >= 2:
        higher_highs = high_swings[-1]["price"] > high_swings[-2]["price"]
        higher_lows = low_swings[-1]["price"] > low_swings[-2]["price"]
        lower_highs = high_swings[-1]["price"] < high_swings[-2]["price"]
        lower_lows = low_swings[-1]["price"] < low_swings[-2]["price"]
        trend = "uptrend_structure" if higher_highs and higher_lows else (
            "downtrend_structure" if lower_highs and lower_lows else "mixed_or_range")
    return {
        "version": VERSION, "lesson": 5, "status": "available",
        "swings": swings, "swing_high_count": len(high_swings),
        "swing_low_count": len(low_swings), "structure": trend,
        "interval_integrity": True, "expected_interval_ms": expected_interval,
        "observation_time_ms": observed, "bars_evaluated": len(validated),
        "evaluated_pivot_count": max(0, len(validated) - left_bars - right_bars),
        "lookahead_safe": True,
        "confirmation_rule": "pivot is emitted at the close of the final right-side confirmation bar",
        "score": None,
    }



def _run_lesson_1_from_payload(payload: dict) -> dict | None:
    """Evaluate independent microstructure evidence without requiring OHLCV bars."""
    required = ("instrument", "orderbook", "microstructure_observed_at_ms")
    supplied = [key in payload for key in required]
    if not any(supplied):
        return None
    if not all(supplied):
        return {
            "status": "invalid_request",
            "reason": "instrument_orderbook_and_microstructure_observation_time_required_together",
            "score": None, "entry_ready": False, "real_orders_enabled": False,
        }

    from .storm_genesis_market_structure import analyze_market_structure
    return analyze_market_structure(
        payload["instrument"], payload["orderbook"], payload.get("trades"),
        observed_at_ms=payload["microstructure_observed_at_ms"],
        max_book_age_ms=payload.get("max_book_age_ms", 5_000),
        max_trade_age_ms=payload.get("max_trade_age_ms", 180_000),
        depth_levels=payload.get("depth_levels", 20),
        trade_instrument_identity_key=payload.get("trade_instrument_identity_key"),
    )


def run_foundation(payload: dict) -> dict:
    """Run lessons 1-5 read-only on one closed-candle and point-in-time request."""
    safe_flags = {
        "read_only": True, "shadow_only": True, "real_orders_enabled": False,
        "candidate_membership_changed": False, "candidate_order_changed": False,
        "candidate_score_changed": False, "score_1_to_10": None,
    }
    if not isinstance(payload, dict):
        return {"version": VERSION, "status": "invalid_input",
                "error": "payload_must_be_object", **safe_flags}

    # Lesson 1 has independent inputs and must not be suppressed by missing OHLCV.
    lesson_1 = _run_lesson_1_from_payload(payload)

    integer_options = {
        "minimum_returns": (100, 2),
        "volume_baseline_window": (20, 2),
        "swing_left_bars": (2, 1),
        "swing_right_bars": (2, 1),
    }
    for field, (default, minimum) in integer_options.items():
        value = payload.get(field, default)
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            return {"version": VERSION, "status": "invalid_request",
                    "error": f"{field}_must_be_integer_at_least_{minimum}",
                    "lesson_1_market_structure": lesson_1, **safe_flags}

    observed = _integer(payload.get("observed_at_ms"))
    interval = _integer(payload.get("interval_ms"))
    if observed is None or observed <= 0:
        return {"version": VERSION, "status": "invalid_request",
                "error": "observed_at_ms_must_be_positive_integer",
                "lesson_1_market_structure": lesson_1, **safe_flags}
    if interval is None or interval <= 0:
        return {"version": VERSION, "status": "invalid_request",
                "error": "interval_ms_must_be_positive_integer",
                "lesson_1_market_structure": lesson_1, **safe_flags}

    risk_confidence_raw = payload.get("risk_confidence", 0.95)
    risk_confidence = _number(risk_confidence_raw) if not isinstance(risk_confidence_raw, bool) else None
    if (risk_confidence is None or not isinstance(risk_confidence_raw, (int, float))
            or not 0.5 < risk_confidence < 1.0):
        return {"version": VERSION, "status": "invalid_request",
                "error": "risk_confidence_must_be_numeric_between_0_5_and_1",
                "lesson_1_market_structure": lesson_1, **safe_flags}

    close_time_semantics = payload.get("close_time_semantics", "exclusive")
    normalized = normalize_ohlcv(
        payload.get("bars"), observed_at_ms=observed,
        expected_interval_ms=interval, require_closed=True,
        close_time_semantics=close_time_semantics,
    )
    if normalized.get("status") in ("invalid_input", "invalid_request"):
        not_evaluated = {"status": "not_evaluated", "score": None}
        return {
            "version": VERSION, "status": normalized["status"],
            "reason": normalized.get("quality", {}).get("reason", "normalization_not_usable"),
            **safe_flags,
            "normalization": normalized,
            "lesson_1_market_structure": lesson_1,
            "lesson_2_candles": not_evaluated,
            "lesson_3_returns_risk": not_evaluated,
            "lesson_4_volume_quality": not_evaluated,
            "lesson_5_trend_structure": not_evaluated,
            "resampled": None,
        }

    normalized_interval = normalized["quality"]["expected_interval_ms"]
    candles = analyze_candles(normalized)
    closes = [row["close"] for row in normalized["bars"]]
    close_timestamps = [row["close_time_ms"] for row in normalized["bars"]]
    risk = analyze_return_risk(
        closes, timestamps_ms=close_timestamps,
        expected_interval_ms=normalized_interval, observed_at_ms=observed,
        confidence=risk_confidence,
        min_returns=payload.get("minimum_returns", 100),
    )

    instrument = payload.get("instrument")
    instrument_identity_key = None
    if instrument is not None:
        from .storm_genesis_market_structure import _identity
        canonical_instrument, identity_error = _identity(instrument)
        if canonical_instrument is not None and identity_error is None:
            instrument_identity_key = canonical_instrument["identity_key"]

    volume = analyze_volume_quality(
        normalized,
        baseline_window=payload.get("volume_baseline_window", 20),
        spread_bps=payload.get("spread_bps"),
        bid_depth_quote=payload.get("bid_depth_quote"),
        ask_depth_quote=payload.get("ask_depth_quote"),
        observed_at_ms=observed,
        instrument_identity_key=instrument_identity_key,
        liquidity_evidence=payload.get("liquidity_evidence"),
        max_liquidity_age_ms=payload.get("max_liquidity_age_ms", 5_000),
        expected_interval_ms=normalized_interval,
    )
    swings = detect_swings(
        normalized["bars"],
        left_bars=payload.get("swing_left_bars", 2),
        right_bars=payload.get("swing_right_bars", 2),
        expected_interval_ms=normalized_interval,
        observed_at_ms=observed,
    )

    resampled = None
    if payload.get("target_interval_ms") is not None:
        resampled = resample_ohlcv(
            normalized, base_interval_ms=normalized_interval,
            target_interval_ms=payload["target_interval_ms"],
        )

    lessons = {
        "lesson_2": candles.get("status"),
        "lesson_3": risk.get("status"),
        "lesson_4": volume.get("status"),
        "lesson_5": swings.get("status"),
    }
    if resampled is not None:
        lessons["resampling"] = resampled.get("status")
    if lesson_1 is not None:
        lessons["lesson_1"] = lesson_1.get("status")
    if normalized["status"] == "available" and all(
            value in ("available", "ok", "not_supplied") for value in lessons.values()):
        execution_status = "available"
    elif normalized["status"] == "invalid_data":
        execution_status = "invalid_data"
    else:
        execution_status = "partial"
    return {
        "version": VERSION, "status": normalized["status"],
        "execution_status": execution_status,
        **safe_flags,
        "lesson_statuses": lessons,
        "lesson_1_market_structure": lesson_1,
        "normalization": normalized,
        "lesson_2_candles": candles,
        "lesson_3_returns_risk": risk,
        "lesson_4_volume_quality": volume,
        "lesson_5_trend_structure": swings,
        "resampled": resampled,
    }



def main() -> int:
    try:
        payload = json.load(sys.stdin)
        result = run_foundation(payload)
        json.dump(result, sys.stdout, ensure_ascii=False, allow_nan=False, indent=2)
        sys.stdout.write("\n")
        return 0
    except Exception as exc:  # CLI boundary: fail closed and expose a useful error.
        json.dump({"version": VERSION, "status": "error", "error_type": type(exc).__name__,
                   "error": str(exc), "real_orders_enabled": False}, sys.stdout,
                  ensure_ascii=False, allow_nan=False, indent=2)
        sys.stdout.write("\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
