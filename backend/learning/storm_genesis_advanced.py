"""Read-only implementations for Storm Genesis lessons 11-15.

The module produces auditable evidence only. It never creates a trade decision,
never changes Radar membership/order/rank, and never assigns a candidate score.
"""
from __future__ import annotations

import math
import statistics
from typing import Any


VERSION = "storm-genesis-advanced-v1"


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) else None


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip(), 10)
        except (TypeError, ValueError, OverflowError):
            return None
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return None


def _time(value: Any) -> int | None:
    result = _int(value)
    return result if result is not None and result > 0 else None


def _rows(value: Any) -> tuple[list[dict], int]:
    if not isinstance(value, (list, tuple)):
        return [], 1
    valid = [row for row in value if isinstance(row, dict)]
    return valid, len(value) - len(valid)


def _unit(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _safe_sum(values: list[float]) -> float | None:
    try:
        result = math.fsum(values)
    except (OverflowError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    result = statistics.median(values)
    return result if math.isfinite(result) else None


def _valid_age(observed_at_ms: Any, max_age_ms: Any) -> tuple[int | None, int | None]:
    observed = _time(observed_at_ms)
    age = _int(max_age_ms)
    if observed is None or age is None or age < 0:
        return None, None
    return observed, age


def _pearson_beta(asset: list[float], benchmark: list[float]) -> tuple[float | None, float | None]:
    if len(asset) != len(benchmark) or len(asset) < 3:
        return None, None
    asset_scale = max(abs(x) for x in asset)
    benchmark_scale = max(abs(x) for x in benchmark)
    if asset_scale == 0 or benchmark_scale == 0:
        return None, None
    a = [x / asset_scale for x in asset]
    b = [x / benchmark_scale for x in benchmark]
    mean_a, mean_b = math.fsum(a) / len(a), math.fsum(b) / len(b)
    da = [x - mean_a for x in a]
    db = [x - mean_b for x in b]
    va = math.fsum(x * x for x in da)
    vb = math.fsum(x * x for x in db)
    cov = math.fsum(x * y for x, y in zip(da, db))
    if va <= 0 or vb <= 0:
        return None, None
    correlation = cov / math.sqrt(va * vb)
    correlation = max(-1.0, min(1.0, correlation))
    beta_scaled = (cov / vb) * (asset_scale / benchmark_scale)
    beta = beta_scaled if math.isfinite(beta_scaled) else None
    return correlation, beta


def _return_series(value: Any, *, observed_at_ms: int, max_age_ms: int) -> tuple[list[dict], dict]:
    rows, malformed = _rows(value)
    parsed = []
    rejected = {"malformed": malformed, "invalid": 0, "future": 0, "stale": 0}
    previous = None
    for row in rows:
        stamp, available = _time(row.get("timestamp_ms")), _time(row.get("available_at_ms"))
        result = _num(row.get("return_value"))
        if stamp is None or available is None or result is None:
            rejected["invalid"] += 1
            continue
        if stamp > observed_at_ms or available > observed_at_ms:
            rejected["future"] += 1
            continue
        if available < stamp:
            rejected["invalid"] += 1
            continue
        if previous is not None and stamp <= previous:
            return [], {**rejected, "ordering_error": True}
        parsed.append({"timestamp_ms": stamp, "available_at_ms": available,
                       "return_value": result})
        previous = stamp
    return parsed, rejected


def analyze_market_correlation(
    asset_returns: Any,
    benchmark_returns: Any,
    *,
    observed_at_ms: int,
    asset_metadata: dict,
    benchmark_metadata: dict,
    windows: tuple[int, ...] = (30, 90, 180),
    min_samples: int = 20,
    max_age_ms: int = 86400000,
) -> dict:
    """Lesson 11: timestamp-joined return correlation and beta, without imputation."""
    base = {"version": VERSION, "lesson": 11, "score": None,
            "causality_claimed": False, "independence_claimed": False}
    observed, age = _valid_age(observed_at_ms, max_age_ms)
    minimum = _int(min_samples)
    if (observed is None or minimum is None or minimum < 3
            or not isinstance(asset_metadata, dict)
            or not isinstance(benchmark_metadata, dict)
            or not isinstance(windows, (list, tuple)) or not windows):
        return {**base, "status": "invalid_request", "correlation": None, "beta": None}
    asset_tf = _int(asset_metadata.get("timeframe_ms"))
    benchmark_tf = _int(benchmark_metadata.get("timeframe_ms"))
    asset_quote = _unit(asset_metadata.get("quote_currency"))
    benchmark_quote = _unit(benchmark_metadata.get("quote_currency"))
    asset_return_unit = _unit(asset_metadata.get("return_unit"))
    benchmark_return_unit = _unit(benchmark_metadata.get("return_unit"))
    if (asset_tf is None or asset_tf <= 0 or benchmark_tf != asset_tf
            or asset_quote is None or benchmark_quote != asset_quote
            or asset_return_unit is None or benchmark_return_unit != asset_return_unit):
        return {**base, "status": "incompatible_market_metadata",
                "correlation": None, "beta": None}

    window_values = [_int(window) for window in windows]
    if (any(window is None or window < minimum for window in window_values)
            or len(set(window_values)) != len(window_values)):
        return {**base, "status": "invalid_request", "correlation": None, "beta": None}

    asset, asset_rejected = _return_series(
        asset_returns, observed_at_ms=observed, max_age_ms=age)
    benchmark, benchmark_rejected = _return_series(
        benchmark_returns, observed_at_ms=observed, max_age_ms=age)
    if asset_rejected.get("ordering_error") or benchmark_rejected.get("ordering_error"):
        return {**base, "status": "invalid_data", "correlation": None, "beta": None,
                "reason": "return_timestamps_must_be_strictly_increasing"}

    a_by_time = {row["timestamp_ms"]: row for row in asset}
    b_by_time = {row["timestamp_ms"]: row for row in benchmark}
    common = sorted(set(a_by_time).intersection(b_by_time))
    asset_values = [a_by_time[stamp]["return_value"] for stamp in common]
    benchmark_values = [b_by_time[stamp]["return_value"] for stamp in common]
    latest_available = max(
        a_by_time[common[-1]]["available_at_ms"],
        b_by_time[common[-1]]["available_at_ms"],
    ) if common else None
    if latest_available is not None and observed - latest_available > age:
        return {**base, "status": "stale_latest_observation",
                "correlation": None, "beta": None,
                "sample_count": len(common),
                "timestamp_end_ms": common[-1] if common else None,
                "latest_observation_age_ms": observed - latest_available,
                "missing_join_count": len(set(a_by_time).symmetric_difference(b_by_time)),
                "asset_rejected": asset_rejected,
                "benchmark_rejected": benchmark_rejected}
    if len(common) < minimum:
        return {**base, "status": "insufficient_data", "correlation": None,
                "beta": None, "sample_count": len(common),
                "asset_rejected": asset_rejected,
                "benchmark_rejected": benchmark_rejected,
                "missing_join_count": len(set(a_by_time).symmetric_difference(b_by_time))}
    corr, beta = _pearson_beta(asset_values, benchmark_values)
    if corr is None:
        return {**base, "status": "unavailable_zero_variance",
                "correlation": None, "beta": None, "sample_count": len(common),
                "timestamp_start_ms": common[0], "timestamp_end_ms": common[-1]}

    rolling = {}
    for window in window_values:
        if len(common) < window:
            rolling[str(window)] = {"status": "insufficient_data",
                                    "sample_count": len(common), "pearson": None,
                                    "beta": None}
        else:
            local_asset, local_benchmark = asset_values[-window:], benchmark_values[-window:]
            local_corr, local_beta = _pearson_beta(local_asset, local_benchmark)
            rolling[str(window)] = {
                "status": "available" if local_corr is not None else "unavailable_zero_variance",
                "sample_count": window, "pearson": local_corr, "beta": local_beta,
                "timestamp_start_ms": common[-window], "timestamp_end_ms": common[-1],
            }
    missing = len(set(a_by_time).symmetric_difference(b_by_time))
    partial = (asset_rejected["malformed"] > 0 or asset_rejected["invalid"] > 0
               or asset_rejected["future"] > 0 or benchmark_rejected["malformed"] > 0
               or benchmark_rejected["invalid"] > 0 or benchmark_rejected["future"] > 0
               or missing > 0)
    return {
        **base, "status": "partial" if partial else "available",
        "correlation": corr, "beta": beta, "rolling": rolling,
        "sample_count": len(common), "timestamp_start_ms": common[0],
        "timestamp_end_ms": common[-1], "latest_observation_age_ms": observed - latest_available,
        "timeframe_ms": asset_tf,
        "quote_currency": asset_quote, "return_unit": asset_return_unit,
        "missing_join_count": missing,
        "asset_rejected": asset_rejected,
        "benchmark_rejected": benchmark_rejected,
        "method": "pearson_on_exact_timestamp_join",
        "score": None,
    }


def synthesize_market_regime(
    structure_evidence: dict,
    volatility_evidence: dict,
    breadth_evidence: dict,
    *,
    observed_at_ms: int,
    correlation_evidence: dict | None = None,
    max_evidence_age_ms: int = 86400000,
) -> dict:
    """Lesson 12: synthesize existing evidence without counting it a second time."""
    base = {"version": VERSION, "lesson": 12, "score": None,
            "is_aggregation_not_independent_signal": True}
    observed, age = _valid_age(observed_at_ms, max_evidence_age_ms)
    if (observed is None or not all(isinstance(x, dict) for x in
                                    (structure_evidence, volatility_evidence, breadth_evidence))):
        return {**base, "status": "invalid_request", "market_regime": "unknown"}

    structure_time = _time(structure_evidence.get("observation_time_ms"))
    volatility_quality = volatility_evidence.get("quality", {})
    volatility_time = (_time(volatility_quality.get("observed_at_ms"))
                       if isinstance(volatility_quality, dict) else None)
    breadth_time = _time(breadth_evidence.get("universe_timestamp_ms"))
    required = (structure_time, volatility_time, breadth_time)
    if any(item is None or item > observed or observed - item > age for item in required):
        return {**base, "status": "insufficient_or_stale_evidence",
                "market_regime": "unknown", "evidence_timestamps_ms": list(required)}

    structure_status = structure_evidence.get("status")
    volatility_status = volatility_evidence.get("status")
    breadth_status = breadth_evidence.get("status")
    structure = structure_evidence.get("structure")
    volatility = volatility_evidence.get("regime")
    if structure_status != "available" or structure_evidence.get("lookahead_safe") is not True:
        structure = "unknown"
    if volatility_status != "available" or volatility not in ("low", "normal", "high"):
        volatility = "unknown"
    if breadth_status != "available" or breadth_evidence.get("universe_complete") is not True:
        breadth_state = "unknown"
    else:
        advancers = _int(breadth_evidence.get("advancers"))
        decliners = _int(breadth_evidence.get("decliners"))
        breadth_state = ("positive" if advancers is not None and decliners is not None
                         and advancers > decliners else
                         ("negative" if advancers is not None and decliners is not None
                          and decliners > advancers else
                          ("balanced" if advancers is not None and decliners is not None
                           else "unknown")))
    if structure == "uptrend_structure" and breadth_state == "positive":
        coordination = "aligned_bullish"
    elif structure == "downtrend_structure" and breadth_state == "negative":
        coordination = "aligned_bearish"
    elif structure in ("uptrend_structure", "downtrend_structure") and breadth_state in ("positive", "negative"):
        coordination = "divergent"
    elif structure == "mixed_or_range" and breadth_state in ("positive", "negative"):
        coordination = "fragmented"
    else:
        coordination = "unknown"

    correlation_note = "not_supplied"
    if isinstance(correlation_evidence, dict):
        correlation_note = correlation_evidence.get("status", "invalid")
        # Correlation describes dependency and clustering risk; it cannot cast a directional vote.

    components = [structure_status == "available" and structure != "unknown",
                  volatility_status == "available" and volatility != "unknown",
                  breadth_status == "available" and breadth_state != "unknown"]
    usable = sum(components)
    status = "available" if usable == 3 else ("partial" if usable else "insufficient_data")
    return {
        **base, "status": status, "market_regime": coordination,
        "structure": structure, "volatility_regime": volatility,
        "breadth_state": breadth_state, "correlation_context_status": correlation_note,
        "component_coverage": {"available": usable, "required": 3},
        "evidence_timestamps_ms": list(required),
        "source_lessons": [5, 6, 10, 11],
        "source_lesson_ownership": {
            "structure": 5, "volatility": 6, "breadth": 10, "dependency": 11,
        },
        "duplicate_evidence_policy": "references_only_no_second_score_contribution",
        "score": None,
    }


def _prepare_liquidity_snapshots(
    snapshots: Any, *, observed_at_ms: int, max_age_ms: int,
    instrument_id: str, quote_currency: str, depth_levels: int,
) -> tuple[list[dict], dict]:
    rows, malformed = _rows(snapshots)
    rejected = {"malformed": malformed, "invalid": 0, "future": 0,
                "stale": 0, "identity_mismatch": 0, "unit_mismatch": 0}
    parsed = []
    previous = None
    for row in rows:
        stamp, available = _time(row.get("timestamp_ms")), _time(row.get("available_at_ms"))
        if stamp is None or available is None:
            rejected["invalid"] += 1
            continue
        if stamp > observed_at_ms or available > observed_at_ms:
            rejected["future"] += 1
            continue
        if available < stamp:
            rejected["invalid"] += 1
            continue
        if observed_at_ms - available > max_age_ms:
            rejected["stale"] += 1
            continue
        if row.get("instrument_id") != instrument_id:
            rejected["identity_mismatch"] += 1
            continue
        if row.get("quote_currency") != quote_currency:
            rejected["unit_mismatch"] += 1
            continue
        if _int(row.get("depth_levels")) != depth_levels:
            rejected["unit_mismatch"] += 1
            continue
        spread = _num(row.get("spread_bps"))
        bid = _num(row.get("bid_depth_quote"))
        ask = _num(row.get("ask_depth_quote"))
        if spread is None or bid is None or ask is None or spread <= 0 or bid <= 0 or ask <= 0:
            rejected["invalid"] += 1
            continue
        if previous is not None and stamp <= previous:
            return [], {**rejected, "ordering_error": True}
        parsed.append({
            "timestamp_ms": stamp, "available_at_ms": available,
            "spread_bps": spread, "bid_depth_quote": bid,
            "ask_depth_quote": ask, "total_depth_quote": bid + ask,
        })
        previous = stamp
    return parsed, rejected


def _flow_events(
    flows: Any, *, observed_at_ms: int, max_age_ms: int,
    instrument_id: str,
) -> tuple[list[dict], dict]:
    rows, malformed = _rows(flows)
    rejected = {"malformed": malformed, "invalid": 0, "future": 0, "stale": 0,
                "identity_mismatch": 0, "duplicate": 0, "conflicting_duplicate": 0,
                "missing_event_id": 0, "out_of_window": 0}
    parsed = []
    seen = {}
    conflicting = set()
    for row in rows:
        stamp, available = _time(row.get("timestamp_ms")), _time(row.get("available_at_ms"))
        if stamp is None or available is None:
            rejected["invalid"] += 1
            continue
        if stamp > observed_at_ms or available > observed_at_ms:
            rejected["future"] += 1
            continue
        if available < stamp:
            rejected["invalid"] += 1
            continue
        if observed_at_ms - available > max_age_ms:
            rejected["stale"] += 1
            continue
        if row.get("instrument_id") != instrument_id:
            rejected["identity_mismatch"] += 1
            continue
        direction = row.get("direction")
        amount = _num(row.get("amount"))
        unit, source = _unit(row.get("unit")), _unit(row.get("source"))
        if direction not in ("inflow", "outflow") or amount is None or amount <= 0 or unit is None or source is None:
            rejected["invalid"] += 1
            continue
        event_id = row.get("event_id")
        if event_id is None:
            rejected["missing_event_id"] += 1
        else:
            if not isinstance(event_id, (str, int)) or isinstance(event_id, bool) or not str(event_id).strip():
                rejected["invalid"] += 1
                continue
            key = str(event_id)
            fingerprint = (stamp, direction, amount, unit, source)
            if key in seen:
                if seen[key] == fingerprint:
                    rejected["duplicate"] += 1
                else:
                    conflicting.add(key)
                    rejected["conflicting_duplicate"] += 1
                continue
            seen[key] = fingerprint
        parsed.append({
            "event_id": str(event_id) if event_id is not None else None,
            "timestamp_ms": stamp, "direction": direction,
            "amount": amount, "unit": unit, "source": source,
        })
    if conflicting:
        parsed = [row for row in parsed if row["event_id"] not in conflicting]
    return parsed, rejected


def analyze_liquidity_stress_and_capital_flow(
    snapshots: Any,
    capital_flows: Any,
    *,
    observed_at_ms: int,
    instrument_id: str,
    quote_currency: str,
    depth_levels: int,
    stress_policy: dict,
    baseline_window: int = 20,
    min_baseline_samples: int = 5,
    persistence_count: int = 2,
    max_age_ms: int = 300000,
    flow_window_ms: int = 86400000,
) -> dict:
    """Lesson 13: comparable liquidity baselines and separately sourced capital flows."""
    base = {"version": VERSION, "lesson": 13, "score": None,
            "capital_flow_is_not_order_flow": True}
    observed, age = _valid_age(observed_at_ms, max_age_ms)
    window, minimum, persistence, levels = (
        _int(baseline_window), _int(min_baseline_samples),
        _int(persistence_count), _int(depth_levels))
    capital_window = _int(flow_window_ms)
    spread_min = _num(stress_policy.get("spread_ratio_min")) if isinstance(stress_policy, dict) else None
    depth_max = _num(stress_policy.get("depth_ratio_max")) if isinstance(stress_policy, dict) else None
    if (observed is None or not isinstance(instrument_id, str) or not instrument_id.strip()
            or not isinstance(quote_currency, str) or not quote_currency.strip()
            or levels is None or levels < 1 or window is None or window < 2
            or capital_window is None or capital_window <= 0
            or minimum is None or minimum < 2 or persistence is None or persistence < 1
            or spread_min is None or spread_min <= 1
            or depth_max is None or not 0 < depth_max < 1):
        return {**base, "status": "invalid_request", "liquidity_stress": None,
                "capital_flow": {"status": "not_evaluated"}}

    liquidity, rejected = _prepare_liquidity_snapshots(
        snapshots, observed_at_ms=observed, max_age_ms=age,
        instrument_id=instrument_id, quote_currency=quote_currency, depth_levels=levels)
    if rejected.get("ordering_error"):
        return {**base, "status": "invalid_data", "liquidity_stress": None,
                "reason": "liquidity_snapshot_timestamps_must_increase"}
    if rejected["malformed"] or any(value for key, value in rejected.items() if key != "malformed"):
        liquidity_status = "partial" if liquidity else "invalid_data"
    else:
        liquidity_status = "available"

    evaluations = []
    for index in range(minimum, len(liquidity)):
        prior = liquidity[max(0, index-window):index]
        if len(prior) < minimum:
            continue
        spread_base = _median([row["spread_bps"] for row in prior])
        depth_base = _median([row["total_depth_quote"] for row in prior])
        current = liquidity[index]
        spread_ratio = current["spread_bps"] / spread_base if spread_base and spread_base > 0 else None
        depth_ratio = current["total_depth_quote"] / depth_base if depth_base and depth_base > 0 else None
        stressed = (spread_ratio is not None and depth_ratio is not None
                    and spread_ratio >= spread_min and depth_ratio <= depth_max)
        evaluations.append({
            "timestamp_ms": current["timestamp_ms"],
            "spread_ratio": spread_ratio, "depth_ratio": depth_ratio,
            "stress_by_configured_rule": stressed,
        })
    stress_run = 0
    for item in reversed(evaluations):
        if item["stress_by_configured_rule"]:
            stress_run += 1
        else:
            break
    liquidity_out = None
    if evaluations:
        liquidity_out = {
            "status": liquidity_status, "latest": evaluations[-1],
            "persistence_observations": stress_run,
            "configured_persistence_required": persistence,
            "rule_result": ("stress_persistent_by_configured_rule"
                            if stress_run >= persistence else
                            ("stress_not_persistent" if not evaluations[-1]["stress_by_configured_rule"]
                             else "persistence_not_yet_met")),
            "baseline_window": window, "baseline_samples": min(len(liquidity)-1, window),
            "instrument_id": instrument_id, "quote_currency": quote_currency,
            "depth_levels": levels, "rejected": rejected,
        }
    else:
        liquidity_out = {"status": "insufficient_baseline",
                         "baseline_required": minimum, "accepted_snapshots": len(liquidity),
                         "rejected": rejected}

    flow_rows, flow_rejected = _flow_events(
        capital_flows, observed_at_ms=observed, max_age_ms=age, instrument_id=instrument_id)
    capital_window_start = observed - capital_window
    recent_flow_rows = []
    for row in flow_rows:
        if row["timestamp_ms"] <= capital_window_start:
            flow_rejected["out_of_window"] += 1
        else:
            recent_flow_rows.append(row)
    groups = {}
    for row in recent_flow_rows:
        key = (row["source"], row["unit"])
        groups.setdefault(key, {"inflows": [], "outflows": [], "event_count": 0})
        target = "inflows" if row["direction"] == "inflow" else "outflows"
        groups[key][target].append(row["amount"])
        groups[key]["event_count"] += 1
    flow_summary = []
    for (source, unit), group in sorted(groups.items()):
        inflow, outflow = _safe_sum(group["inflows"]), _safe_sum(group["outflows"])
        net = inflow - outflow if inflow is not None and outflow is not None else None
        flow_summary.append({
            "source": source, "unit": unit, "inflow": inflow,
            "outflow": outflow, "net_flow": net if net is None or math.isfinite(net) else None,
            "event_count": group["event_count"],
        })
    flow_status = ("insufficient_data" if not recent_flow_rows else
                   ("partial" if any(flow_rejected.values()) else "available"))
    flow_out = {"status": flow_status, "groups": flow_summary,
                "rejected": flow_rejected, "window_ms": capital_window,
                "window_start_ms": capital_window_start,
                "interpretation": "provider-defined transfer flow; not proof of market buying or selling"}

    overall = "available"
    if not evaluations and not flow_rows:
        overall = "insufficient_data"
    elif liquidity_out.get("status") != "available" or flow_status != "available":
        overall = "partial"
    return {
        **base, "status": overall, "liquidity_stress": liquidity_out,
        "capital_flow": flow_out,
        "stress_policy": {
            "spread_ratio_min": spread_min, "depth_ratio_max": depth_max,
            "persistence_count": persistence,
            "capital_flow_window_ms": capital_window,
            "thresholds_are_caller_configured_not_universal": True,
        },
        "real_capital_flow_authentication": False, "score": None,
    }


def _validate_ordered_series(
    value: Any, *, observed_at_ms: int, max_age_ms: int,
    instrument_id: str, value_key: str, unit_key: str,
    allow_zero: bool = False,
) -> tuple[list[dict], dict]:
    rows, malformed = _rows(value)
    rejected = {"malformed": malformed, "invalid": 0, "future": 0,
                "stale": 0, "identity_mismatch": 0, "unit_mismatch": 0}
    parsed = []
    previous = None
    for row in rows:
        stamp, available = _time(row.get("timestamp_ms")), _time(row.get("available_at_ms"))
        val, unit = _num(row.get(value_key)), _unit(row.get(unit_key))
        if stamp is None or available is None or val is None or unit is None:
            rejected["invalid"] += 1
            continue
        if available < stamp:
            rejected["invalid"] += 1
            continue
        if stamp > observed_at_ms or available > observed_at_ms:
            rejected["future"] += 1
            continue
        if row.get("instrument_id") != instrument_id:
            rejected["identity_mismatch"] += 1
            continue
        if (val < 0 if allow_zero else val <= 0):
            rejected["invalid"] += 1
            continue
        if previous is not None and stamp <= previous:
            return [], {**rejected, "ordering_error": True}
        parsed.append({"timestamp_ms": stamp, "available_at_ms": available,
                       "value": val, "unit": unit})
        previous = stamp
    if len({row["unit"] for row in parsed}) > 1:
        return [], {**rejected, "unit_change": True}
    return parsed, rejected


def _robust_z(value: float, baseline: list[float]) -> tuple[float | None, float | None, float | None]:
    median = _median(baseline)
    deviations = [abs(item - median) for item in baseline] if median is not None else []
    mad = _median(deviations)
    if median is None or mad is None or mad <= 0:
        return None, median, mad
    result = (value - median) / (1.4826 * mad)
    return (result if math.isfinite(result) else None), median, mad


def analyze_leverage_liquidation_cascade(
    liquidation_events: Any,
    open_interest: Any,
    liquidity_snapshots: Any,
    *,
    observed_at_ms: int,
    instrument_id: str,
    quote_currency: str,
    event_feed_quality: dict,
    cascade_policy: dict,
    window_ms: int = 300000,
    baseline_windows: int = 12,
    min_oi_drop_pct: float = 1.0,
    max_age_ms: int = 300000,
) -> dict:
    """Lesson 14: multi-source cascade hypothesis; never claim causal confirmation."""
    base = {"version": VERSION, "lesson": 14, "score": None,
            "causality_proven": False, "liquidation_burst_is_not_causality": True}
    observed, age = _valid_age(observed_at_ms, max_age_ms)
    window, baseline_count = _int(window_ms), _int(baseline_windows)
    oi_drop = _num(min_oi_drop_pct)
    z_threshold = _num(cascade_policy.get("liquidation_robust_z_min")) if isinstance(cascade_policy, dict) else None
    spread_min = _num(cascade_policy.get("spread_ratio_min")) if isinstance(cascade_policy, dict) else None
    depth_max = _num(cascade_policy.get("depth_ratio_max")) if isinstance(cascade_policy, dict) else None
    if (observed is None or not isinstance(instrument_id, str) or not instrument_id.strip()
            or not isinstance(quote_currency, str) or not quote_currency.strip()
            or window is None or window <= 0 or baseline_count is None or baseline_count < 5
            or oi_drop is None or oi_drop <= 0 or z_threshold is None or z_threshold <= 0
            or spread_min is None or spread_min <= 1
            or depth_max is None or not 0 < depth_max < 1):
        return {**base, "status": "invalid_request", "cascade_hypothesis": "unknown"}

    feed = event_feed_quality if isinstance(event_feed_quality, dict) else {}
    coverage_start = _time(feed.get("coverage_start_ms"))
    feed_available = _time(feed.get("available_at_ms"))
    feed_source = _unit(feed.get("source"))
    event_feed_complete = (
        feed.get("is_complete") is True and coverage_start is not None
        and coverage_start <= observed - window * (baseline_count + 1)
        and feed_available is not None and feed_available <= observed
        and feed_source is not None
    )
    events, malformed_event_rows = _rows(liquidation_events)
    event_rejected = {
        "malformed": malformed_event_rows, "invalid": 0, "future": 0,
        "instrument_mismatch": 0, "source_mismatch": 0,
        "duplicate": 0, "conflicting_duplicate": 0, "missing_event_id": 0,
    }
    valid_events = []
    seen = {}
    conflicts = set()
    for row in events:
        stamp, available = _time(row.get("timestamp_ms")), _time(row.get("available_at_ms"))
        notional = _num(row.get("notional"))
        unit = _unit(row.get("unit"))
        side = row.get("side", "unknown")
        source = _unit(row.get("source"))
        if (stamp is None or available is None or available < stamp
                or notional is None or notional <= 0 or unit != quote_currency
                or side not in ("long", "short", "unknown") or source is None):
            event_rejected["invalid"] += 1
            continue
        if stamp > observed or available > observed:
            event_rejected["future"] += 1
            continue
        if row.get("instrument_id") != instrument_id:
            event_rejected["instrument_mismatch"] += 1
            continue
        if source != feed_source:
            event_rejected["source_mismatch"] += 1
            continue
        event_id = row.get("event_id")
        if not isinstance(event_id, (str, int)) or isinstance(event_id, bool) or not str(event_id).strip():
            event_rejected["missing_event_id"] += 1
            continue
        key = str(event_id)
        fingerprint = (stamp, notional, unit, side, source)
        if key in seen:
            if seen[key] != fingerprint:
                conflicts.add(key)
                event_rejected["conflicting_duplicate"] += 1
            else:
                event_rejected["duplicate"] += 1
            continue
        seen[key] = fingerprint
        valid_events.append({
            "event_id": str(event_id) if event_id is not None else None,
            "timestamp_ms": stamp, "notional": notional,
            "side": side, "source": source,
        })
    if conflicts:
        valid_events = [row for row in valid_events if row["event_id"] not in conflicts]
    event_feed_complete = event_feed_complete and not any(
        event_rejected[key] for key in (
            "malformed", "invalid", "future", "instrument_mismatch",
            "source_mismatch", "conflicting_duplicate", "missing_event_id",
        )
    )

    event_window_start = observed - window
    baseline_values = [0.0] * baseline_count
    current_total = 0.0
    for row in valid_events:
        stamp = row["timestamp_ms"]
        if event_window_start < stamp <= observed:
            current_total += row["notional"]
        elif observed - window * (baseline_count + 1) < stamp <= event_window_start:
            index = int((event_window_start - stamp - 1) // window)
            if 0 <= index < baseline_count:
                baseline_values[baseline_count - 1 - index] += row["notional"]
    if not math.isfinite(current_total) or not all(math.isfinite(x) for x in baseline_values):
        current_total = None
    event_z = median_events = mad_events = None
    if event_feed_complete and current_total is not None:
        event_z, median_events, mad_events = _robust_z(current_total, baseline_values)

    oi_rows, oi_rejected = _validate_ordered_series(
        open_interest, observed_at_ms=observed, max_age_ms=age,
        instrument_id=instrument_id, value_key="value", unit_key="unit", allow_zero=True)
    oi_change_pct = None
    oi_window_start = observed - window * (baseline_count + 1)
    oi_rows = [row for row in oi_rows if row["timestamp_ms"] >= oi_window_start]
    if oi_rows and observed - oi_rows[-1]["available_at_ms"] > age:
        oi_rejected["stale"] += 1
        oi_rows = []
    if len(oi_rows) >= 2 and oi_rows[0]["unit"] == oi_rows[-1]["unit"] and oi_rows[0]["value"] > 0:
        delta = oi_rows[-1]["value"] - oi_rows[0]["value"]
        oi_change_pct = delta / oi_rows[0]["value"] * 100.0
        if not math.isfinite(oi_change_pct):
            oi_change_pct = None

    liq_rows, liq_rejected = _rows(liquidity_snapshots)
    valid_liquidity = []
    previous = None
    for row in liq_rows:
        stamp, available = _time(row.get("timestamp_ms")), _time(row.get("available_at_ms"))
        spread, depth = _num(row.get("spread_bps")), _num(row.get("depth_quote"))
        if (stamp is None or available is None or available < stamp
                or spread is None or depth is None or spread <= 0 or depth <= 0):
            continue
        if (stamp < oi_window_start or stamp > observed
                or available > observed or observed - available > age):
            continue
        if row.get("instrument_id") != instrument_id or row.get("quote_currency") != quote_currency:
            continue
        if previous is not None and stamp <= previous:
            valid_liquidity = []
            liq_rejected.append("ordering_error")
            break
        valid_liquidity.append({"timestamp_ms": stamp, "spread": spread, "depth": depth})
        previous = stamp
    spread_ratio = depth_ratio = None
    if len(valid_liquidity) >= 2 and valid_liquidity[-1]["timestamp_ms"] > event_window_start:
        baseline = valid_liquidity[:-1]
        spread_base = _median([row["spread"] for row in baseline])
        depth_base = _median([row["depth"] for row in baseline])
        if spread_base and depth_base and spread_base > 0 and depth_base > 0:
            spread_ratio = valid_liquidity[-1]["spread"] / spread_base
            depth_ratio = valid_liquidity[-1]["depth"] / depth_base
            if not math.isfinite(spread_ratio) or not math.isfinite(depth_ratio):
                spread_ratio = depth_ratio = None

    all_components = (
        event_feed_complete and event_z is not None
        and oi_change_pct is not None and spread_ratio is not None and depth_ratio is not None
    )
    if all_components:
        burst = event_z >= z_threshold
        oi_fell = oi_change_pct <= -oi_drop
        liquidity_stressed = spread_ratio >= spread_min and depth_ratio <= depth_max
        supported = burst and oi_fell and liquidity_stressed
        hypothesis = "rule_supported_cascade_hypothesis" if supported else "not_supported_by_configured_rule"
        status = "available"
    else:
        burst = oi_fell = liquidity_stressed = None
        supported, hypothesis, status = None, "unknown_insufficient_cross_source_evidence", "partial"
    return {
        **base, "status": status, "cascade_hypothesis": hypothesis,
        "rule_components": {
            "liquidation_burst": burst, "open_interest_decline": oi_fell,
            "liquidity_stress": liquidity_stressed,
        },
        "liquidation_window": {
            "current_notional": current_total, "unit": quote_currency,
            "robust_z": event_z, "baseline_median": median_events,
            "baseline_mad": mad_events, "baseline_windows": baseline_count,
            "window_ms": window, "feed_complete": event_feed_complete,
            "feed_source": feed_source, "valid_event_count": len(valid_events),
            "rejected": event_rejected,
            "conflicting_event_ids_excluded": len(conflicts),
        },
        "open_interest": {
            "change_pct": oi_change_pct, "unit": oi_rows[-1]["unit"] if oi_rows else None,
            "sample_count": len(oi_rows), "rejected": oi_rejected,
        },
        "liquidity": {
            "spread_ratio": spread_ratio, "depth_ratio": depth_ratio,
            "sample_count": len(valid_liquidity), "rejected": liq_rejected,
        },
        "policy": {
            "liquidation_robust_z_min": z_threshold,
            "oi_drop_pct_min": oi_drop, "spread_ratio_min": spread_min,
            "depth_ratio_max": depth_max,
            "caller_configured_not_universal": True,
        },
        "rule_supported": supported, "causality_proven": False, "score": None,
    }


def analyze_data_integrity(
    bars: Any,
    *,
    observed_at_ms: int,
    expected_interval_ms: int,
    close_time_semantics: str = "exclusive",
    target_interval_ms: int | None = None,
    source_id: str | None = None,
    instrument_id: str | None = None,
) -> dict:
    """Lesson 15: expose the existing OHLCV normalizer/resampler as quality evidence."""
    base = {"version": VERSION, "lesson": 15, "score": None,
            "synthetic_bars_created": False, "provider_authenticity_verified": False}
    observed, interval = _time(observed_at_ms), _int(expected_interval_ms)
    if observed is None or interval is None or interval <= 0:
        return {**base, "status": "invalid_request", "normalization": None}
    if close_time_semantics not in ("exclusive", "inclusive"):
        return {**base, "status": "invalid_request", "normalization": None}
    from .storm_genesis_foundation import normalize_ohlcv, resample_ohlcv

    normalized = normalize_ohlcv(
        bars, observed_at_ms=observed, expected_interval_ms=interval,
        require_closed=True, close_time_semantics=close_time_semantics,
    )
    resampled = None
    if target_interval_ms is not None:
        target = _int(target_interval_ms)
        if target is None or target <= interval or target % interval:
            resampled = {"status": "invalid_request", "bars": [],
                         "reason": "target_interval_must_be_multiple_of_base"}
        elif normalized.get("status") in ("available", "partial"):
            resampled = resample_ohlcv(
                normalized, base_interval_ms=interval, target_interval_ms=target)
    quality = normalized.get("quality", {})
    if not isinstance(quality, dict):
        quality = {}
    status = normalized.get("status", "invalid_data")
    resample_status = resampled.get("status") if isinstance(resampled, dict) else None
    return {
        **base, "status": status, "normalization": normalized,
        "resampling": resampled, "resampling_status": resample_status,
        "quality": quality,
        "source_id": _unit(source_id), "instrument_id": _unit(instrument_id),
        "provenance_status": "caller_declared_not_independently_authenticated",
        "time_contract": {
            "observed_at_ms": observed, "expected_interval_ms": interval,
            "close_time_semantics_input": close_time_semantics,
            "interval_spacing_verified": quality.get("interval_spacing_verified") is True,
            "require_closed": quality.get("require_closed") is True,
        },
        "coverage": {
            "input_count": quality.get("input_count"),
            "accepted_count": quality.get("accepted_count"),
            "rejected": quality.get("rejected"),
            "gap_count": quality.get("gap_count"),
            "no_synthetic_fill": quality.get("no_synthetic_fill") is True,
        },
        "evidence_gate": (
            "pass" if status == "available" and quality.get("interval_spacing_verified") is True
            else ("partial" if status == "partial" else "blocked")
        ),
        "score": None,
    }


def run_advanced(payload: dict) -> dict:
    """Run lessons 11-15 in an isolated sidecar; no trade decision is made."""
    if not isinstance(payload, dict):
        return {"version": VERSION, "status": "invalid_input", "score_1_to_10": None}
    observed = _time(payload.get("observed_at_ms"))
    if observed is None:
        return {"version": VERSION, "status": "invalid_request", "score_1_to_10": None}

    metadata = payload.get("correlation_metadata", {})
    correlation = analyze_market_correlation(
        payload.get("asset_returns"), payload.get("benchmark_returns"),
        observed_at_ms=observed,
        asset_metadata=metadata.get("asset", {}) if isinstance(metadata, dict) else {},
        benchmark_metadata=metadata.get("benchmark", {}) if isinstance(metadata, dict) else {},
        windows=payload.get("correlation_windows", (30, 90, 180)),
        min_samples=payload.get("correlation_min_samples", 20),
        max_age_ms=payload.get("correlation_max_age_ms", 86400000),
    )
    regime = synthesize_market_regime(
        payload.get("structure_evidence", {}),
        payload.get("volatility_evidence", {}),
        payload.get("breadth_evidence", {}),
        observed_at_ms=observed,
        correlation_evidence=correlation,
        max_evidence_age_ms=payload.get("max_evidence_age_ms", 86400000),
    )
    liquidity = analyze_liquidity_stress_and_capital_flow(
        payload.get("liquidity_snapshots"), payload.get("capital_flows"),
        observed_at_ms=observed,
        instrument_id=payload.get("instrument_id", ""),
        quote_currency=payload.get("quote_currency", ""),
        depth_levels=payload.get("depth_levels", 0),
        stress_policy=payload.get("liquidity_stress_policy", {}),
        baseline_window=payload.get("liquidity_baseline_window", 20),
        min_baseline_samples=payload.get("liquidity_min_baseline_samples", 5),
        persistence_count=payload.get("liquidity_persistence_count", 2),
        max_age_ms=payload.get("liquidity_max_age_ms", 300000),
        flow_window_ms=payload.get("capital_flow_window_ms", 86400000),
    )
    cascade = analyze_leverage_liquidation_cascade(
        payload.get("liquidation_events"), payload.get("open_interest"),
        payload.get("cascade_liquidity_snapshots"),
        observed_at_ms=observed, instrument_id=payload.get("instrument_id", ""),
        quote_currency=payload.get("quote_currency", ""),
        event_feed_quality=payload.get("liquidation_feed_quality", {}),
        cascade_policy=payload.get("cascade_policy", {}),
        window_ms=payload.get("cascade_window_ms", 300000),
        baseline_windows=payload.get("cascade_baseline_windows", 12),
        min_oi_drop_pct=payload.get("cascade_min_oi_drop_pct", 1.0),
        max_age_ms=payload.get("cascade_max_age_ms", 300000),
    )
    integrity = analyze_data_integrity(
        payload.get("bars"), observed_at_ms=observed,
        expected_interval_ms=payload.get("expected_interval_ms", 0),
        close_time_semantics=payload.get("close_time_semantics", "exclusive"),
        target_interval_ms=payload.get("target_interval_ms"),
        source_id=payload.get("source_id"), instrument_id=payload.get("instrument_id"),
    )
    return {
        "version": VERSION, "status": "shadow_only", "read_only": True,
        "real_orders_enabled": False, "radar_mutation": False,
        "candidate_membership_mutation": False, "candidate_order_mutation": False,
        "candidate_rank_mutation": False,
        "lessons": {
            "11": correlation, "12": regime, "13": liquidity,
            "14": cascade, "15": integrity,
        },
        "score_1_to_10": None, "verdict": "NOT_EVALUATED",
    }
