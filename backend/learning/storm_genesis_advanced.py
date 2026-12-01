"""Read-only implementations for Storm Genesis lessons 11-15.

The module produces auditable evidence only. It never creates a trade decision,
never changes Radar membership/order/rank, and never assigns a candidate score.
"""
from __future__ import annotations

import math
import statistics
from datetime import datetime, timezone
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
    """Lesson 12: point-in-time regime synthesis; never creates an independent vote."""
    base = {
        "version": VERSION,
        "lesson": 12,
        "score": None,
        "directional_vote": False,
        "is_aggregation_not_independent_signal": True,
    }
    observed, age = _valid_age(observed_at_ms, max_evidence_age_ms)
    if (observed is None
            or not all(isinstance(item, dict) for item in (
                structure_evidence, volatility_evidence, breadth_evidence
            ))):
        return {
            **base,
            "status": "invalid_request",
            "market_regime": "unknown",
            "reason_codes": ["INVALID_OBSERVATION_OR_EVIDENCE_INPUT"],
            "component_coverage": {"available": 0, "required": 3},
        }

    def _fresh_timestamp(timestamp_value: Any, available_value: Any = None) -> tuple[bool, str, int | None]:
        timestamp = _time(timestamp_value)
        if timestamp is None:
            return False, "missing_or_invalid_timestamp", None
        if timestamp > observed:
            return False, "future_timestamp", timestamp
        if observed - timestamp > age:
            return False, "stale_timestamp", timestamp
        if available_value is not None:
            available = _time(available_value)
            if available is None or available < timestamp:
                return False, "invalid_availability_timestamp", timestamp
            if available > observed:
                return False, "future_availability", timestamp
        return True, "fresh", timestamp

    # Lesson 5: only confirmed, interval-valid and look-ahead-safe structure.
    structure_time_ok, structure_time_reason, structure_time = _fresh_timestamp(
        structure_evidence.get("observation_time_ms"),
        structure_evidence.get("available_at_ms"),
    )
    structure_value = structure_evidence.get("structure")
    structure_valid = (
        structure_time_ok
        and structure_evidence.get("status") == "available"
        and structure_evidence.get("lookahead_safe") is True
        and structure_evidence.get("interval_integrity") is True
        and structure_value in (
            "uptrend_structure", "downtrend_structure", "mixed_or_range"
        )
    )
    if not structure_time_ok:
        structure_reason = structure_time_reason
    elif structure_evidence.get("status") != "available":
        structure_reason = "structure_source_not_available"
    elif structure_evidence.get("lookahead_safe") is not True:
        structure_reason = "structure_not_lookahead_safe"
    elif structure_evidence.get("interval_integrity") is not True:
        structure_reason = "structure_interval_integrity_unverified"
    elif structure_value not in (
        "uptrend_structure", "downtrend_structure", "mixed_or_range"
    ):
        structure_reason = "unsupported_or_insufficient_structure"
    else:
        structure_reason = "available"
    if not structure_valid:
        structure_value = "unknown"

    # Lesson 6: volatility is required context, but it casts no directional vote.
    volatility_quality = volatility_evidence.get("quality")
    if not isinstance(volatility_quality, dict):
        volatility_quality = {}
    volatility_time_ok, volatility_time_reason, volatility_time = _fresh_timestamp(
        volatility_quality.get("observed_at_ms"),
        volatility_quality.get("available_at_ms"),
    )
    volatility_value = volatility_evidence.get("regime")
    volatility_valid = (
        volatility_time_ok
        and volatility_evidence.get("status") == "available"
        and volatility_value in ("low", "normal", "high")
        and volatility_quality.get("timestamps_strictly_increasing") is True
        and volatility_quality.get("interval_spacing_verified") is True
    )
    if not volatility_time_ok:
        volatility_reason = volatility_time_reason
    elif volatility_evidence.get("status") != "available":
        volatility_reason = "volatility_source_not_available"
    elif volatility_value not in ("low", "normal", "high"):
        volatility_reason = "volatility_regime_unknown"
    elif (volatility_quality.get("timestamps_strictly_increasing") is not True
          or volatility_quality.get("interval_spacing_verified") is not True):
        volatility_reason = "volatility_time_integrity_unverified"
    else:
        volatility_reason = "available"
    if not volatility_valid:
        volatility_value = "unknown"

    # Lesson 10: breadth is usable only for a complete point-in-time universe.
    breadth_time_ok, breadth_time_reason, breadth_time = _fresh_timestamp(
        breadth_evidence.get("universe_timestamp_ms"),
        breadth_evidence.get("available_at_ms"),
    )
    advancers = _int(breadth_evidence.get("advancers"))
    decliners = _int(breadth_evidence.get("decliners"))
    unchanged = _int(breadth_evidence.get("unchanged"))
    asset_count = _int(breadth_evidence.get("asset_count"))
    counts_valid = (
        advancers is not None and advancers >= 0
        and decliners is not None and decliners >= 0
        and unchanged is not None and unchanged >= 0
        and asset_count is not None and asset_count >= 2
        and advancers + decliners + unchanged == asset_count
    )
    breadth_valid = (
        breadth_time_ok
        and breadth_evidence.get("status") == "available"
        and breadth_evidence.get("universe_complete") is True
        and breadth_evidence.get("universe_is_point_in_time") is True
        and counts_valid
    )
    if not breadth_time_ok:
        breadth_reason = breadth_time_reason
    elif breadth_evidence.get("status") != "available":
        breadth_reason = "breadth_source_not_available"
    elif (breadth_evidence.get("universe_complete") is not True
          or breadth_evidence.get("universe_is_point_in_time") is not True):
        breadth_reason = "breadth_universe_incomplete_or_not_point_in_time"
    elif not counts_valid:
        breadth_reason = "breadth_counts_invalid_or_inconsistent"
    else:
        breadth_reason = "available"

    breadth_state = "unknown"
    if breadth_valid:
        breadth_state = (
            "positive" if advancers > decliners else
            ("negative" if decliners > advancers else "balanced")
        )

    # Correlation (Lesson 11) is cluster/dependency context only. It can never
    # change direction, increase coverage, or create a second score contribution.
    if correlation_evidence is None:
        correlation_note = "not_supplied"
    elif isinstance(correlation_evidence, dict):
        raw_correlation_status = correlation_evidence.get("status")
        correlation_note = (
            raw_correlation_status
            if isinstance(raw_correlation_status, str) and raw_correlation_status
            else "invalid"
        )
    else:
        correlation_note = "invalid"

    components = {
        "structure": {
            "lesson": 5, "available": structure_valid,
            "reason": structure_reason, "timestamp_ms": structure_time,
        },
        "volatility": {
            "lesson": 6, "available": volatility_valid,
            "reason": volatility_reason, "timestamp_ms": volatility_time,
        },
        "breadth": {
            "lesson": 10, "available": breadth_valid,
            "reason": breadth_reason, "timestamp_ms": breadth_time,
        },
    }
    usable = sum(item["available"] for item in components.values())

    # Only independently owned Lesson 5 structure and Lesson 10 breadth
    # determine the alignment label. Lesson 6 supplies risk context, not bias.
    if structure_valid and breadth_valid:
        if structure_value == "uptrend_structure" and breadth_state == "positive":
            coordination = "aligned_bullish"
        elif structure_value == "downtrend_structure" and breadth_state == "negative":
            coordination = "aligned_bearish"
        elif structure_value in ("uptrend_structure", "downtrend_structure"):
            coordination = "divergent"
        elif structure_value == "mixed_or_range" and breadth_state in ("positive", "negative"):
            coordination = "fragmented"
        else:
            coordination = "unknown"
    else:
        coordination = "unknown"

    status = (
        "available" if usable == 3 else
        ("partial" if usable else
         ("insufficient_or_stale_evidence"
          if any(item["reason"] in (
              "missing_or_invalid_timestamp", "future_timestamp", "stale_timestamp",
              "invalid_availability_timestamp", "future_availability"
          ) for item in components.values())
          else "insufficient_data"))
    )
    reason_codes = [
        f"{name.upper()}_{item['reason'].upper()}"
        for name, item in components.items()
        if not item["available"]
    ]

    return {
        **base,
        "status": status,
        "market_regime": coordination,
        "structure": structure_value,
        "volatility_regime": volatility_value,
        "breadth_state": breadth_state,
        "correlation_context_status": correlation_note,
        "correlation_context_is_directional_vote": False,
        "correlation_context_score_contribution": None,
        "volatility_is_directional_vote": False,
        "component_statuses": components,
        "component_coverage": {"available": usable, "required": 3},
        "directional_classification_requires_lessons": [5, 10],
        "source_lessons": [5, 6, 10, 11],
        "source_lesson_ownership": {
            "structure": 5, "volatility": 6, "breadth": 10, "dependency_context": 11,
        },
        "duplicate_evidence_policy": "references_only_no_second_score_contribution",
        "evidence_timestamps_ms": {
            "structure": structure_time,
            "volatility": volatility_time,
            "breadth": breadth_time,
        },
        "reason_codes": reason_codes,
        "score": None,
    }

