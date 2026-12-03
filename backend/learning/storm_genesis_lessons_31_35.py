"""Storm Genesis lessons 31-35: auction value, downside tails, peg integrity,
venue operational health, and domain-balanced evidence consensus.

Pure deterministic adapters. No network access, orders, Radar mutation, score,
or trade approval. Lesson 35 exposes an auditable evidence-alignment vote only.
"""
from __future__ import annotations

import math
from statistics import median
from typing import Any

from .storm_genesis_consensus import LESSON_DOMAINS

VERSION = "storm-genesis-lessons-31-35-v1"
OK = {"available", "ok"}


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        result = value
    elif isinstance(value, float) and math.isfinite(value) and value.is_integer():
        result = int(value)
    elif isinstance(value, str):
        try:
            result = int(value.strip(), 10)
        except (TypeError, ValueError, OverflowError):
            return None
    else:
        return None
    return result if result > 0 else None


def _nonnegative_int(value: Any) -> int | None:
    """Parse an integer policy limit where zero is a valid strict threshold."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value) if value >= 0 else None
    if isinstance(value, str):
        try:
            result = int(value.strip(), 10)
            return result if result >= 0 else None
        except (TypeError, ValueError, OverflowError):
            return None
    return None


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _base(lesson: int, status: str, now: int | None) -> dict:
    return {
        "version": VERSION, "lesson": lesson, "status": status,
        "score": None, "stance": "unknown", "observed_at_ms": now,
        "available_at_ms": None, "source_id": None, "source_ids": [],
        "evidence_ids": [], "event_ids": [], "read_only": True,
        "mode": "SHADOW_ONLY", "real_orders_enabled": False,
    }


def analyze_auction_value(
    bars: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """Lesson 31: closed-bar volume-weighted auction value relative to candidate side."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(bars, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(31, "invalid_request", now), "reason": "bars_policy_and_time_required"}
    source, instrument = _text(policy.get("source_id")), _text(policy.get("instrument_id"))
    interval, available = _int(policy.get("interval_ms")), _int(policy.get("available_at_ms"))
    max_age, minimum = _int(policy.get("max_age_ms")), _int(policy.get("min_bars"))
    side = policy.get("candidate_side")
    threshold = _num(policy.get("min_vwap_deviation_pct"))
    if (None in (source, instrument, interval, available, max_age, minimum, threshold)
            or available > now or threshold < 0 or side not in {"long", "short"}):
        return {**_base(31, "invalid_request", now),
                "reason": "explicit_identity_freshness_and_side_required"}

    valid, ids, seen, row_availability = [], [], set(), []
    for row in bars:
        if not isinstance(row, dict):
            return {**_base(31, "invalid_data", now), "reason": "bar_must_be_object"}
        ts = _int(row.get("open_time_ms"))
        end = _int(row.get("close_time_ms"))
        av = _int(row.get("available_at_ms"))
        o, h, low, close, volume = (_num(row.get(k)) for k in
                                    ("open", "high", "low", "close", "volume"))
        row_source_raw = row.get("source_id")
        row_instrument_raw = row.get("instrument_id")
        row_source = _text(row_source_raw)
        row_instrument = _text(row_instrument_raw)
        evidence_raw = row.get("evidence_id")
        evidence_id = _text(evidence_raw)

        if (None in (ts, end, av, o, h, low, close, volume)
                or end - ts != interval or end > now or av > now or av < end
                or ts in seen or min(o, h, low, close) <= 0 or volume < 0
                or h < max(o, close, low) or low > min(o, close, h)):
            return {**_base(31, "invalid_data", now),
                    "reason": "invalid_or_unclosed_ohlcv"}
        if row_source_raw is not None and row_source is None:
            return {**_base(31, "invalid_data", now),
                    "reason": "invalid_bar_source_identity"}
        if row_instrument_raw is not None and row_instrument is None:
            return {**_base(31, "invalid_data", now),
                    "reason": "invalid_bar_instrument_identity"}
        if row_source is not None and row_source != source:
            return {**_base(31, "invalid_data", now),
                    "reason": "bar_source_mismatch"}
        if row_instrument is not None and row_instrument != instrument:
            return {**_base(31, "invalid_data", now),
                    "reason": "bar_instrument_mismatch"}
        if evidence_raw is not None and evidence_id is None:
            return {**_base(31, "invalid_data", now),
                    "reason": "invalid_bar_evidence_id"}
        if valid and ts != valid[-1]["open_time_ms"] + interval:
            return {**_base(31, "partial", now), "reason": "bar_interval_gap"}

        seen.add(ts)
        typical = h / 3.0 + low / 3.0 + close / 3.0
        if not math.isfinite(typical) or typical <= 0:
            return {**_base(31, "invalid_data", now),
                    "reason": "non_finite_typical_price"}
        valid.append({
            "open_time_ms": ts, "close_time_ms": end,
            "available_at_ms": av, "typical": typical,
            "close": close, "volume": volume,
        })
        row_availability.append(av)
        ids.append(evidence_id or f"auction:{source}:{ts}")

    if len(ids) != len(set(ids)):
        return {**_base(31, "invalid_data", now),
                "reason": "duplicate_bar_evidence_id"}
    if available < max(row_availability, default=0):
        return {**_base(31, "invalid_data", now),
                "reason": "policy_availability_predates_bars"}
    if len(valid) < minimum or not valid or now-valid[-1]["close_time_ms"] > max_age:
        return {**_base(31, "insufficient_data", now),
                "reason": "bar_coverage_or_freshness_failed"}

    try:
        total_volume = math.fsum(x["volume"] for x in valid)
        weighted_prices = [x["typical"] * x["volume"] for x in valid]
        if not math.isfinite(total_volume) or any(not math.isfinite(x) for x in weighted_prices):
            raise OverflowError("non-finite volume-weighted price")
        if total_volume <= 0:
            return {**_base(31, "invalid_data", now), "reason": "zero_total_volume"}
        vwap = math.fsum(weighted_prices) / total_volume
        variance_terms = [x["volume"] * (x["typical"] - vwap) ** 2 for x in valid]
        if any(not math.isfinite(x) for x in variance_terms):
            raise OverflowError("non-finite volume-weighted variance")
        variance = math.fsum(variance_terms) / total_volume
        sigma = math.sqrt(max(0.0, variance))
        last = valid[-1]["close"]
        deviation = (last / vwap - 1.0) * 100.0
    except (OverflowError, ValueError, ZeroDivisionError):
        return {**_base(31, "invalid_data", now), "reason": "auction_statistic_overflow"}
    if (not all(math.isfinite(x) for x in (vwap, variance, sigma, last, deviation))
            or vwap <= 0):
        return {**_base(31, "invalid_data", now),
                "reason": "non_finite_auction_statistic"}

    aligned = deviation if side == "long" else -deviation
    stance = "supports" if aligned >= threshold and aligned > 0 else (
        "contradicts" if aligned <= -threshold and aligned < 0 else "neutral")
    return {
        **_base(31, "available", now),
        "stance": stance,
        "source_id": source,
        "source_ids": [source],
        "available_at_ms": available,
        "evidence_ids": sorted(ids),
        "instrument_id": instrument,
        "candidate_side": side,
        "bar_count": len(valid),
        "total_volume": total_volume,
        # The supplied bars may cover a day, month, or another explicit window.
        # Keep the legacy field for compatibility, but never imply an exchange
        # session boundary that the caller did not provide.
        "window_vwap": vwap,
        "window_volume_weighted_sigma": sigma,
        "aggregation_window_kind": "supplied_closed_bar_window",
        "aggregation_window_start_time_ms": valid[0]["open_time_ms"],
        "aggregation_window_end_time_ms": valid[-1]["close_time_ms"],
        "aggregation_window_duration_ms": (
            valid[-1]["close_time_ms"] - valid[0]["open_time_ms"]
        ),
        "vwap_semantics": "volume_weighted_typical_price_across_supplied_closed_bars",
        "session_vwap": vwap,
        "session_vwap_is_legacy_alias": True,
        "volume_weighted_sigma": sigma,
        "last_close": last,
        "vwap_deviation_pct": deviation,
        "side_aligned_deviation_pct": aligned,
        "method": "typical_price_volume_weighted_closed_bars",
        "no_forecast": True,
        "source_snapshot_cryptographically_authenticated": False,
        "row_identity_independently_verified": False,
    }

