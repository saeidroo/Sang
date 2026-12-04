"""Storm Genesis lessons 36-40: funding, options surface, liquidity resilience,
spot-perpetual basis, and final 1-39 audit. All outputs are shadow-only evidence.
"""
from __future__ import annotations

import math
from statistics import median
from typing import Any

VERSION = "storm-genesis-lessons-36-40-v1"
OK = {"available", "ok"}


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer() and value > 0:
        return int(value)
    return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _string(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _base(lesson: int, status: str, now: int | None) -> dict:
    return {
        "version": VERSION, "lesson": lesson, "status": status,
        "score": None, "stance": "unknown", "observed_at_ms": now,
        "available_at_ms": None, "source_id": None, "source_ids": [],
        "evidence_ids": [], "event_ids": [], "read_only": True,
        "mode": "SHADOW_ONLY", "real_orders_enabled": False,
    }


def analyze_funding_pressure(observations: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """Lesson 36: side-aware perpetual funding carry pressure from independent venues."""
    now = _positive_int(observed_at_ms)
    if now is None or not isinstance(observations, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(36, "invalid_request", now), "reason": "observations_policy_and_time_required"}
    instrument = _string(policy.get("instrument_id"))
    side = policy.get("candidate_side")
    available = _positive_int(policy.get("available_at_ms"))
    max_age = _positive_int(policy.get("max_age_ms"))
    min_sources = _positive_int(policy.get("min_sources"))
    min_venues = _positive_int(policy.get("min_venues"))
    threshold = _number(policy.get("max_adverse_funding_pct"))
    if (None in (instrument, available, max_age, min_sources, min_venues, threshold)
            or side not in {"long", "short"} or available > now
            or min_sources < 2 or min_venues < 2 or threshold < 0):
        return {**_base(36, "invalid_request", now), "reason": "invalid_funding_policy"}
    rows, sources, venues, ids, seen, row_av, row_times = [], set(), set(), [], set(), [], []
    derived_ids = 0
    for row in observations:
        if not isinstance(row, dict):
            return {**_base(36, "invalid_data", now), "reason": "funding_row_must_be_object"}
        src, venue, inst = (_string(row.get(k)) for k in ("source_id", "venue_id", "instrument_id"))
        ts, av = (_positive_int(row.get(k)) for k in ("funding_time_ms", "available_at_ms"))
        # Funding rates may be negative; parse them as finite numbers, not timestamps.
        rate = _number(row.get("funding_rate_pct"))
        evidence_raw = row.get("evidence_id")
        evidence_id = _string(evidence_raw)
        key = (src, venue, ts)
        if (None in (src, venue, inst, ts, av, rate) or inst != instrument
                or ts > now or av > now or av < ts or key in seen):
            return {**_base(36, "invalid_data", now), "reason": "invalid_or_duplicate_funding_observation"}
        if evidence_raw is not None and evidence_id is None:
            return {**_base(36, "invalid_data", now), "reason": "invalid_funding_evidence_id"}
        seen.add(key); sources.add(src); venues.add(venue); row_av.append(av); row_times.append(ts)
        rows.append(rate)
        if evidence_id is None:
            derived_ids += 1
            evidence_id = f"funding:{src}:{venue}:{ts}"
        ids.append(evidence_id)
    if len(ids) != len(set(ids)):
        return {**_base(36, "invalid_data", now), "reason": "duplicate_funding_evidence_id"}
    if available < max(row_av, default=0):
        return {**_base(36, "invalid_data", now), "reason": "policy_availability_predates_observations"}
    if (len(sources) < min_sources or len(venues) < min_venues or not rows
            or not row_times or now-min(row_times) > max_age):
        return {**_base(36, "partial", now), "reason": "funding_coverage_or_freshness_failed"}
    rate = float(median(rows))
    adverse = rate if side == "long" else -rate
    if not math.isfinite(rate) or not math.isfinite(adverse):
        return {**_base(36, "invalid_data", now), "reason": "non_finite_funding_median"}
    stressed = adverse > threshold
    return {
        **_base(36, "available", now), "stance": "contradicts" if stressed else "neutral",
        "source_id": "multi_venue_funding", "source_ids": sorted(sources),
        "available_at_ms": available, "evidence_ids": sorted(set(ids)),
        "instrument_id": instrument, "candidate_side": side,
        "median_funding_rate_pct": rate, "side_adverse_funding_pct": adverse,
        "source_count": len(sources), "venue_count": len(venues),
        "source_independence": "not_verified",
        "evidence_identity_mode": "mixed_explicit_and_derived" if derived_ids and derived_ids < len(ids) else ("derived" if derived_ids else "explicit"),
        "derived_evidence_id_count": derived_ids,
        "funding_state": "adverse_carry_pressure" if stressed else "within_policy",
        "historical_observation_only": True, "no_forecast": True,
    }


def analyze_options_volatility_surface(observations: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """Lesson 37: matched, same-source 25-delta option surface; risk context only."""
    now = _positive_int(observed_at_ms)
    if now is None or not isinstance(observations, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(37, "invalid_request", now), "reason": "observations_policy_and_time_required"}
    instrument = _string(policy.get("instrument_id"))
    available = _positive_int(policy.get("available_at_ms"))
    max_age = _positive_int(policy.get("max_age_ms"))
    min_sources = _positive_int(policy.get("min_sources"))
    min_tenors = _positive_int(policy.get("min_tenors"))
    max_skew = _number(policy.get("max_abs_skew_pct"))
    max_inversion = _number(policy.get("max_front_back_inversion_pct"))
    max_delta_distance = _number(policy.get("max_25d_delta_distance", 0.05))
    max_snapshot_skew_raw = policy.get("max_snapshot_skew_ms", max_age)
    max_snapshot_skew = (max_snapshot_skew_raw if isinstance(max_snapshot_skew_raw, int)
                         and not isinstance(max_snapshot_skew_raw, bool) and max_snapshot_skew_raw >= 0 else None)
    max_iv = _number(policy.get("max_implied_vol_pct", 1000.0))
    if (None in (instrument, available, max_age, min_sources, min_tenors, max_skew,
                 max_inversion, max_delta_distance, max_snapshot_skew, max_iv)
            or available > now or min_sources < 2 or min_tenors < 2
            or max_skew < 0 or max_inversion < 0
            or not 0 <= max_delta_distance <= 0.25 or max_iv <= 0):
        return {**_base(37, "invalid_request", now), "reason": "invalid_options_surface_policy"}

    grouped, ids_seen, row_av = {}, set(), []
    contracts_seen = set()
    for row in observations:
        if not isinstance(row, dict):
            return {**_base(37, "invalid_data", now), "reason": "option_row_must_be_object"}
        src, inst, typ, contract_id = (_string(row.get(k)) for k in
                                       ("source_id", "instrument_id", "option_type", "contract_id"))
        unit = _string(row.get("implied_vol_unit"))
        ts, av, expiry = (_positive_int(row.get(k)) for k in
                          ("snapshot_time_ms", "available_at_ms", "expiry_time_ms"))
        delta, iv = _number(row.get("delta")), _number(row.get("implied_vol_pct"))
        if (None in (src, inst, typ, contract_id, ts, av, expiry, delta, iv)
                or inst != instrument or typ not in {"call", "put"}
                or unit is None or unit.lower() != "percent"
                or ts > now or av > now or av < ts or expiry <= now
                or iv <= 0 or iv > max_iv or not 0 < abs(delta) < 1):
            return {**_base(37, "invalid_data", now), "reason": "invalid_option_observation_or_iv_unit"}
        if (typ == "call" and delta < 0) or (typ == "put" and delta > 0):
            return {**_base(37, "invalid_data", now), "reason": "option_delta_sign_mismatch"}
        contract_key = (src, contract_id)
        if contract_key in contracts_seen:
            return {**_base(37, "invalid_data", now), "reason": "duplicate_option_contract"}
        contracts_seen.add(contract_key)
        evidence_raw = row.get("evidence_id")
        evidence_id = _string(evidence_raw)
        if evidence_raw is not None and evidence_id is None:
            return {**_base(37, "invalid_data", now), "reason": "invalid_options_evidence_id"}
        derived = evidence_id is None
        if derived:
            evidence_id = f"option:{src}:{contract_id}:{ts}"
        if evidence_id in ids_seen:
            return {**_base(37, "invalid_data", now), "reason": "duplicate_options_evidence_id"}
        ids_seen.add(evidence_id)
        row_av.append(av)
        grouped.setdefault(expiry, {}).setdefault(src, {"call": [], "put": []})[typ].append({
            "abs_delta": abs(delta), "iv": iv, "source_id": src,
            "snapshot_time_ms": ts, "contract_id": contract_id,
            "evidence_id": evidence_id, "derived_evidence_id": derived,
        })

    if available < max(row_av, default=0):
        return {**_base(37, "invalid_data", now), "reason": "policy_availability_predates_observations"}

    tenors, contributing_sources, used_ids, used_times = [], set(), [], []
    derived_used = 0
    excluded_pairs = []
    for expiry, source_groups in sorted(grouped.items()):
        source_pairs = []
        for src, sides in sorted(source_groups.items()):
            if not sides["call"] or not sides["put"]:
                continue
            call_row = min(sides["call"], key=lambda x: abs(x["abs_delta"] - 0.25))
            put_row = min(sides["put"], key=lambda x: abs(x["abs_delta"] - 0.25))
            if (abs(call_row["abs_delta"] - 0.25) > max_delta_distance
                    or abs(put_row["abs_delta"] - 0.25) > max_delta_distance):
                excluded_pairs.append({"expiry_time_ms": expiry, "source_id": src,
                                       "reason": "25d_delta_out_of_policy"})
                continue
            if abs(call_row["snapshot_time_ms"] - put_row["snapshot_time_ms"]) > max_snapshot_skew:
                excluded_pairs.append({"expiry_time_ms": expiry, "source_id": src,
                                       "reason": "option_pair_snapshot_skew_exceeded"})
                continue
            source_pairs.append({
                "source_id": src, "call_iv_pct": call_row["iv"],
                "put_iv_pct": put_row["iv"],
                "put_call_skew_pct": put_row["iv"] - call_row["iv"],
                "call_contract_id": call_row["contract_id"],
                "put_contract_id": put_row["contract_id"],
                "call_delta_abs": call_row["abs_delta"],
                "put_delta_abs": put_row["abs_delta"],
                "call_snapshot_time_ms": call_row["snapshot_time_ms"],
                "put_snapshot_time_ms": put_row["snapshot_time_ms"],
                "call_evidence_id": call_row["evidence_id"],
                "put_evidence_id": put_row["evidence_id"],
                "call_derived_evidence_id": call_row["derived_evidence_id"],
                "put_derived_evidence_id": put_row["derived_evidence_id"],
            })
        if len(source_pairs) < min_sources:
            continue
        tenor_call = float(median([x["call_iv_pct"] for x in source_pairs]))
        tenor_put = float(median([x["put_iv_pct"] for x in source_pairs]))
        tenor_skew = float(median([x["put_call_skew_pct"] for x in source_pairs]))
        if not all(math.isfinite(x) for x in (tenor_call, tenor_put, tenor_skew)):
            return {**_base(37, "invalid_data", now), "reason": "non_finite_options_surface_statistic"}
        tenors.append({
            "expiry_time_ms": expiry, "call_25d_iv_pct": tenor_call,
            "put_25d_iv_pct": tenor_put, "put_call_skew_pct": tenor_skew,
            "source_ids": sorted(x["source_id"] for x in source_pairs),
            "source_pair_count": len(source_pairs), "source_pairs": source_pairs,
        })
        for pair in source_pairs:
            contributing_sources.add(pair["source_id"])
            used_ids.extend((pair["call_evidence_id"], pair["put_evidence_id"]))
            used_times.extend((pair["call_snapshot_time_ms"], pair["put_snapshot_time_ms"]))
            derived_used += int(pair["call_derived_evidence_id"]) + int(pair["put_derived_evidence_id"])

    if (len(contributing_sources) < min_sources or len(tenors) < min_tenors
            or not used_times or now - min(used_times) > max_age):
        return {
            **_base(37, "partial", now),
            "reason": "options_surface_coverage_or_freshness_failed",
            "qualified_tenor_count": len(tenors),
            "contributing_source_count": len(contributing_sources),
            "excluded_source_pairs": excluded_pairs,
        }

    skew = float(median([x["put_call_skew_pct"] for x in tenors]))
    inversion = tenors[0]["call_25d_iv_pct"] - tenors[-1]["call_25d_iv_pct"]
    if not math.isfinite(skew) or not math.isfinite(inversion):
        return {**_base(37, "invalid_data", now), "reason": "non_finite_options_surface_statistic"}
    stressed = abs(skew) > max_skew or inversion > max_inversion
    return {
        **_base(37, "available", now), "stance": "neutral",
        "source_id": "multi_source_options_surface", "source_ids": sorted(contributing_sources),
        "available_at_ms": available, "evidence_ids": sorted(set(used_ids)),
        "instrument_id": instrument, "tenor_count": len(tenors), "tenors": tenors,
        "median_put_call_skew_pct": skew, "front_back_call_iv_inversion_pct": inversion,
        "evidence_identity_mode": "derived" if derived_used == len(used_ids) else
            "mixed_explicit_and_derived" if derived_used else "explicit",
        "derived_evidence_id_count": derived_used, "source_independence": "not_verified",
        "max_25d_delta_distance": max_delta_distance,
        "max_snapshot_skew_ms": max_snapshot_skew,
        "max_implied_vol_pct": max_iv,
        "freshness_basis": "oldest_contributing_option_snapshot",
        "excluded_source_pairs": excluded_pairs,
        "options_state": "surface_stress" if stressed else "within_policy",
        "risk_context_only": True, "directional_vote": False,
        "no_directional_price_forecast": True,
    }

def analyze_liquidity_resilience(observations: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """Lesson 38: depth resilience measured at a fixed post-shock observation horizon."""
    now = _positive_int(observed_at_ms)
    if now is None or not isinstance(observations, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(38, "invalid_request", now), "reason": "observations_policy_and_time_required"}
    instrument = _string(policy.get("instrument_id"))
    metric_id = _string(policy.get("depth_metric_id"))
    available = _positive_int(policy.get("available_at_ms"))
    max_age = _positive_int(policy.get("max_age_ms"))
    minimum = _positive_int(policy.get("min_shocks"))
    min_recovery = _number(policy.get("min_recovery_ratio"))
    target_delay = _positive_int(policy.get("target_post_shock_delay_ms"))
    delay_tolerance_raw = policy.get("post_shock_delay_tolerance_ms", 0)
    delay_tolerance = (delay_tolerance_raw if isinstance(delay_tolerance_raw, int)
                       and not isinstance(delay_tolerance_raw, bool) and delay_tolerance_raw >= 0 else None)
    max_pre_shock_gap = _positive_int(policy.get("max_pre_shock_gap_ms", max_age))
    if (None in (instrument, metric_id, available, max_age, minimum, min_recovery,
                 target_delay, delay_tolerance, max_pre_shock_gap)
            or available > now or min_recovery < 0):
        return {**_base(38, "invalid_request", now), "reason": "invalid_resilience_policy"}

    event_rows, sources, ids, event_ids = {}, set(), [], set()
    seen_pairs, seen_ids, row_av, input_times = set(), set(), [], []
    derived_count = 0
    observation_count = 0
    for row in observations:
        if not isinstance(row, dict):
            return {**_base(38, "invalid_data", now), "reason": "shock_row_must_be_object"}
        src, inst, event = (_string(row.get(k)) for k in ("source_id", "instrument_id", "event_id"))
        row_metric = _string(row.get("depth_metric_id"))
        pre_snapshot, shock, post_snapshot, av = (_positive_int(row.get(k)) for k in
            ("pre_shock_snapshot_time_ms", "shock_time_ms", "post_shock_snapshot_time_ms", "available_at_ms"))
        before, after = _number(row.get("pre_shock_depth")), _number(row.get("post_shock_depth"))
        key = (src, event)
        if (None in (src, inst, event, row_metric, pre_snapshot, shock, post_snapshot, av, before, after)
                or inst != instrument or row_metric != metric_id
                or not pre_snapshot < shock < post_snapshot <= av <= now
                or shock - pre_snapshot > max_pre_shock_gap
                or abs((post_snapshot - shock) - target_delay) > delay_tolerance
                or before <= 0 or after < 0 or key in seen_pairs):
            return {**_base(38, "invalid_data", now), "reason": "invalid_or_duplicate_liquidity_shock"}
        evidence_raw = row.get("evidence_id")
        evidence_id = _string(evidence_raw)
        if evidence_raw is not None and evidence_id is None:
            return {**_base(38, "invalid_data", now), "reason": "invalid_liquidity_evidence_id"}
        derived = evidence_id is None
        if derived:
            evidence_id = f"resilience:{src}:{event}:{pre_snapshot}:{post_snapshot}"
        if evidence_id in seen_ids:
            return {**_base(38, "invalid_data", now), "reason": "duplicate_liquidity_evidence_id"}
        ratio = after / before
        if not math.isfinite(ratio):
            return {**_base(38, "invalid_data", now), "reason": "non_finite_liquidity_recovery_ratio"}
        seen_pairs.add(key)
        seen_ids.add(evidence_id)
        sources.add(src)
        row_av.append(av)
        input_times.extend((pre_snapshot, post_snapshot))
        event_ids.add(event)
        event_rows.setdefault(event, []).append({
            "ratio": ratio, "observation_delay_ms": post_snapshot - shock,
            "source_id": src, "evidence_id": evidence_id,
        })
        ids.append(evidence_id)
        derived_count += int(derived)
        observation_count += 1

    if available < max(row_av, default=0):
        return {**_base(38, "invalid_data", now), "reason": "policy_availability_predates_observations"}

    if not event_rows or len(event_rows) < minimum or not input_times or now - min(input_times) > max_age:
        return {
            **_base(38, "partial", now), "reason": "shock_sample_or_freshness_failed",
            "shock_count": len(event_rows), "observation_count": observation_count,
            "freshness_basis": "oldest_pre_or_post_shock_snapshot",
        }

    # Multiple feeds observing one canonical shock are corroborating measurements,
    # not independent shock events. Aggregate within event before aggregating events.
    event_ratios, event_delays, event_source_counts = [], [], {}
    for event_id, rows in sorted(event_rows.items()):
        event_ratios.append(float(median([x["ratio"] for x in rows])))
        event_delays.append(float(median([x["observation_delay_ms"] for x in rows])))
        event_source_counts[event_id] = len({x["source_id"] for x in rows})
    recovery = float(median(event_ratios))
    observation_delay = int(round(median(event_delays)))
    if not math.isfinite(recovery) or not math.isfinite(observation_delay):
        return {**_base(38, "invalid_data", now), "reason": "non_finite_liquidity_recovery_median"}
    stressed = recovery < min_recovery
    return {
        **_base(38, "available", now), "stance": "neutral",
        "source_id": "liquidity_shock_recovery", "source_ids": sorted(sources),
        "available_at_ms": available, "evidence_ids": sorted(set(ids)),
        "event_ids": sorted(event_ids), "instrument_id": instrument,
        "depth_metric_id": metric_id,
        "shock_count": len(event_rows), "observation_count": observation_count,
        "source_count": len(sources), "event_source_counts": event_source_counts,
        "median_depth_recovery_ratio": recovery,
        "median_post_shock_observation_delay_ms": observation_delay,
        "target_post_shock_delay_ms": target_delay,
        "post_shock_delay_tolerance_ms": delay_tolerance,
        "evidence_identity_mode": "derived" if derived_count == len(ids) else
            "mixed_explicit_and_derived" if derived_count else "explicit",
        "derived_evidence_id_count": derived_count, "source_independence": "not_verified",
        "max_pre_shock_gap_ms": max_pre_shock_gap,
        "freshness_basis": "oldest_pre_or_post_shock_snapshot",
        "liquidity_state": "poor_resilience" if stressed else "within_policy",
        "risk_context_only": True, "directional_vote": False,
        "measured_at_fixed_post_shock_horizon": True,
    }

def analyze_spot_perpetual_basis(observations: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """Lesson 39: cross-source spot/perpetual basis dislocation, distinct from quote integrity."""
    now = _positive_int(observed_at_ms)
    if now is None or not isinstance(observations, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(39, "invalid_request", now), "reason": "observations_policy_and_time_required"}
    instrument = _string(policy.get("instrument_id"))
    available, max_age = _positive_int(policy.get("available_at_ms")), _positive_int(policy.get("max_age_ms"))
    min_sources, min_venues = _positive_int(policy.get("min_sources")), _positive_int(policy.get("min_venues"))
    limit = _number(policy.get("max_abs_basis_bps"))
    if (None in (instrument, available, max_age, min_sources, min_venues, limit)
            or available > now or min_sources < 2 or min_venues < 2 or limit < 0):
        return {**_base(39, "invalid_request", now), "reason": "invalid_basis_policy"}
    bases, sources, venues, ids, seen, row_av, row_times = [], set(), set(), [], set(), [], []
    evidence_ids_seen = set()
    derived_evidence_id_count = 0
    for row in observations:
        if not isinstance(row, dict):
            return {**_base(39, "invalid_data", now), "reason": "basis_row_must_be_object"}
        src, venue, inst = (_string(row.get(k)) for k in ("source_id", "venue_id", "instrument_id"))
        ts, av = (_positive_int(row.get(k)) for k in ("snapshot_time_ms", "available_at_ms"))
        spot, perp = _number(row.get("spot_price")), _number(row.get("perpetual_price"))
        key = (src, venue, ts)
        if (None in (src, venue, inst, ts, av, spot, perp) or inst != instrument
                or ts > now or av > now or av < ts or spot <= 0 or perp <= 0 or key in seen):
            return {**_base(39, "invalid_data", now), "reason": "invalid_or_duplicate_basis_observation"}
        evidence_raw = row.get("evidence_id")
        evidence_id = _string(evidence_raw)
        if evidence_raw is not None and evidence_id is None:
            return {**_base(39, "invalid_data", now), "reason": "invalid_basis_evidence_id"}
        derived = evidence_id is None
        if derived:
            evidence_id = f"basis:{src}:{venue}:{ts}"
        if evidence_id in evidence_ids_seen:
            return {**_base(39, "invalid_data", now), "reason": "duplicate_basis_evidence_id"}
        evidence_ids_seen.add(evidence_id)
        derived_evidence_id_count += int(derived)
        basis_value = (perp / spot - 1.0) * 10000.0
        if not math.isfinite(basis_value):
            return {**_base(39, "invalid_data", now), "reason": "non_finite_basis_observation"}
        seen.add(key); sources.add(src); venues.add(venue); row_av.append(av); row_times.append(ts)
        bases.append(basis_value)
        ids.append(evidence_id)
    if available < max(row_av, default=0):
        return {**_base(39, "invalid_data", now), "reason": "policy_availability_predates_observations"}
    if (len(sources) < min_sources or len(venues) < min_venues or not bases
            or now-max(row_times, default=0) > max_age):
        return {**_base(39, "partial", now), "reason": "basis_coverage_or_freshness_failed"}
    basis = float(median(bases))
    if not math.isfinite(basis):
        return {**_base(39, "invalid_data", now), "reason": "non_finite_basis_median"}
    stressed = abs(basis) > limit
    return {
        **_base(39, "available", now), "stance": "contradicts" if stressed else "neutral",
        "source_id": "multi_venue_spot_perpetual_basis", "source_ids": sorted(sources),
        "available_at_ms": available, "evidence_ids": sorted(set(ids)),
        "instrument_id": instrument, "median_basis_bps": basis,
        "source_count": len(sources), "venue_count": len(venues),
        "evidence_identity_mode": "derived" if derived_evidence_id_count == len(ids) else
            "mixed_explicit_and_derived" if derived_evidence_id_count else "explicit",
        "derived_evidence_id_count": derived_evidence_id_count,
        "basis_state": "dislocated" if stressed else "within_policy",
    }


def coordinate_lessons_1_to_39(lesson_results: Any, *, observed_at_ms: int,
                               min_directional_domains: int = 3) -> dict:
    """Lesson 40: final non-voting audit/coordinator for lessons 1-39."""
    now = _positive_int(observed_at_ms)
    if now is None or not isinstance(lesson_results, dict):
        return {**_base(40, "invalid_request", now), "reason": "lesson_results_and_time_required"}
    if isinstance(min_directional_domains, bool) or not isinstance(min_directional_domains, int) or min_directional_domains < 1:
        return {**_base(40, "invalid_request", now), "reason": "invalid_minimum_domain_votes"}
    domains = {
        1:"microstructure", 2:"price_action", 3:"risk", 4:"volume_liquidity",
        5:"price_action", 6:"risk", 7:"price_action", 8:"microstructure",
        9:"derivatives", 10:"cross_market", 11:"cross_market", 12:"cross_market",
        13:"volume_liquidity", 14:"risk", 15:"data_quality", 16:"event_risk",
        17:"market_sentiment", 18:"token_supply", 19:"execution_cost",
        21:"timeframe_structure", 22:"venue_integrity", 23:"network_activity",
        24:"walk_forward_validation", 26:"daily_candle_learning",
        27:"volatility_persistence", 28:"cross_sectional_strength",
        29:"candidate_exposure_risk", 31:"auction_value",
        32:"downside_tail_risk", 33:"stablecoin_integrity",
        34:"venue_operational_health", 36:"funding_pressure",
        # Lesson 37 is volatility/risk context only; it has no directional vote domain.
        # Lesson 38 is liquidity/execution risk context, not a directional vote.
        39:"spot_perpetual_basis",
    }
    missing, partial, bad_time, invalid_identity_lessons = [], [], [], []
    evidence_owner, event_owner = {}, {}
    provenance = {}
    votes = {name: {"supports": [], "contradicts": [], "neutral": []}
             for name in sorted(set(domains.values()))}
    for lesson in range(1, 40):
        raw = lesson_results.get(str(lesson), lesson_results.get(lesson))
        if not isinstance(raw, dict):
            missing.append(lesson)
            provenance[str(lesson)] = {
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
        stance = raw.get("stance", result.get("stance", "unknown"))
        raw_observed, result_observed = raw.get("observed_at_ms"), result.get("observed_at_ms")
        raw_available, result_available = raw.get("available_at_ms"), result.get("available_at_ms")
        time_conflict = ((result is not raw and raw_observed is not None and result_observed is not None
                          and raw_observed != result_observed)
                         or (result is not raw and raw_available is not None and result_available is not None
                             and raw_available != result_available))
        observed = _positive_int(raw_observed if raw_observed is not None else result_observed)
        available = _positive_int(raw_available if raw_available is not None else result_available)
        time_ok = (not status_conflict and not time_conflict and observed is not None
                   and available is not None and observed <= now and available <= now)
        if status not in OK:
            partial.append(lesson)
        elif not time_ok:
            bad_time.append(lesson)
        containers = (raw, result) if result is not raw else (raw,)
        source_ids, evidence_ids, event_ids = set(), set(), set()
        identity_invalid = False
        for container in containers:
            source_id_raw = container.get("source_id")
            source_id = _string(source_id_raw)
            if source_id_raw is not None and source_id is None:
                identity_invalid = True
            if source_id:
                source_ids.add(source_id)
            for field, collected in (("source_ids", source_ids),
                                     ("evidence_ids", evidence_ids),
                                     ("event_ids", event_ids)):
                raw_values = container.get(field, [])
                if field in container and not isinstance(raw_values, (list, tuple)):
                    identity_invalid = True
                    continue
                cleaned = [_string(value) for value in raw_values]
                valid_values = [value for value in cleaned if value is not None]
                if (any(value is None for value in cleaned)
                        or len(valid_values) != len(set(valid_values))):
                    identity_invalid = True
                collected.update(valid_values)
        if identity_invalid:
            invalid_identity_lessons.append(lesson)
        provenance[str(lesson)] = {
            "source_ids": sorted(source_ids), "observed_at_ms": observed,
            "available_at_ms": available, "evidence_ids": sorted(evidence_ids),
            "event_ids": sorted(event_ids),
        }
        for field, owners in (("evidence_ids", evidence_owner), ("event_ids", event_owner)):
            collected = evidence_ids if field == "evidence_ids" else event_ids
            for value in collected:
                owners.setdefault(value, []).append(lesson)
        domain = domains.get(lesson)
        if domain and status in OK and time_ok and stance in {"supports", "contradicts", "neutral"}:
            votes[domain][stance].append(lesson)
    # Coordinators/checkpoints (20,25,30,35) never contribute a directional vote.
    evidence_owner = {k:v for k,v in evidence_owner.items() if len(set(v)-{20,25,30,35}) > 1}
    event_owner = {k:v for k,v in event_owner.items() if len(set(v)-{20,25,30,35}) > 1}
    evidence_overlap = [{"id":k,"lessons":sorted(set(v))} for k,v in sorted(evidence_owner.items())]
    event_overlap = [{"id":k,"lessons":sorted(set(v))} for k,v in sorted(event_owner.items())]
    domain_votes = {}
    for domain, members in votes.items():
        s, c = len(members["supports"]), len(members["contradicts"])
        domain_votes[domain] = {
            "vote": "mixed" if s and c else "supports" if s > c else "contradicts" if c > s else "abstain",
            **members,
        }
    support = [k for k,v in domain_votes.items() if v["vote"] == "supports"]
    oppose = [k for k,v in domain_votes.items() if v["vote"] == "contradicts"]
    mixed = [k for k,v in domain_votes.items() if v["vote"] == "mixed"]
    l35_raw = lesson_results.get("35", lesson_results.get(35, {}))
    l35 = l35_raw.get("result", l35_raw) if isinstance(l35_raw, dict) else {}
    l35_ready = isinstance(l35, dict) and l35.get("vote_ready") is True
    overlaps = bool(evidence_overlap or event_overlap)
    missing_source_identity = [
        int(lesson_id) for lesson_id, item in provenance.items() if not item["source_ids"]
    ]
    missing_evidence_identity = [
        int(lesson_id) for lesson_id, item in provenance.items() if not item["evidence_ids"]
    ]
    complete = not (missing or partial or bad_time or invalid_identity_lessons
                    or missing_source_identity or missing_evidence_identity)
    # Incomplete, stale, conflicting-identity, or upstream-unready evidence
    # must abstain rather than display a directional consensus.
    if not complete or not l35_ready or overlaps:
        vote = "ABSTAIN"
    else:
        vote = ("MIXED" if mixed or (support and oppose) else
                "SUPPORTS_EVIDENCE" if len(support) >= min_directional_domains and len(support) > len(oppose) else
                "CONTRADICTS_EVIDENCE" if len(oppose) >= min_directional_domains and len(oppose) > len(support) else "ABSTAIN")
    ready = complete and l35_ready and not overlaps and not mixed and not (support and oppose) and (
        len(support)+len(oppose) >= min_directional_domains)
    reasons = []
    if missing: reasons.append("LESSON_1_TO_39_MISSING")
    if partial: reasons.append("LESSON_1_TO_39_NOT_AVAILABLE")
    if bad_time: reasons.append("LESSON_EVIDENCE_TIME_INVALID")
    if invalid_identity_lessons: reasons.append("LESSON_PROVENANCE_IDENTITY_MALFORMED_OR_DUPLICATED")
    if missing_source_identity: reasons.append("LESSON_SOURCE_IDENTITY_MISSING")
    if missing_evidence_identity: reasons.append("LESSON_EVIDENCE_IDENTITY_MISSING")
    if not l35_ready: reasons.append("LESSON_35_COORDINATION_NOT_READY")
    if overlaps: reasons.append("CROSS_LESSON_EVIDENCE_OVERLAP")
    if mixed: reasons.append("WITHIN_DOMAIN_CONFLICT")
    if support and oppose: reasons.append("CROSS_DOMAIN_CONFLICT")
    if len(support)+len(oppose) < min_directional_domains: reasons.append("INSUFFICIENT_DIRECTIONAL_DOMAINS")
    return {
        **_base(40, "available" if complete else "partial", now),
        # Timestamp of coordinator output, not a claim about upstream source freshness.
        "available_at_ms": now,
        "source_id": "storm_genesis_lesson_40_coordinator",
        "source_ids": ["storm_genesis_lesson_40_coordinator"],
        "evidence_ids": ["lesson40:final-audit"],
        "role": "non_voting_final_audit_and_coordinator",
        "independent_vote": False, "required_lessons": 39,
        "missing_lessons": missing, "partial_lessons": partial,
        "time_invalid_lessons": bad_time,
        "invalid_identity_lessons": sorted(set(invalid_identity_lessons)), "domain_votes": domain_votes,
        "supporting_domains": support, "contradicting_domains": oppose,
        "mixed_domains": mixed, "consensus_vote": vote, "vote_ready": ready,
        "lesson_35_coordinator_ready": l35_ready,
        "overlap_audit": {"evidence_overlaps": evidence_overlap,
                          "event_overlaps": event_overlap, "deduplication_required": overlaps},
        "provenance_by_lesson": provenance,
        "lessons_without_source_identity": missing_source_identity,
        "lessons_without_evidence_identity": missing_evidence_identity,
        "reason_codes": reasons, "genesis_score": None, "verdict": "UNKNOWN",
        "badge": "neutral", "affects_radar_membership": False,
        "affects_radar_order": False, "affects_radar_rank": False,
        "real_orders_enabled": False,
    }


def run_lessons_36_to_40(payload: dict, *, observed_at_ms: int) -> dict:
    """Run lessons 36-39 and final lesson-40 coordinator without fabricating inputs."""
    now = _positive_int(observed_at_ms)
    if now is None or not isinstance(payload, dict):
        return {"version": VERSION, "status": "invalid_request", "mode": "SHADOW_ONLY",
                "lessons": {}, "genesis_score": None, "verdict": "UNKNOWN"}
    lessons = {
        "36": analyze_funding_pressure(payload.get("funding_observations"), observed_at_ms=now,
                                       policy=payload.get("funding_policy", {})),
        "37": analyze_options_volatility_surface(payload.get("options_observations"), observed_at_ms=now,
                                                 policy=payload.get("options_policy", {})),
        "38": analyze_liquidity_resilience(payload.get("liquidity_shocks"), observed_at_ms=now,
                                           policy=payload.get("resilience_policy", {})),
        "39": analyze_spot_perpetual_basis(payload.get("basis_observations"), observed_at_ms=now,
                                           policy=payload.get("basis_policy", {})),
    }
    upstream = payload.get("lesson_results_1_to_35", {})
    combined = dict(upstream) if isinstance(upstream, dict) else {}
    for key, result in lessons.items():
        combined[key] = result
    lessons["40"] = coordinate_lessons_1_to_39(
        combined, observed_at_ms=now,
        min_directional_domains=payload.get("min_directional_domains", 3),
    )
    return {
        "version": VERSION, "status": "shadow_only", "mode": "SHADOW_ONLY",
        "read_only": True, "lessons": lessons,
        "consensus_vote": lessons["40"]["consensus_vote"],
        "vote_ready": lessons["40"]["vote_ready"],
        "genesis_score": None, "verdict": "UNKNOWN", "badge": "neutral",
        "affects_radar_membership": False, "affects_radar_order": False,
        "affects_radar_rank": False, "real_orders_enabled": False,
    }