def _prepare_liquidity_snapshots(
    snapshots: Any, *, observed_at_ms: int, max_age_ms: int,
    instrument_id: str, quote_currency: str, depth_levels: int,
    max_gap_ms: int,
) -> tuple[list[dict], dict]:
    """Validate comparable L2/BBO snapshots and split discontinuous sequences."""
    rows, malformed = _rows(snapshots)
    rejected = {"malformed": malformed, "invalid": 0, "future": 0,
                "stale": 0, "identity_mismatch": 0, "unit_mismatch": 0,
                "sequence_gaps": 0}
    parsed, previous, previous_available, segment_id = [], None, None, 0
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
        bid, ask = _num(row.get("bid_depth_quote")), _num(row.get("ask_depth_quote"))
        if spread is None or bid is None or ask is None or spread <= 0 or bid <= 0 or ask <= 0:
            rejected["invalid"] += 1
            continue
        total_depth = bid + ask
        if not math.isfinite(total_depth) or total_depth <= 0:
            rejected["invalid"] += 1
            continue
        if previous is not None:
            if stamp <= previous or available < previous_available:
                return [], {**rejected, "ordering_error": True}
            if stamp - previous > max_gap_ms:
                segment_id += 1
                rejected["sequence_gaps"] += 1
        parsed.append({
            "timestamp_ms": stamp, "available_at_ms": available,
            "spread_bps": spread, "bid_depth_quote": bid,
            "ask_depth_quote": ask, "total_depth_quote": total_depth,
            "sequence_id": segment_id,
        })
        previous, previous_available = stamp, available
    return parsed, rejected