def analyze_downside_tail_risk(
    observations: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """Lesson 32: historical left-tail VaR/expected shortfall, not a forecast."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(observations, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(32, "invalid_request", now), "reason": "observations_policy_and_time_required"}
    source, instrument = _text(policy.get("source_id")), _text(policy.get("instrument_id"))
    available, max_age, minimum = (_int(policy.get(k)) for k in
                                    ("available_at_ms", "max_age_ms", "min_samples"))
    confidence = _num(policy.get("confidence_level"))
    limit = _num(policy.get("max_expected_shortfall_pct"))
    if (None in (source, instrument, available, max_age, minimum, confidence, limit)
            or available > now or not 0.5 < confidence < 1 or limit < 0):
        return {**_base(32, "invalid_request", now), "reason": "invalid_tail_risk_policy"}
    rows, ids, seen, row_availability = [], [], set(), []
    synthesized_evidence_ids = 0
    for row in observations:
        if not isinstance(row, dict):
            return {**_base(32, "invalid_data", now), "reason": "return_row_must_be_object"}
        ts = _int(row.get("close_time_ms"))
        av = _int(row.get("available_at_ms"))
        ret = _num(row.get("return_pct"))
        row_source_raw, row_instrument_raw = row.get("source_id"), row.get("instrument_id")
        row_source, row_instrument = _text(row_source_raw), _text(row_instrument_raw)
        evidence_raw, evidence_id = row.get("evidence_id"), _text(row.get("evidence_id"))
        if (ts is None or av is None or ret is None or ts > now or av > now
                or av < ts or ts in seen):
            return {**_base(32, "invalid_data", now), "reason": "invalid_or_duplicate_return"}
        if ret < -100.0:
            return {**_base(32, "invalid_data", now), "reason": "return_below_total_loss_floor"}
        if row_source_raw is not None and row_source is None:
            return {**_base(32, "invalid_data", now), "reason": "invalid_return_source_identity"}
        if row_instrument_raw is not None and row_instrument is None:
            return {**_base(32, "invalid_data", now), "reason": "invalid_return_instrument_identity"}
        if row_source is not None and row_source != source:
            return {**_base(32, "invalid_data", now), "reason": "return_source_mismatch"}
        if row_instrument is not None and row_instrument != instrument:
            return {**_base(32, "invalid_data", now), "reason": "return_instrument_mismatch"}
        if evidence_raw is not None and evidence_id is None:
            return {**_base(32, "invalid_data", now), "reason": "invalid_return_evidence_id"}
        seen.add(ts)
        rows.append((ts, ret))
        row_availability.append(av)
        if evidence_id is None:
            synthesized_evidence_ids += 1
            ids.append(f"tail:{source}:{instrument}:{ts}")
        else:
            ids.append(evidence_id)
    if len(ids) != len(set(ids)):
        return {**_base(32, "invalid_data", now), "reason": "duplicate_return_evidence_id"}
    rows.sort()
    if available < max(row_availability, default=0):
        return {**_base(32, "invalid_data", now), "reason": "policy_availability_predates_observations"}
    if len(rows) < minimum or now-rows[-1][0] > max_age:
        return {**_base(32, "insufficient_data", now), "reason": "tail_sample_or_freshness_failed"}
    returns = [x[1] for x in rows]
    tail_count = max(1, math.ceil((1.0-confidence)*len(returns)))
    ordered = sorted(returns)
    var = ordered[tail_count-1]
    tail = ordered[:tail_count]
    try:
        es = math.fsum(tail) / len(tail)
    except (OverflowError, ValueError):
        return {**_base(32, "invalid_data", now), "reason": "tail_statistic_overflow"}
    if not math.isfinite(es) or not math.isfinite(var):
        return {**_base(32, "invalid_data", now), "reason": "non_finite_tail_statistic"}
    stressed = abs(min(0.0, es)) > limit
    return {
        **_base(32, "available", now), "stance": "neutral",
        "source_id": source, "source_ids": [source], "available_at_ms": available,
        "evidence_ids": sorted(set(ids)), "instrument_id": instrument,
        "sample_count": len(returns), "confidence_level": confidence,
        "quantile_method": "empirical_nearest_rank_left_tail",
        "tail_fraction": 1.0 - confidence,
        "historical_var_pct": var, "historical_expected_shortfall_pct": es,
        "tail_observation_count": tail_count,
        "evidence_identity_mode": "mixed_explicit_and_derived" if synthesized_evidence_ids and synthesized_evidence_ids < len(ids) else ("derived_from_source_instrument_timestamp" if synthesized_evidence_ids else "explicit"),
        "derived_evidence_id_count": synthesized_evidence_ids,
        "max_expected_shortfall_pct": limit,
        "risk_state": "tail_loss_limit_exceeded" if stressed else "within_policy",
        "risk_limit_exceeded": stressed, "risk_context_only": True,
        "directional_vote": False,
        "historical_only": True, "forecast_generated": False,
    }


def analyze_stablecoin_peg_integrity(
    observations: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """Lesson 33: multi-source stablecoin peg deviation and dispersion integrity."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(observations, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(33, "invalid_request", now), "reason": "observations_policy_and_time_required"}
    asset, peg = _text(policy.get("asset_id")), _text(policy.get("peg_currency"))
    target, max_dev, max_disp = (_num(policy.get(k)) for k in
                                 ("target_price", "max_deviation_bps", "max_dispersion_bps"))
    available, max_age, min_sources, min_venues = (_int(policy.get(k)) for k in
        ("available_at_ms", "max_age_ms", "min_sources", "min_venues"))
    if (None in (asset, peg, target, max_dev, max_disp, available, max_age, min_sources, min_venues)
            or target <= 0 or min_sources < 2 or min_venues < 2 or available > now
            or max_dev < 0 or max_disp < 0):
        return {**_base(33, "invalid_request", now), "reason": "explicit_peg_identity_and_thresholds_required"}
    prices, sources, venues, ids, seen, row_availability = [], set(), set(), [], set(), []
    for row in observations:
        if not isinstance(row, dict):
            return {**_base(33, "invalid_data", now), "reason": "peg_row_must_be_object"}
        src, venue, row_asset, quote = (_text(row.get(k)) for k in
                                         ("source_id", "venue_id", "asset_id", "quote_currency"))
        ts, av, price = _int(row.get("snapshot_time_ms")), _int(row.get("available_at_ms")), _num(row.get("price"))
        key = (src, venue, ts)
        evidence_raw = row.get("evidence_id")
        evidence_id = _text(evidence_raw)
        if (None in (src, venue, row_asset, quote, ts, av, price) or row_asset != asset
                or quote != peg or price <= 0 or ts > now or av > now or av < ts or key in seen):
            return {**_base(33, "invalid_data", now), "reason": "invalid_or_duplicate_peg_observation"}
        if evidence_raw is not None and evidence_id is None:
            return {**_base(33, "invalid_data", now), "reason": "invalid_peg_evidence_id"}
        seen.add(key); sources.add(src); venues.add(venue); prices.append(price)
        row_availability.append(av)
        ids.append(evidence_id or f"peg:{src}:{venue}:{ts}")
    if len(ids) != len(set(ids)):
        return {**_base(33, "invalid_data", now), "reason": "duplicate_peg_evidence_id"}
    if available < max(row_availability, default=0):
        return {**_base(33, "invalid_data", now), "reason": "policy_availability_predates_observations"}
    if (len(sources) < min_sources or len(venues) < min_venues or not prices
            or now-min(x[2] for x in seen) > max_age):
        return {**_base(33, "partial", now), "reason": "peg_source_venue_or_freshness_coverage_failed"}
    center = float(median(prices))
    if not math.isfinite(center) or center <= 0:
        return {**_base(33, "invalid_data", now), "reason": "non_finite_peg_center"}
    deviation_bps = abs(center / target - 1.0) * 10000.0
    dispersion_bps = (max(prices) - min(prices)) / center * 10000.0
    if not math.isfinite(deviation_bps) or not math.isfinite(dispersion_bps):
        return {**_base(33, "invalid_data", now), "reason": "non_finite_peg_statistic"}
    stressed = deviation_bps > max_dev or dispersion_bps > max_disp
    return {
        **_base(33, "available", now), "stance": "neutral",
        "source_id": "multi_source_peg_observations", "source_ids": sorted(sources),
        "available_at_ms": available, "evidence_ids": sorted(set(ids)),
        "asset_id": asset, "peg_currency": peg, "target_price": target,
        "median_price": center, "deviation_bps": deviation_bps,
        "cross_source_dispersion_bps": dispersion_bps,
        "source_count": len(sources), "venue_count": len(venues),
        "peg_state": "depeg_or_dispersion_stress" if stressed else "within_policy",
        "max_deviation_bps": max_dev, "max_dispersion_bps": max_disp,
        "risk_context_only": True, "directional_vote": False,
        "distinct_source_id_count": len(sources),
        "source_independence": "not_verified",
        "independence_cryptographically_verified": False,
        "evidence_identity_mode": "mixed_explicit_and_derived" if any(
            row.get("evidence_id") is None for row in observations
        ) and any(row.get("evidence_id") is not None for row in observations) else (
            "derived" if all(row.get("evidence_id") is None for row in observations) else "explicit"
        ),
        "derived_evidence_id_count": sum(row.get("evidence_id") is None for row in observations),
    }


def analyze_venue_operational_health(
    observations: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """Lesson 34: venue heartbeat/sequence health, distinct from quote-price integrity."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(observations, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(34, "invalid_request", now), "reason": "observations_policy_and_time_required"}
    available, max_age, min_venues = (_int(policy.get(k)) for k in
                                      ("available_at_ms", "max_age_ms", "min_venues"))
    heartbeat_limit = _nonnegative_int(policy.get("max_heartbeat_age_ms"))
    gap_limit = _nonnegative_int(policy.get("max_sequence_gaps"))
    reject_limit = _nonnegative_int(policy.get("max_rejected_messages"))
    if (None in (available, max_age, min_venues, heartbeat_limit, gap_limit, reject_limit)
            or available > now or min_venues < 1):
        return {**_base(34, "invalid_request", now), "reason": "explicit_operational_limits_required"}
    rows, venues, ids, seen, row_availability = [], set(), [], set(), []
    for row in observations:
        if not isinstance(row, dict):
            return {**_base(34, "invalid_data", now), "reason": "venue_health_row_must_be_object"}
        venue, source = _text(row.get("venue_id")), _text(row.get("source_id"))
        heartbeat, av = _int(row.get("last_heartbeat_ms")), _int(row.get("available_at_ms"))
        gaps, rejected = row.get("sequence_gap_count"), row.get("rejected_message_count")
        evidence_raw = row.get("evidence_id")
        evidence_id = _text(evidence_raw)
        if (None in (venue, source, heartbeat, av) or isinstance(gaps, bool)
                or not isinstance(gaps, int) or gaps < 0 or isinstance(rejected, bool)
                or not isinstance(rejected, int) or rejected < 0
                or heartbeat > now or av > now or av < heartbeat or venue in seen):
            return {**_base(34, "invalid_data", now), "reason": "invalid_or_duplicate_venue_health"}
        if evidence_raw is not None and evidence_id is None:
            return {**_base(34, "invalid_data", now), "reason": "invalid_venue_health_evidence_id"}
        seen.add(venue); venues.add(venue); row_availability.append(av)
        rows.append({"venue_id": venue, "source_id": source,
                     "heartbeat_age_ms": now-heartbeat,
                     "sequence_gap_count": gaps, "rejected_message_count": rejected})
        ids.append(evidence_id or f"venue-health:{venue}:{heartbeat}")
    if len(ids) != len(set(ids)):
        return {**_base(34, "invalid_data", now), "reason": "duplicate_venue_health_evidence_id"}
    if available < max(row_availability, default=0):
        return {**_base(34, "invalid_data", now), "reason": "policy_availability_predates_observations"}
    if len(rows) < min_venues or any(x["heartbeat_age_ms"] > max_age for x in rows):
        return {**_base(34, "partial", now), "reason": "venue_health_coverage_or_staleness_failed"}
    degraded = [x["venue_id"] for x in rows if
                x["heartbeat_age_ms"] > heartbeat_limit or
                x["sequence_gap_count"] > gap_limit or
                x["rejected_message_count"] > reject_limit]
    sources = sorted({x["source_id"] for x in rows})
    return {
        **_base(34, "available", now), "stance": "neutral",
        "source_id": "venue_operational_health", "source_ids": sources,
        "available_at_ms": available, "evidence_ids": sorted(set(ids)),
        "venue_count": len(venues), "venue_health": rows,
        "degraded_venues": sorted(degraded),
        "operational_state": "degraded" if degraded else "healthy",
        "risk_context_only": True, "directional_vote": False,
        "evidence_identity_mode": "mixed_explicit_and_derived" if any(
            row.get("evidence_id") is None for row in observations
        ) and any(row.get("evidence_id") is not None for row in observations) else (
            "derived" if all(row.get("evidence_id") is None for row in observations) else "explicit"
        ),
        "derived_evidence_id_count": sum(row.get("evidence_id") is None for row in observations),
        "limits": {"max_heartbeat_age_ms": heartbeat_limit,
                   "max_sequence_gaps": gap_limit, "max_rejected_messages": reject_limit},
    }


def coordinate_lessons_1_to_34(
    lesson_results: Any, *, observed_at_ms: int, min_directional_domains: int = 3,
) -> dict:
    """Lesson 35: domain-balanced consensus vote; never a trading approval or score."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(lesson_results, dict):
        return {**_base(35, "invalid_request", now), "reason": "lesson_results_and_time_required"}
    if isinstance(min_directional_domains, bool) or not isinstance(min_directional_domains, int) or min_directional_domains < 1:
        return {**_base(35, "invalid_request", now), "reason": "invalid_minimum_domain_votes"}

    required = list(range(1, 35))
    statuses, missing, partial, invalid_time = {}, [], [], []
    domain_map = {k: v for k, v in LESSON_DOMAINS.items() if k not in {20}}
    domain_map.update({
        31: "auction_value", 32: "downside_tail_risk",
        33: "stablecoin_integrity", 34: "venue_operational_health",
    })
    # Lesson 25 and 30 are coordination/audit checkpoints, not directional domains.
    domain_map.pop(25, None)
    domain_map.pop(30, None)
    votes = {domain: {"supports": [], "contradicts": [], "neutral": [], "unknown": []}
             for domain in sorted(set(domain_map.values()))}
    evidence_owner, event_owner = {}, {}
    normalized = {}
    for lesson_id in required:
        raw = lesson_results.get(str(lesson_id), lesson_results.get(lesson_id))
        if not isinstance(raw, dict):
            missing.append(lesson_id); statuses[str(lesson_id)] = "missing"
            normalized[lesson_id] = {
                "status": "missing", "stance": "unknown", "time_ok": False,
                "source_ids": [], "observed_at_ms": None, "available_at_ms": None,
                "evidence_ids": [], "event_ids": [],
            }
            continue
        result = raw.get("result") if isinstance(raw.get("result"), dict) else raw
        outer_status, inner_status = raw.get("status"), result.get("status")
        status_conflict = (result is not raw and outer_status is not None
                           and inner_status is not None and outer_status != inner_status)
        status = ("invalid_data" if status_conflict else
                  inner_status if inner_status is not None else outer_status or "not_evaluated")
        if status not in {"available", "ok", "partial", "insufficient_data",
                          "insufficient_history", "unavailable", "invalid_data",
                          "invalid_input", "invalid_request", "not_evaluated"}:
            status = "invalid_status"
        stance = raw.get("stance", result.get("stance", "unknown"))
        if stance not in {"supports", "contradicts", "neutral", "unknown"}:
            stance = "unknown"
        raw_observed, result_observed = raw.get("observed_at_ms"), result.get("observed_at_ms")
        raw_available, result_available = raw.get("available_at_ms"), result.get("available_at_ms")
        time_conflict = ((result is not raw and raw_observed is not None and result_observed is not None
                          and raw_observed != result_observed)
                         or (result is not raw and raw_available is not None and result_available is not None
                             and raw_available != result_available))
        observed = _int(raw_observed if raw_observed is not None else result_observed)
        available = _int(raw_available if raw_available is not None else result_available)
        time_ok = (not status_conflict and not time_conflict and observed is not None
                   and available is not None and observed <= available <= now)
        if status in OK and not time_ok:
            invalid_time.append(lesson_id)
        if status not in OK:
            partial.append(lesson_id)
        statuses[str(lesson_id)] = status
        containers = (raw, result) if result is not raw else (raw,)
        source_ids, evidence_ids, event_ids = set(), set(), set()
        malformed_identity = False
        duplicate_identity = False
        for container in containers:
            source_id_raw = container.get("source_id")
            source_id = _text(source_id_raw)
            if source_id_raw is not None and source_id is None:
                malformed_identity = True
            if source_id:
                source_ids.add(source_id)
            for field, collected in (("source_ids", source_ids),
                                     ("evidence_ids", evidence_ids),
                                     ("event_ids", event_ids)):
                values = container.get(field, [])
                if not isinstance(values, (list, tuple)):
                    if field in container:
                        malformed_identity = True
                    continue
                cleaned = [_text(value) for value in values]
                if any(value is None for value in cleaned):
                    malformed_identity = True
                valid_values = [value for value in cleaned if value is not None]
                if len(valid_values) != len(set(valid_values)):
                    duplicate_identity = True
                collected.update(valid_values)
        if malformed_identity or duplicate_identity:
            status = "invalid_data"
            statuses[str(lesson_id)] = status
            partial.append(lesson_id)
        normalized[lesson_id] = {
            "status": status, "stance": stance, "time_ok": time_ok, "result": result,
            "source_ids": sorted(source_ids), "observed_at_ms": observed,
            "available_at_ms": available, "evidence_ids": sorted(evidence_ids),
            "event_ids": sorted(event_ids),
        }
        for field, owner in (("evidence_ids", evidence_owner), ("event_ids", event_owner)):
            values = []
            containers = (raw, result) if result is not raw else (raw,)
            for container in containers:
                current = container.get(field, [])
                if isinstance(current, (list, tuple)):
                    values.extend(current)
            for value in values:
                if isinstance(value, str) and value.strip():
                    owner.setdefault(value.strip(), []).append(lesson_id)
        domain = domain_map.get(lesson_id)
        if domain and status in OK and time_ok:
            votes[domain][stance if stance in votes[domain] else "unknown"].append(lesson_id)

    event_overlap = [{"id": key, "lessons": sorted(set(value))}
                     for key, value in sorted(event_owner.items()) if len(set(value)) > 1]
    evidence_overlap = [{"id": key, "lessons": sorted(set(value))}
                        for key, value in sorted(evidence_owner.items()) if len(set(value)) > 1]
    domain_votes = {}
    for domain, members in votes.items():
        supports, opposes = len(members["supports"]), len(members["contradicts"])
        if supports and opposes:
            vote = "mixed"
        elif supports > opposes:
            vote = "supports"
        elif opposes > supports:
            vote = "contradicts"
        else:
            vote = "abstain"
        domain_votes[domain] = {
            "vote": vote, "supports": members["supports"],
            "contradicts": members["contradicts"], "neutral": members["neutral"],
            "unknown": members["unknown"],
        }
    support_domains = [k for k, v in domain_votes.items() if v["vote"] == "supports"]
    oppose_domains = [k for k, v in domain_votes.items() if v["vote"] == "contradicts"]
    mixed_domains = [k for k, v in domain_votes.items() if v["vote"] == "mixed"]
    voting_domains = len(support_domains) + len(oppose_domains)
    # Diagnostic evidence alignment is computed from valid, time-checked domain
    # votes even when unrelated lessons are absent. It is never a final vote,
    # never a score, and never authorizes Radar/order effects.
    if mixed_domains or (support_domains and oppose_domains):
        provisional_evidence_vote = "MIXED"
    elif (len(support_domains) >= min_directional_domains
          and len(support_domains) > len(oppose_domains)):
        provisional_evidence_vote = "SUPPORTS_EVIDENCE"
    elif (len(oppose_domains) >= min_directional_domains
          and len(oppose_domains) > len(support_domains)):
        provisional_evidence_vote = "CONTRADICTS_EVIDENCE"
    else:
        provisional_evidence_vote = "INSUFFICIENT_EVIDENCE"
    provisional_vote_domains = sorted(support_domains + oppose_domains)
    if mixed_domains or (support_domains and oppose_domains):
        consensus_vote = "MIXED"
    elif len(support_domains) >= min_directional_domains and len(support_domains) > len(oppose_domains):
        consensus_vote = "SUPPORTS_EVIDENCE"
    elif len(oppose_domains) >= min_directional_domains and len(oppose_domains) > len(support_domains):
        consensus_vote = "CONTRADICTS_EVIDENCE"
    else:
        consensus_vote = "ABSTAIN"
    lesson30 = normalized.get(30, {}).get("result", {})
    lesson30_passed = (normalized.get(30, {}).get("status") in OK
                       and isinstance(lesson30, dict)
                       and lesson30.get("integration_gate") == "pass")
    lesson25_result = normalized.get(25, {}).get("result", {})
    lesson25_coverage = lesson25_result.get("coverage", {}) if isinstance(lesson25_result, dict) else {}
    lesson25_data_gate = lesson25_result.get("data_quality_gate", {}) if isinstance(lesson25_result, dict) else {}
    lesson25_walk_gate = lesson25_result.get("walk_forward_validation_gate", {}) if isinstance(lesson25_result, dict) else {}
    lesson25_candle_gate = lesson25_result.get("previous_day_candle_evidence", {}) if isinstance(lesson25_result, dict) else {}
    lesson25_learning_gate = lesson25_result.get("previous_day_learning_gate", {}) if isinstance(lesson25_result, dict) else {}
    lesson25_overlap = lesson25_result.get("cross_lesson_overlap", {}) if isinstance(lesson25_result, dict) else {}
    lesson25_conflicts = lesson25_result.get("conflicts", {}) if isinstance(lesson25_result, dict) else {}
    lesson25_passed = (
        normalized.get(25, {}).get("status") in OK
        and isinstance(lesson25_coverage, dict)
        and lesson25_coverage.get("required_lessons") == 28
        and lesson25_coverage.get("all_lessons_present") is True
        and lesson25_coverage.get("all_domains_covered") is True
        and not lesson25_coverage.get("missing_lessons")
        and not lesson25_coverage.get("partial_lessons")
        and not lesson25_coverage.get("time_unverified_lessons")
        and isinstance(lesson25_data_gate, dict) and lesson25_data_gate.get("lesson_15_passed") is True
        and isinstance(lesson25_walk_gate, dict) and lesson25_walk_gate.get("lesson_24_passed") is True
        and isinstance(lesson25_candle_gate, dict) and lesson25_candle_gate.get("both_components_usable") is True
        and isinstance(lesson25_learning_gate, dict) and lesson25_learning_gate.get("lesson_26_passed") is True
        and isinstance(lesson25_overlap, dict) and lesson25_overlap.get("deduplication_required") is False
        and isinstance(lesson25_conflicts, dict) and not lesson25_conflicts.get("domains_with_internal_conflict")
    )
    missing_source_identity = [
        lesson_id for lesson_id, item in normalized.items() if not item["source_ids"]
    ]
    missing_evidence_identity = [
        lesson_id for lesson_id, item in normalized.items() if not item["evidence_ids"]
    ]
    # A single lesson can fail multiple validation checks; report its ID once.
    partial = sorted(set(partial))
    complete = (not missing and not partial and not invalid_time
                and not missing_source_identity and not missing_evidence_identity)
    overlap = bool(event_overlap or evidence_overlap)
    inter_domain_conflict = bool(support_domains and oppose_domains)
    # Never expose a directional consensus while any upstream gate is incomplete.
    if not complete or not lesson25_passed or not lesson30_passed or overlap:
        consensus_vote = "ABSTAIN"
    vote_ready = (complete and lesson25_passed and lesson30_passed and not overlap
                  and voting_domains >= min_directional_domains
                  and not mixed_domains and not inter_domain_conflict)
    reasons = []
    if missing: reasons.append("LESSON_1_TO_34_MISSING")
    if partial: reasons.append("LESSON_1_TO_34_NOT_AVAILABLE")
    if invalid_time: reasons.append("LESSON_EVIDENCE_TIME_INVALID")
    if missing_source_identity: reasons.append("LESSON_SOURCE_IDENTITY_MISSING")
    if missing_evidence_identity: reasons.append("LESSON_EVIDENCE_IDENTITY_MISSING")
    if not lesson25_passed: reasons.append("LESSON_25_COORDINATOR_NOT_AVAILABLE")
    if not lesson30_passed: reasons.append("LESSON_30_AUDIT_NOT_PASSED")
    if overlap: reasons.append("CROSS_LESSON_EVIDENCE_DEDUP_REQUIRED")
    if mixed_domains: reasons.append("WITHIN_DOMAIN_VOTE_CONFLICT")
    if inter_domain_conflict: reasons.append("CROSS_DOMAIN_VOTE_CONFLICT")
    if voting_domains < min_directional_domains: reasons.append("INSUFFICIENT_DIRECTIONAL_DOMAIN_VOTES")
    return {
        **_base(35, "available" if complete else "partial", now),
        "source_id": "storm_genesis_lesson_35_coordinator",
        "source_ids": ["storm_genesis_lesson_35_coordinator"],
        "evidence_ids": ["lesson35:aggregate"],
        "role": "non_voting_final_domain_consensus_coordinator",
        "independent_vote": False, "required_lessons": 34,
        "available_lessons": sum(1 for x in statuses.values() if x in OK),
        "missing_lessons": missing, "partial_lessons": partial,
        "time_invalid_lessons": invalid_time,
        "domain_votes": domain_votes,
        "supporting_domains": support_domains,
        "contradicting_domains": oppose_domains,
        "mixed_domains": mixed_domains,
        "directional_domain_vote_count": voting_domains,
        "provisional_evidence_vote": (
            "ABSTAIN" if overlap else provisional_evidence_vote
        ),
        "provisional_vote_domains": [] if overlap else provisional_vote_domains,
        "provisional_vote_is_non_actionable": True,
        "consensus_vote": consensus_vote,
        "vote_ready": vote_ready,
        "previous_final_audit_passed": lesson30_passed,
        "lesson25_coordinator_present": lesson25_passed,
        "overlap_audit": {"event_overlaps": event_overlap,
                          "evidence_overlaps": evidence_overlap,
                          "deduplication_required": overlap},
        "provenance_by_lesson": {
            str(lesson_id): {
                "source_ids": item["source_ids"],
                "observed_at_ms": item["observed_at_ms"],
                "available_at_ms": item["available_at_ms"],
                "evidence_ids": item["evidence_ids"],
                "event_ids": item["event_ids"],
            }
            for lesson_id, item in normalized.items()
        },
        "lessons_without_source_identity": missing_source_identity,
        "lessons_without_evidence_identity": missing_evidence_identity,
        "reason_codes": reasons,
        "genesis_score": None, "verdict": "UNKNOWN", "badge": "neutral",
        "mode": "SHADOW_ONLY", "affects_radar_membership": False,
        "affects_radar_order": False, "affects_radar_rank": False,
        "real_orders_enabled": False,
    }


def run_lessons_31_to_35(payload: dict, *, observed_at_ms: int) -> dict:
    """Execute four evidence lessons and the final 1-34 domain-vote coordinator."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(payload, dict):
        return {"version": VERSION, "status": "invalid_request", "lessons": {},
                "genesis_score": None, "verdict": "UNKNOWN", "mode": "SHADOW_ONLY"}
    results = {
        "31": analyze_auction_value(payload.get("auction_bars"), observed_at_ms=now,
                                    policy=payload.get("auction_policy", {})),
        "32": analyze_downside_tail_risk(payload.get("tail_returns"), observed_at_ms=now,
                                         policy=payload.get("tail_policy", {})),
        "33": analyze_stablecoin_peg_integrity(payload.get("peg_observations"), observed_at_ms=now,
                                               policy=payload.get("peg_policy", {})),
        "34": analyze_venue_operational_health(payload.get("venue_health"), observed_at_ms=now,
                                               policy=payload.get("venue_health_policy", {})),
    }
    upstream = payload.get("lesson_results_1_to_30", {})
    combined = dict(upstream) if isinstance(upstream, dict) else {}
    for key, value in results.items():
        combined[key] = value
    results["35"] = coordinate_lessons_1_to_34(
        combined, observed_at_ms=now,
        min_directional_domains=payload.get("min_directional_domains", 3),
    )
    return {
        "version": VERSION, "status": "shadow_only", "mode": "SHADOW_ONLY",
        "read_only": True, "lessons": results,
        "consensus_vote": results["35"]["consensus_vote"],
        "vote_ready": results["35"]["vote_ready"],
        "genesis_score": None, "verdict": "UNKNOWN", "badge": "neutral",
        "affects_radar_membership": False, "affects_radar_order": False,
        "affects_radar_rank": False, "real_orders_enabled": False,
    }