def _flow_events(
    flows: Any, *, observed_at_ms: int, max_age_ms: int,
    instrument_id: str,
) -> tuple[list[dict], dict]:
    """Validate transfer events; event identifiers are scoped to their provider."""
    rows, malformed = _rows(flows)
    rejected = {"malformed": malformed, "invalid": 0, "future": 0, "stale": 0,
                "identity_mismatch": 0, "duplicate": 0, "conflicting_duplicate": 0,
                "missing_event_id": 0, "out_of_window": 0}
    parsed, seen, conflicting = [], {}, set()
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
        direction, amount = row.get("direction"), _num(row.get("amount"))
        unit, source = _unit(row.get("unit")), _unit(row.get("source"))
        if direction not in ("inflow", "outflow") or amount is None or amount <= 0 or unit is None or source is None:
            rejected["invalid"] += 1
            continue
        event_id = row.get("event_id")
        if event_id is None:
            rejected["missing_event_id"] += 1
            normalized_event_id = None
        else:
            if not isinstance(event_id, (str, int)) or isinstance(event_id, bool) or not str(event_id).strip():
                rejected["invalid"] += 1
                continue
            normalized_event_id = str(event_id)
            key = (source, normalized_event_id)
            fingerprint = (stamp, direction, amount, unit)
            if key in seen:
                if seen[key] == fingerprint:
                    rejected["duplicate"] += 1
                else:
                    conflicting.add(key)
                    rejected["conflicting_duplicate"] += 1
                continue
            seen[key] = fingerprint
        parsed.append({
            "event_id": normalized_event_id, "timestamp_ms": stamp,
            "available_at_ms": available, "direction": direction,
            "amount": amount, "unit": unit, "source": source,
        })
    if conflicting:
        parsed = [row for row in parsed if (row["source"], row["event_id"]) not in conflicting]
    parsed.sort(key=lambda row: (row["timestamp_ms"], row["source"], row["event_id"] or ""))
    return parsed, rejected


def _bookdepth_timestamp_ms(value: Any) -> int | None:
    """Parse Binance bookDepth UTC timestamps; numeric inputs are milliseconds."""
    numeric = _int(value)
    if numeric is not None:
        return numeric if numeric > 0 else None
    if not isinstance(value, str) or not value.strip():
        return None
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        try:
            parsed = datetime.strptime(candidate, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    try:
        result = int(parsed.timestamp() * 1000)
    except (OverflowError, OSError, ValueError):
        return None
    return result if result > 0 else None


def analyze_binance_bookdepth_depth_stress(
    rows: Any, *, observed_at_ms: int, instrument_id: str,
    quote_currency: str, source_id: str, archive_available_at_ms: int,
    band_pct: float = 1.0, baseline_window: int = 120,
    min_baseline_samples: int = 30, persistence_count: int = 3,
    depth_ratio_max: float = 0.60, max_age_ms: int = 172800000,
    max_gap_ms: int = 60000,
) -> dict:
    """Replay Binance percentage-band depth; never fabricate best bid/ask spread."""
    base = {
        "version": VERSION, "lesson": 13, "score": None,
        "directional_vote": False, "independent_score_contribution": False,
        "spread_status": "not_present_in_binance_bookdepth_archive",
        "spread_bps": None, "combined_spread_depth_stress": "unknown",
    }
    observed, age = _valid_age(observed_at_ms, max_age_ms)
    available = _time(archive_available_at_ms)
    window, minimum = _int(baseline_window), _int(min_baseline_samples)
    persistence, gap_limit = _int(persistence_count), _int(max_gap_ms)
    band, depth_limit = _num(band_pct), _num(depth_ratio_max)
    if (observed is None or available is None or available > observed
            or not isinstance(instrument_id, str) or not instrument_id.strip()
            or not isinstance(quote_currency, str) or not quote_currency.strip()
            or not isinstance(source_id, str) or not source_id.strip()
            or window is None or window < 2 or minimum is None or minimum < 2
            or minimum > window or persistence is None or persistence < 1
            or gap_limit is None or gap_limit < 1 or band not in (0.2, 1.0, 2.0, 3.0, 4.0, 5.0)
            or depth_limit is None or not 0 < depth_limit < 1):
        return {**base, "status": "invalid_request", "depth_stress": {"status": "not_evaluated"}}

    source_rows, malformed = _rows(rows)
    rejected = {"malformed": malformed, "invalid": 0, "future": 0, "stale": 0,
                "missing_band_pair": 0, "duplicate_band": 0, "sequence_gaps": 0}
    all_timestamps, selected = set(), {}
    for row in source_rows:
        stamp = _bookdepth_timestamp_ms(row.get("timestamp"))
        if stamp is None:
            rejected["invalid"] += 1
            continue
        all_timestamps.add(stamp)
        if stamp > observed or available > observed:
            rejected["future"] += 1
            continue
        if available < stamp:
            rejected["invalid"] += 1
            continue
        if observed - stamp > age:
            rejected["stale"] += 1
            continue
        percentage = _num(row.get("percentage"))
        if percentage is None:
            rejected["invalid"] += 1
            continue
        if not (math.isclose(percentage, -band, abs_tol=1e-9)
                or math.isclose(percentage, band, abs_tol=1e-9)):
            continue
        depth, notional = _num(row.get("depth")), _num(row.get("notional"))
        if depth is None or notional is None or depth <= 0 or notional <= 0:
            rejected["invalid"] += 1
            continue
        side = "bid" if percentage < 0 else "ask"
        snapshot = selected.setdefault(stamp, {})
        if side in snapshot:
            rejected["duplicate_band"] += 1
            snapshot[side] = None
        else:
            snapshot[side] = {"depth": depth, "notional": notional}

    accepted, segment_id, previous_timestamp = [], 0, None
    for stamp in sorted(all_timestamps):
        sides = selected.get(stamp, {})
        if not isinstance(sides.get("bid"), dict) or not isinstance(sides.get("ask"), dict):
            rejected["missing_band_pair"] += 1
            if previous_timestamp is not None:
                segment_id += 1
            previous_timestamp = stamp
            continue
        if previous_timestamp is not None and stamp - previous_timestamp > gap_limit:
            segment_id += 1
            rejected["sequence_gaps"] += 1
        bid_notional, ask_notional = sides["bid"]["notional"], sides["ask"]["notional"]
        total_notional = bid_notional + ask_notional
        if not math.isfinite(total_notional) or total_notional <= 0:
            rejected["invalid"] += 1
            if previous_timestamp is not None:
                segment_id += 1
            previous_timestamp = stamp
            continue
        accepted.append({
            "timestamp_ms": stamp, "available_at_ms": available,
            "bid_depth_quote": bid_notional, "ask_depth_quote": ask_notional,
            "total_depth_quote": total_notional,
            "bid_depth_base": sides["bid"]["depth"], "ask_depth_base": sides["ask"]["depth"],
            "depth_imbalance": (bid_notional - ask_notional) / total_notional,
            "sequence_id": segment_id,
        })
        previous_timestamp = stamp

    evaluations, segment_start = [], 0
    for index, current in enumerate(accepted):
        if index == 0 or current["sequence_id"] != accepted[index-1]["sequence_id"]:
            segment_start = index
        prior = accepted[max(segment_start, index-window):index]
        if len(prior) < minimum:
            continue
        baseline = _median([item["total_depth_quote"] for item in prior])
        ratio = current["total_depth_quote"] / baseline if baseline is not None and baseline > 0 else None
        if ratio is None:
            continue
        if not math.isfinite(ratio) or ratio <= 0:
            # This snapshot cannot be represented as a safe relative depth
            # measurement. Exclude it and reset the prior-only baseline so a
            # numeric extreme cannot contaminate subsequent evaluations.
            rejected["invalid"] += 1
            segment_start = index + 1
            continue
        evaluations.append({
            "timestamp_ms": current["timestamp_ms"], "available_at_ms": current["available_at_ms"],
            "depth_ratio": ratio, "depth_stress_by_configured_rule": ratio <= depth_limit,
            "depth_imbalance": current["depth_imbalance"],
            "baseline_samples": len(prior), "sequence_id": current["sequence_id"],
        })

    # If the newest accepted snapshot belongs to a newer segment that has not
    # accumulated its own baseline, never present an older segment's evaluation
    # as the current market state.
    if evaluations and accepted and evaluations[-1]["timestamp_ms"] != accepted[-1]["timestamp_ms"]:
        evaluations = []

    stress_run = 0
    if evaluations:
        latest_sequence = evaluations[-1]["sequence_id"]
        for item in reversed(evaluations):
            if item["sequence_id"] != latest_sequence:
                break
            if item["depth_stress_by_configured_rule"]:
                stress_run += 1
            else:
                break
    quality_problem = any(rejected.values())
    if evaluations:
        stress_status, latest = ("partial" if quality_problem else "available"), evaluations[-1]
        rule_result = (
            "depth_stress_persistent_by_configured_rule" if stress_run >= persistence else
            ("depth_stress_not_persistent" if not latest["depth_stress_by_configured_rule"]
             else "depth_persistence_not_yet_met")
        )
    else:
        stress_status, latest, rule_result = (
            "partial" if quality_problem else
            ("insufficient_baseline" if accepted else "insufficient_data"),
            None, "unknown_insufficient_baseline"
        )
    return {
        **base, "status": stress_status, "instrument_id": instrument_id,
        "quote_currency": quote_currency, "source_id": source_id,
        "archive_available_at_ms": available, "band_pct": band,
        "band_semantics": "Binance percentage-band depth/notional; not raw L2 price levels",
        "depth_snapshot_count": len(accepted), "evaluation_count": len(evaluations),
        "latest": latest, "persistence_observations": stress_run,
        "configured_persistence_required": persistence, "depth_ratio_max": depth_limit,
        "baseline_window": window, "minimum_baseline_samples": minimum,
        "maximum_sequence_gap_ms": gap_limit, "sequence_gap_count": rejected["sequence_gaps"],
        "rejected": rejected, "rule_result": rule_result,
        "spread_status": "not_present_in_binance_bookdepth_archive",
        "spread_bps": None, "combined_spread_depth_stress": "unknown", "score": None,
    }



def analyze_liquidity_stress_and_capital_flow(
    snapshots: Any, capital_flows: Any, *, observed_at_ms: int,
    instrument_id: str, quote_currency: str, depth_levels: int,
    stress_policy: dict, baseline_window: int = 20,
    min_baseline_samples: int = 5, persistence_count: int = 2,
    max_age_ms: int = 300000, flow_window_ms: int = 86400000,
    flow_max_age_ms: int | None = None, max_snapshot_gap_ms: int | None = None,
) -> dict:
    """Lesson 13: prior-only liquidity stress and provider-scoped transfer flow."""
    base = {"version": VERSION, "lesson": 13, "score": None,
            "capital_flow_is_not_order_flow": True,
            "capital_flow_is_not_proof_of_market_buying_or_selling": True}
    observed, age = _valid_age(observed_at_ms, max_age_ms)
    window, minimum, persistence, levels = (
        _int(baseline_window), _int(min_baseline_samples),
        _int(persistence_count), _int(depth_levels))
    capital_window = _int(flow_window_ms)
    flow_age = _int(flow_max_age_ms) if flow_max_age_ms is not None else capital_window
    gap_limit = _int(max_snapshot_gap_ms) if max_snapshot_gap_ms is not None else age
    spread_min = _num(stress_policy.get("spread_ratio_min")) if isinstance(stress_policy, dict) else None
    depth_max = _num(stress_policy.get("depth_ratio_max")) if isinstance(stress_policy, dict) else None
    if (observed is None or not isinstance(instrument_id, str) or not instrument_id.strip()
            or not isinstance(quote_currency, str) or not quote_currency.strip()
            or levels is None or levels < 1 or window is None or window < 2
            or minimum is None or minimum < 2 or minimum > window
            or capital_window is None or capital_window <= 0
            or flow_age is None or flow_age < 0 or gap_limit is None or gap_limit < 1
            or persistence is None or persistence < 1
            or spread_min is None or spread_min <= 1
            or depth_max is None or not 0 < depth_max < 1):
        return {**base, "status": "invalid_request", "liquidity_stress": None,
                "capital_flow": {"status": "not_evaluated"}}

    liquidity, rejected = _prepare_liquidity_snapshots(
        snapshots, observed_at_ms=observed, max_age_ms=age,
        instrument_id=instrument_id, quote_currency=quote_currency,
        depth_levels=levels, max_gap_ms=gap_limit)
    if rejected.get("ordering_error"):
        return {**base, "status": "invalid_data", "liquidity_stress": None,
                "reason": "liquidity_snapshot_timestamps_or_availability_must_increase"}
    liquidity_quality_problem = any(rejected.values())

    evaluations, segment_start = [], 0
    for index, current in enumerate(liquidity):
        if index == 0 or current["sequence_id"] != liquidity[index-1]["sequence_id"]:
            segment_start = index
        prior = liquidity[max(segment_start, index-window):index]
        if len(prior) < minimum:
            continue
        spread_base = _median([row["spread_bps"] for row in prior])
        depth_base = _median([row["total_depth_quote"] for row in prior])
        spread_ratio = current["spread_bps"] / spread_base if spread_base is not None and spread_base > 0 else None
        depth_ratio = current["total_depth_quote"] / depth_base if depth_base is not None and depth_base > 0 else None
        # Finite inputs can still overflow or underflow during relative-ratio
        # calculation. Never let inf/0 masquerade as valid stress evidence.
        if ((spread_ratio is not None and
             (not math.isfinite(spread_ratio) or spread_ratio <= 0))
                or (depth_ratio is not None and
                    (not math.isfinite(depth_ratio) or depth_ratio <= 0))):
            rejected["invalid"] += 1
            liquidity_quality_problem = True
            # Do not publish a fabricated ratio or let the extreme snapshot
            # contaminate subsequent prior-only baselines.
            segment_start = index + 1
            continue
        spread_stressed = spread_ratio is not None and spread_ratio >= spread_min
        depth_stressed = depth_ratio is not None and depth_ratio <= depth_max
        stressed = spread_stressed and depth_stressed
        evaluations.append({
            "timestamp_ms": current["timestamp_ms"], "available_at_ms": current["available_at_ms"],
            "spread_ratio": spread_ratio, "depth_ratio": depth_ratio,
            "spread_stress_by_configured_rule": spread_stressed,
            "depth_stress_by_configured_rule": depth_stressed,
            "stress_by_configured_rule": stressed, "baseline_samples": len(prior),
            "sequence_id": current["sequence_id"],
        })

    # A prior segment's last evaluation is not a substitute for the current
    # snapshot when a new segment has not yet rebuilt its own baseline.
    if evaluations and liquidity and evaluations[-1]["timestamp_ms"] != liquidity[-1]["timestamp_ms"]:
        evaluations = []

    stress_run = 0
    if evaluations:
        latest_sequence = evaluations[-1]["sequence_id"]
        for item in reversed(evaluations):
            if item["sequence_id"] != latest_sequence:
                break
            if item["stress_by_configured_rule"]:
                stress_run += 1
            else:
                break
    if evaluations:
        latest = evaluations[-1]
        liquidity_out = {
            "status": "partial" if liquidity_quality_problem else "available",
            "latest": latest, "persistence_observations": stress_run,
            "configured_persistence_required": persistence,
            "rule_result": (
                "stress_persistent_by_configured_rule" if stress_run >= persistence else
                ("stress_not_persistent" if not latest["stress_by_configured_rule"]
                 else "persistence_not_yet_met")
            ),
            "baseline_window": window, "baseline_samples": latest["baseline_samples"],
            "instrument_id": instrument_id, "quote_currency": quote_currency,
            "depth_levels": levels, "rejected": rejected,
            "sequence_gap_count": rejected["sequence_gaps"],
            "latest_snapshot_timestamp_ms": latest["timestamp_ms"],
            "latest_available_at_ms": latest["available_at_ms"],
            "spread_stress_is_not_a_trade_signal": True,
        }
    else:
        liquidity_out = {
            "status": "partial" if liquidity_quality_problem else "insufficient_baseline",
            "baseline_required": minimum,
            "accepted_snapshots": len(liquidity), "rejected": rejected,
            "sequence_gap_count": rejected["sequence_gaps"],
        }

    flow_rows, flow_rejected = _flow_events(
        capital_flows, observed_at_ms=observed, max_age_ms=flow_age,
        instrument_id=instrument_id)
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
        groups.setdefault(key, {
            "inflows": [], "outflows": [], "event_count": 0,
            "timestamps_ms": [], "available_at_ms": [],
        })
        group = groups[key]
        group["inflows" if row["direction"] == "inflow" else "outflows"].append(row["amount"])
        group["event_count"] += 1
        group["timestamps_ms"].append(row["timestamp_ms"])
        group["available_at_ms"].append(row["available_at_ms"])

    flow_summary = []
    for (source, unit), group in sorted(groups.items()):
        inflow, outflow = _safe_sum(group["inflows"]), _safe_sum(group["outflows"])
        net = inflow - outflow if inflow is not None and outflow is not None else None
        flow_summary.append({
            "source": source, "unit": unit, "inflow": inflow, "outflow": outflow,
            "net_flow": net if net is None or math.isfinite(net) else None,
            "event_count": group["event_count"],
            "first_event_timestamp_ms": min(group["timestamps_ms"]),
            "latest_event_timestamp_ms": max(group["timestamps_ms"]),
            "latest_available_at_ms": max(group["available_at_ms"]),
        })

    flow_quality_problem = any(flow_rejected[key] for key in (
        "malformed", "invalid", "future", "stale", "identity_mismatch",
        "conflicting_duplicate", "missing_event_id",
    ))
    flow_status = (
        "partial" if (recent_flow_rows and flow_quality_problem)
        or flow_rejected["conflicting_duplicate"] > 0
        else ("available" if recent_flow_rows else "insufficient_data")
    )
    flow_out = {
        "status": flow_status, "groups": flow_summary,
        "rejected": flow_rejected, "window_ms": capital_window,
        "window_start_ms": capital_window_start, "max_event_age_ms": flow_age,
        "interpretation": "provider-defined transfer flow; not proof of market buying or selling",
        "deduplication_scope": "source_id_plus_event_id",
        "exact_duplicates_are_deduplicated_without_invalidating_otherwise_complete_flow": True,
    }

    overall = "available"
    if not evaluations and not recent_flow_rows:
        overall = (
            "partial" if flow_status == "partial"
            or liquidity_out.get("status") == "partial"
            else "insufficient_data"
        )
    elif liquidity_out.get("status") != "available" or flow_status != "available":
        overall = "partial"
    return {
        **base, "status": overall,
        "liquidity_stress": liquidity_out, "capital_flow": flow_out,
        "stress_policy": {
            "spread_ratio_min": spread_min, "depth_ratio_max": depth_max,
            "persistence_count": persistence, "capital_flow_window_ms": capital_window,
            "flow_max_age_ms": flow_age, "max_snapshot_gap_ms": gap_limit,
            "thresholds_are_caller_configured_not_universal": True,
            "baseline_uses_prior_snapshots_only": True,
            "sequence_gaps_reset_baseline_and_persistence": True,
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
    min_liquidity_baseline_samples: int = 3,
    min_liquidity_baseline_span_ms: int | None = None,
    max_liquidity_snapshot_gap_ms: int | None = None,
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
    min_liquidity_baseline = _int(min_liquidity_baseline_samples)
    min_liquidity_span = _int(
        window if min_liquidity_baseline_span_ms is None else min_liquidity_baseline_span_ms)
    liquidity_gap_limit = _int(
        age if max_liquidity_snapshot_gap_ms is None else max_liquidity_snapshot_gap_ms)
    if (observed is None or not isinstance(instrument_id, str) or not instrument_id.strip()
            or not isinstance(quote_currency, str) or not quote_currency.strip()
            or window is None or window <= 0 or baseline_count is None or baseline_count < 5
            or min_liquidity_baseline is None or min_liquidity_baseline < 3
            or min_liquidity_span is None or min_liquidity_span <= 0
            or liquidity_gap_limit is None or liquidity_gap_limit <= 0
            or oi_drop is None or oi_drop <= 0 or z_threshold is None or z_threshold <= 0
            or spread_min is None or spread_min <= 1
            or depth_max is None or not 0 < depth_max < 1):
        return {**base, "status": "invalid_request", "cascade_hypothesis": "unknown"}

    feed = event_feed_quality if isinstance(event_feed_quality, dict) else {}
    source_feed_is_sampled = feed.get("is_sampled") is True
    covers_all_market_liquidations = feed.get("covers_all_market_liquidations") is True
    coverage_start = _time(feed.get("coverage_start_ms"))
    coverage_end = _time(feed.get("coverage_end_ms"))
    feed_available = _time(feed.get("available_at_ms"))
    feed_source = _unit(feed.get("source"))
    feed_capture_complete = (
        feed.get("is_complete") is True and coverage_start is not None
        and coverage_start <= observed - window * (baseline_count + 1)
        and coverage_end is not None and coverage_end >= observed
        and feed_available is not None and feed_available <= observed
        and feed_source is not None
    )
    # A provider file can be completely captured while its exchange stream is
    # still sampled. A sampled feed that does not cover all market liquidations
    # must never be used to confirm a market-wide liquidation burst.
    market_census_complete = (
        covers_all_market_liquidations and not source_feed_is_sampled
    )
    event_feed_complete = feed_capture_complete and market_census_complete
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
        fingerprint = (stamp, available, notional, unit, side, source)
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

    liq_rows, malformed_liquidity_rows = _rows(liquidity_snapshots)
    liq_rejected = {
        "malformed": malformed_liquidity_rows, "invalid": 0, "future": 0,
        "stale_current": 0, "identity_mismatch": 0, "ordering_error": 0,
        "snapshot_gap": 0, "out_of_window": 0, "baseline_insufficient": 0,
    }
    valid_liquidity = []
    liquidity_integrity_ok = malformed_liquidity_rows == 0
    previous_stamp = previous_available = None
    for row in liq_rows:
        stamp, available = _time(row.get("timestamp_ms")), _time(row.get("available_at_ms"))
        spread, depth = _num(row.get("spread_bps")), _num(row.get("depth_quote"))
        if (stamp is None or available is None or available < stamp
                or spread is None or depth is None or spread <= 0 or depth <= 0):
            liq_rejected["invalid"] += 1
            liquidity_integrity_ok = False
            continue
        if stamp > observed or available > observed:
            liq_rejected["future"] += 1
            liquidity_integrity_ok = False
            continue
        if row.get("instrument_id") != instrument_id or row.get("quote_currency") != quote_currency:
            liq_rejected["identity_mismatch"] += 1
            liquidity_integrity_ok = False
            continue
        if stamp < oi_window_start:
            liq_rejected["out_of_window"] += 1
            continue
        if previous_stamp is not None:
            if stamp <= previous_stamp or available < previous_available:
                liq_rejected["ordering_error"] += 1
                liquidity_integrity_ok = False
                break
            if stamp - previous_stamp > liquidity_gap_limit:
                liq_rejected["snapshot_gap"] += 1
                liquidity_integrity_ok = False
        valid_liquidity.append({
            "timestamp_ms": stamp, "available_at_ms": available,
            "spread": spread, "depth": depth,
        })
        previous_stamp, previous_available = stamp, available

    spread_ratio = depth_ratio = None
    liquidity_baseline_sample_count = 0
    if liquidity_integrity_ok and valid_liquidity:
        # Keep the current event window out of its own liquidity baseline.
        # Only observations at or before event_window_start define the prior
        # regime; the latest observation strictly inside the current window
        # represents present spread/depth stress.
        baseline = [
            row for row in valid_liquidity
            if row["timestamp_ms"] <= event_window_start
        ]
        current_rows = [
            row for row in valid_liquidity
            if row["timestamp_ms"] > event_window_start
        ]
        liquidity_baseline_sample_count = len(baseline)
        if current_rows:
            current_liquidity = current_rows[-1]
            baseline_span = (
                baseline[-1]["timestamp_ms"] - baseline[0]["timestamp_ms"]
                if len(baseline) >= 2 else 0
            )
            current_is_fresh = observed - current_liquidity["available_at_ms"] <= age
            if not current_is_fresh:
                liq_rejected["stale_current"] += 1
            if (current_is_fresh
                    and len(baseline) >= min_liquidity_baseline
                    and baseline_span >= min_liquidity_span):
                spread_base = _median([row["spread"] for row in baseline])
                depth_base = _median([row["depth"] for row in baseline])
                if (spread_base is not None and depth_base is not None
                        and spread_base > 0 and depth_base > 0):
                    spread_ratio = current_liquidity["spread"] / spread_base
                    depth_ratio = current_liquidity["depth"] / depth_base
                    if (not math.isfinite(spread_ratio) or not math.isfinite(depth_ratio)
                            or spread_ratio <= 0 or depth_ratio <= 0):
                        liq_rejected["invalid"] += 1
                        liquidity_integrity_ok = False
                        spread_ratio = depth_ratio = None
            elif current_is_fresh:
                liq_rejected["baseline_insufficient"] += 1
        else:
            liq_rejected["baseline_insufficient"] += 1
    elif valid_liquidity and observed - valid_liquidity[-1]["available_at_ms"] > age:
        liq_rejected["stale_current"] += 1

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
            "archive_capture_complete": feed_capture_complete,
            "feed_capture_complete": event_feed_complete,
            "market_census_complete": market_census_complete,
            "source_feed_is_sampled": source_feed_is_sampled,
            "covers_all_market_liquidations": covers_all_market_liquidations,
            "rejected": event_rejected,
            "conflicting_event_ids_excluded": len(conflicts),
        },
        "open_interest": {
            "change_pct": oi_change_pct, "unit": oi_rows[-1]["unit"] if oi_rows else None,
            "sample_count": len(oi_rows), "rejected": oi_rejected,
        },
        "liquidity": {
            "spread_ratio": spread_ratio, "depth_ratio": depth_ratio,
            "sample_count": len(valid_liquidity),
            "baseline_sample_count": liquidity_baseline_sample_count,
            "baseline_min_span_ms": min_liquidity_span,
            "maximum_snapshot_gap_ms": liquidity_gap_limit,
            "integrity_ok": liquidity_integrity_ok,
            "rejected": liq_rejected,
        },
        "policy": {
            "liquidation_robust_z_min": z_threshold,
            "oi_drop_pct_min": oi_drop, "spread_ratio_min": spread_min,
            "depth_ratio_max": depth_max,
            "min_liquidity_baseline_samples": min_liquidity_baseline,
            "min_liquidity_baseline_span_ms": min_liquidity_span,
            "max_liquidity_snapshot_gap_ms": liquidity_gap_limit,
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
    available_at_ms: int | None = None,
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
    requested_resampling = target_interval_ms is not None
    resampled = None
    if requested_resampling:
        target = _int(target_interval_ms)
        if target is None or target <= interval or target % interval:
            resampled = {
                "status": "invalid_request", "bars": [],
                "reason": "target_interval_must_be_multiple_of_base",
            }
        elif normalized.get("status") in ("available", "partial"):
            resampled = resample_ohlcv(
                normalized, base_interval_ms=interval, target_interval_ms=target)
        else:
            resampled = {
                "status": "blocked_source_normalization_unusable", "bars": [],
                "reason": "source_normalization_not_usable",
                "source_status": normalized.get("status"),
            }
    quality = normalized.get("quality", {})
    if not isinstance(quality, dict):
        quality = {}
    status = normalized.get("status", "invalid_data")
    availability_value = _time(available_at_ms) if available_at_ms is not None else None
    availability_status = (
        "missing" if available_at_ms is None else
        ("invalid_or_future" if availability_value is None or availability_value > observed
         else "declared_point_in_time")
    )
    resample_status = (
        resampled.get("status") if isinstance(resampled, dict)
        else ("not_requested" if not requested_resampling else "not_run")
    )
    normalization_gate = (
        "pass" if status == "available"
        and quality.get("interval_spacing_verified") is True
        and quality.get("require_closed") is True
        and quality.get("no_synthetic_fill") is True
        else ("partial" if status == "partial" else "blocked")
    )
    if not requested_resampling:
        resampling_gate = "not_requested"
        evidence_gate = normalization_gate
    else:
        resampling_gate = (
            "pass" if resample_status == "available"
            else ("partial" if resample_status == "partial" else "blocked")
        )
        if normalization_gate == "blocked" or resampling_gate == "blocked":
            evidence_gate = "blocked"
        elif normalization_gate == "partial" or resampling_gate == "partial":
            evidence_gate = "partial"
        else:
            evidence_gate = "pass"
    # An explicitly supplied availability timestamp is a point-in-time claim.
    # If it is malformed or later than the decision cutoff, it cannot pass the
    # evidence gate even when OHLCV normalization itself is otherwise valid.
    if available_at_ms is not None and availability_status == "invalid_or_future":
        evidence_gate = "blocked"
    return {
        **base, "status": status, "normalization": normalized,
        "resampling": resampled, "resampling_status": resample_status,
        "normalization_gate": normalization_gate,
        "resampling_gate": resampling_gate,
        "resampling_requested": requested_resampling,
        "quality": quality,
        "source_id": _unit(source_id), "instrument_id": _unit(instrument_id),
        "observed_at_ms": observed,
        "available_at_ms": availability_value,
        "availability_metadata_status": availability_status,
        "provenance_status": "caller_declared_not_independently_authenticated",
        "time_contract": {
            "observed_at_ms": observed, "expected_interval_ms": interval,
            "close_time_semantics_input": close_time_semantics,
            "interval_spacing_verified": quality.get("interval_spacing_verified") is True,
            "require_closed": quality.get("require_closed") is True,
            "close_time_semantics_output": quality.get("close_time_semantics_output"),
        },
        "coverage": {
            "input_count": quality.get("input_count"),
            "accepted_count": quality.get("accepted_count"),
            "rejected": quality.get("rejected"),
            "gap_count": quality.get("gap_count"),
            "no_synthetic_fill": quality.get("no_synthetic_fill") is True,
        },
        "evidence_gate": evidence_gate,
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
    # Missing feeds are absence of evidence, not malformed records.
    # Keep explicit malformed supplied rows fail-closed, but normalize omitted
    # optional streams to empty sequences so the lesson reports insufficient_data.
    liquidity_snapshots = payload.get("liquidity_snapshots")
    if liquidity_snapshots is None:
        liquidity_snapshots = []
    capital_flows = payload.get("capital_flows")
    if capital_flows is None:
        capital_flows = []
    liquidity = analyze_liquidity_stress_and_capital_flow(
        liquidity_snapshots, capital_flows,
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
        flow_max_age_ms=payload.get("capital_flow_max_age_ms"),
        max_snapshot_gap_ms=payload.get("max_liquidity_snapshot_gap_ms"),
    )
    if payload.get("bookdepth_rows") is None:
        bookdepth = {
            "version": VERSION, "lesson": 13, "status": "not_supplied",
            "score": None, "spread_status": "not_present_in_binance_bookdepth_archive",
            "spread_bps": None, "combined_spread_depth_stress": "unknown",
            "directional_vote": False,
        }
    else:
        bookdepth = analyze_binance_bookdepth_depth_stress(
            payload.get("bookdepth_rows"), observed_at_ms=observed,
            instrument_id=payload.get("bookdepth_instrument_id", payload.get("instrument_id", "")),
            quote_currency=payload.get("bookdepth_quote_currency", payload.get("quote_currency", "")),
            source_id=payload.get("bookdepth_source_id", ""),
            archive_available_at_ms=payload.get("bookdepth_archive_available_at_ms"),
            band_pct=payload.get("bookdepth_band_pct", 1.0),
            baseline_window=payload.get("bookdepth_baseline_window", 120),
            min_baseline_samples=payload.get("bookdepth_min_baseline_samples", 30),
            persistence_count=payload.get("bookdepth_persistence_count", 3),
            depth_ratio_max=payload.get("bookdepth_depth_ratio_max", 0.60),
            max_age_ms=payload.get("bookdepth_max_age_ms", 172800000),
            max_gap_ms=payload.get("bookdepth_max_gap_ms", 60000),
        )
    liquidity = {**liquidity, "book_depth_archive": bookdepth}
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
        min_liquidity_baseline_samples=payload.get(
            "cascade_min_liquidity_baseline_samples", 3),
        min_liquidity_baseline_span_ms=payload.get(
            "cascade_min_liquidity_baseline_span_ms"),
        max_liquidity_snapshot_gap_ms=payload.get(
            "cascade_max_liquidity_snapshot_gap_ms"),
    )
    integrity = analyze_data_integrity(
        payload.get("bars"), observed_at_ms=observed,
        expected_interval_ms=payload.get("expected_interval_ms", 0),
        close_time_semantics=payload.get("close_time_semantics", "exclusive"),
        target_interval_ms=payload.get("target_interval_ms"),
        source_id=payload.get("source_id"), instrument_id=payload.get("instrument_id"),
        available_at_ms=payload.get("available_at_ms"),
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
