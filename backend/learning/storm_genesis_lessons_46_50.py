"""Storm Genesis lessons 46-50: realized-volatility shock, funding dispersion,
liquidation/OI stress context, cross-venue depth fragmentation, and final audit.
Read-only SHADOW_ONLY adapters; no trade score or execution authority.
"""
from __future__ import annotations

import math
from statistics import median, pstdev
from typing import Any

VERSION = "storm-genesis-lessons-46-50-v1"


def _int(v: Any) -> int | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if not math.isfinite(v) or int(v) != v or v <= 0:
        return None
    return int(v)


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    try:
        n = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if math.isfinite(n) else None


def _str(v: Any) -> str | None:
    return v.strip() if isinstance(v, str) and v.strip() else None


def _evidence_id(row: dict, fallback: str) -> str | None:
    raw = row.get("evidence_id")
    return fallback if raw is None else _str(raw)

def _base(lesson: int, status: str, now: int | None) -> dict:
    return {"version": VERSION, "lesson": lesson, "status": status,
            "score": None, "stance": "unknown", "observed_at_ms": now,
            "available_at_ms": None, "source_id": None, "source_ids": [],
            "evidence_ids": [], "event_ids": [], "mode": "SHADOW_ONLY",
            "read_only": True, "real_orders_enabled": False}


def analyze_realized_volatility_shock(rows: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """Lesson 46: compare recent closed-bar realized volatility with historical baseline."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(rows, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(46, "invalid_request", now), "reason": "rows_policy_time_required"}
    instrument = _str(policy.get("instrument_id"))
    available, age = _int(policy.get("available_at_ms")), _int(policy.get("max_age_ms"))
    recent_n, baseline_n = _int(policy.get("recent_bars")), _int(policy.get("baseline_bars"))
    threshold = _num(policy.get("shock_ratio_threshold"))
    if (None in (instrument, available, age, recent_n, baseline_n, threshold)
            or available > now or recent_n < 2 or baseline_n < 3 or threshold <= 1):
        return {**_base(46, "invalid_request", now), "reason": "invalid_volatility_policy"}
    parsed, seen, close_times, ids, sources, avs = [], set(), set(), [], set(), []
    for row in rows:
        if not isinstance(row, dict):
            return {**_base(46, "invalid_data", now), "reason": "bar_must_be_object"}
        src, inst = _str(row.get("source_id")), _str(row.get("instrument_id"))
        ts, av = _int(row.get("close_time_ms")), _int(row.get("available_at_ms"))
        close = _num(row.get("close"))
        evidence_id = _evidence_id(row, f"closed-bar:{src}:{ts}")
        key = (src, ts)
        if (None in (src, inst, ts, av, close, evidence_id) or inst != instrument or close <= 0
                or ts > now or av > now or av < ts or key in seen or ts in close_times
                or row.get("is_closed") is not True):
            return {**_base(46, "invalid_data", now), "reason": "invalid_open_or_duplicate_bar"}
        seen.add(key); close_times.add(ts); sources.add(src); avs.append(av)
        parsed.append((ts, close))
        ids.append(evidence_id)
    if len(ids) != len(set(ids)):
        return {**_base(46, "invalid_data", now), "reason": "duplicate_closed_bar_evidence_id"}
    if len(sources) != 1:
        return {**_base(46, "invalid_data", now), "reason": "mixed_bar_sources_require_reconciliation"}
    parsed.sort()
    if available < max(avs, default=0):
        return {**_base(46, "invalid_data", now), "reason": "policy_availability_predates_bars"}
    if len(parsed) < recent_n + baseline_n + 1 or now-parsed[-1][0] > age:
        return {**_base(46, "partial", now), "reason": "closed_bar_history_or_freshness_failed"}
    closes = [x[1] for x in parsed]
    # log-difference is algebraically equivalent to log(c[i] / c[i-1])
    # without overflowing the intermediate price ratio.
    returns = [math.log(closes[i]) - math.log(closes[i-1])
               for i in range(1, len(closes))]
    if any(not math.isfinite(x) for x in returns):
        return {**_base(46, "invalid_data", now), "reason": "non_finite_closed_bar_return"}
    recent = returns[-recent_n:]
    baseline = returns[-(recent_n+baseline_n):-recent_n]
    recent_vol, baseline_vol = pstdev(recent), pstdev(baseline)
    if baseline_vol <= 0:
        return {**_base(46, "insufficient_history", now), "reason": "zero_baseline_volatility"}
    ratio = recent_vol / baseline_vol
    if not all(math.isfinite(x) for x in (recent_vol, baseline_vol, ratio)):
        return {**_base(46, "invalid_data", now), "reason": "non_finite_volatility_statistic"}
    return {**_base(46, "available", now), "stance": "neutral",
            "source_id": "closed_bar_realized_volatility", "source_ids": sorted(sources),
            "available_at_ms": available, "evidence_ids": sorted(set(ids)),
            "instrument_id": instrument, "recent_realized_volatility": recent_vol,
            "baseline_realized_volatility": baseline_vol, "volatility_shock_ratio": ratio,
            "volatility_regime": "shock" if ratio >= threshold else "normal",
            "directional_vote": False, "closed_bars_only": True}


def analyze_funding_dispersion(rows: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """Lesson 47: cross-venue funding-rate dispersion, not the side-specific carry vote."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(rows, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(47, "invalid_request", now), "reason": "rows_policy_time_required"}
    instrument = _str(policy.get("instrument_id"))
    interval = _int(policy.get("funding_interval_minutes"))
    available, age = _int(policy.get("available_at_ms")), _int(policy.get("max_age_ms"))
    max_skew = _int(policy.get("max_time_skew_ms"))
    min_venues = _int(policy.get("min_venues"))
    threshold = _num(policy.get("max_abs_dispersion"))
    if (None in (instrument, interval, available, age, min_venues, threshold)
            or interval <= 0 or available > now or max_skew is None or min_venues < 2 or threshold < 0):
        return {**_base(47, "invalid_request", now), "reason": "invalid_funding_dispersion_policy"}
    values, venues, sources, ids, times, avs = [], set(), set(), [], [], []
    for row in rows:
        if not isinstance(row, dict):
            return {**_base(47, "invalid_data", now), "reason": "row_must_be_object"}
        src, venue, inst = (_str(row.get(k)) for k in ("source_id", "venue_id", "instrument_id"))
        ts, av = _int(row.get("funding_time_ms")), _int(row.get("available_at_ms"))
        rate = _num(row.get("funding_rate"))
        evidence_id = _evidence_id(row, f"funding-dispersion:{venue}:{ts}:{interval}")
        if (None in (src, venue, inst, ts, av, rate, evidence_id) or inst != instrument
                or ts > now or av > now or av < ts or venue in venues
                or _int(row.get("funding_interval_minutes")) != interval):
            return {**_base(47, "invalid_data", now), "reason": "invalid_or_duplicate_venue_funding"}
        venues.add(venue); sources.add(src); values.append(rate); times.append(ts); avs.append(av)
        ids.append(evidence_id)
    if len(ids) != len(set(ids)):
        return {**_base(47, "invalid_data", now), "reason": "duplicate_funding_dispersion_evidence_id"}
    if available < max(avs, default=0):
        return {**_base(47, "invalid_data", now), "reason": "policy_availability_predates_rows"}
    if (len(venues) < min_venues or not times or now-min(times) > age
            or max(times)-min(times) > max_skew):
        return {**_base(47, "partial", now), "reason": "venue_coverage_or_freshness_failed"}
    dispersion = max(values) - min(values)
    if not math.isfinite(dispersion):
        return {**_base(47, "invalid_data", now), "reason": "non_finite_funding_dispersion"}
    return {**_base(47, "available", now), "stance": "neutral",
            "source_id": "cross_venue_funding_dispersion", "source_ids": sorted(sources),
            "available_at_ms": available, "evidence_ids": sorted(set(ids)),
            "instrument_id": instrument, "funding_interval_minutes": interval,
            "funding_rate_min": min(values), "funding_rate_max": max(values),
            "funding_rate_dispersion": dispersion,
            "dispersion_regime": "dislocated" if dispersion > threshold else "contained",
            "venue_count": len(venues), "directional_vote": False}


def analyze_liquidation_oi_stress(lesson41: Any, lesson42: Any, *, observed_at_ms: int) -> dict:
    """Lesson 48: derived liquidation notional / open interest context; non-voting."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(lesson41, dict) or not isinstance(lesson42, dict):
        return {**_base(48, "invalid_request", now), "reason": "upstream_lesson_results_required"}
    a = lesson41.get("result") if isinstance(lesson41.get("result"), dict) else lesson41
    b = lesson42.get("result") if isinstance(lesson42.get("result"), dict) else lesson42
    if a.get("status") not in {"available", "ok"} or b.get("status") not in {"available", "ok"}:
        return {**_base(48, "partial", now), "reason": "lessons_41_and_42_must_be_available"}
    if a.get("instrument_id") != b.get("instrument_id"):
        return {**_base(48, "invalid_data", now), "reason": "instrument_mismatch"}
    observed = [_int(x.get("observed_at_ms")) for x in (a, b)]
    available = [_int(x.get("available_at_ms")) for x in (a, b)]
    if (None in observed or None in available or max(observed) > now
            or max(available) > now or any(av < obs for obs, av in zip(observed, available))):
        return {**_base(48, "invalid_data", now), "reason": "upstream_timestamps_invalid"}
    oi = _num(b.get("median_open_interest"))
    liquidation = _num(a.get("long_liquidation_notional"))
    short_liquidation = _num(a.get("short_liquidation_notional"))
    if oi is None or oi <= 0 or liquidation is None or short_liquidation is None:
        return {**_base(48, "invalid_data", now), "reason": "upstream_metrics_missing"}
    total = liquidation + short_liquidation
    ratio = total / oi if math.isfinite(total) else math.inf
    if not math.isfinite(total) or not math.isfinite(ratio):
        return {**_base(48, "invalid_data", now), "reason": "non_finite_liquidation_oi_ratio"}
    source_ids = sorted(set((a.get("source_ids") or []) + (b.get("source_ids") or [])))
    evidence = sorted(set((a.get("evidence_ids") or []) + (b.get("evidence_ids") or [])))
    return {**_base(48, "available", now), "stance": "neutral",
            "source_id": "derived_lesson41_42_stress_context", "source_ids": source_ids,
            "available_at_ms": max(available), "observed_at_ms": max(observed),
            "evidence_ids": ["lesson48:derived:lessons41-42"], "instrument_id": a.get("instrument_id"),
            "total_liquidation_notional": total, "open_interest": oi,
            "liquidation_to_open_interest_ratio": ratio,
            "derived_from_lessons": [41, 42], "independent_vote": False,
            "new_market_observation": False}


def analyze_cross_venue_depth_fragmentation(rows: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """Lesson 49: cross-venue depth dispersion; distinct from imbalance and recovery."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(rows, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(49, "invalid_request", now), "reason": "rows_policy_time_required"}
    instrument = _str(policy.get("instrument_id"))
    available, age = _int(policy.get("available_at_ms")), _int(policy.get("max_age_ms"))
    max_skew = _int(policy.get("max_time_skew_ms"))
    min_venues = _int(policy.get("min_venues"))
    threshold = _num(policy.get("max_depth_cv"))
    if (None in (instrument, available, age, min_venues, threshold)
            or available > now or max_skew is None or min_venues < 2 or threshold < 0):
        return {**_base(49, "invalid_request", now), "reason": "invalid_depth_fragmentation_policy"}
    venues, sources, depths, ids, times, avs = set(), set(), [], [], [], []
    for row in rows:
        if not isinstance(row, dict):
            return {**_base(49, "invalid_data", now), "reason": "row_must_be_object"}
        src, venue, inst = (_str(row.get(k)) for k in ("source_id", "venue_id", "instrument_id"))
        ts, av = _int(row.get("snapshot_time_ms")), _int(row.get("available_at_ms"))
        bid, ask = _num(row.get("bid_depth")), _num(row.get("ask_depth"))
        evidence_id = _evidence_id(row, f"depth-fragmentation:{venue}:{ts}")
        if (None in (src, venue, inst, ts, av, bid, ask, evidence_id) or inst != instrument
                or ts > now or av > now or av < ts or bid < 0 or ask < 0
                or not math.isfinite(bid + ask) or bid + ask <= 0 or venue in venues):
            return {**_base(49, "invalid_data", now), "reason": "invalid_or_duplicate_venue_depth"}
        venues.add(venue); sources.add(src); depths.append(bid+ask); times.append(ts); avs.append(av)
        ids.append(evidence_id)
    if len(ids) != len(set(ids)):
        return {**_base(49, "invalid_data", now), "reason": "duplicate_depth_evidence_id"}
    if available < max(avs, default=0):
        return {**_base(49, "invalid_data", now), "reason": "policy_availability_predates_rows"}
    if (len(venues) < min_venues or not times or now-min(times) > age
            or max(times)-min(times) > max_skew):
        return {**_base(49, "partial", now), "reason": "venue_coverage_or_freshness_failed"}
    try:
        mean = math.fsum(depths) / len(depths)
        depth_std = pstdev(depths)
        cv = depth_std / mean if mean > 0 else math.inf
    except (OverflowError, ValueError, ZeroDivisionError):
        return {**_base(49, "invalid_data", now), "reason": "depth_fragmentation_statistic_overflow"}
    if not all(math.isfinite(x) for x in (mean, depth_std, cv)):
        return {**_base(49, "invalid_data", now), "reason": "non_finite_depth_fragmentation_statistic"}
    return {**_base(49, "available", now), "stance": "neutral",
            "source_id": "cross_venue_order_book_depth", "source_ids": sorted(sources),
            "available_at_ms": available, "evidence_ids": sorted(set(ids)),
            "instrument_id": instrument, "venue_count": len(venues),
            "depth_coefficient_of_variation": cv,
            "fragmentation_regime": "fragmented" if cv > threshold else "distributed",
            "directional_vote": False}


def coordinate_lessons_1_to_49(lesson_results: Any, *, observed_at_ms: int) -> dict:
    """Lesson 50: non-voting final audit; requires lesson45 and every lesson 1-49."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(lesson_results, dict):
        return {**_base(50, "invalid_request", now), "reason": "lesson_results_and_time_required"}
    missing, partial, invalid, no_source, no_evidence = [], [], [], [], []
    evidence_owners, event_owners = {}, {}
    for lesson in range(1, 50):
        raw = lesson_results.get(str(lesson), lesson_results.get(lesson))
        if not isinstance(raw, dict):
            missing.append(lesson); continue
        result = raw.get("result") if isinstance(raw.get("result"), dict) else raw
        status_outer, status_inner = raw.get("status"), result.get("status")
        if status_outer and status_inner and status_outer != status_inner:
            invalid.append(lesson)
        status = status_inner or status_outer or "not_evaluated"
        if status not in {"available", "ok"}: partial.append(lesson)
        obs1, obs2 = raw.get("observed_at_ms"), result.get("observed_at_ms")
        av1, av2 = raw.get("available_at_ms"), result.get("available_at_ms")
        if ((obs1 is not None and obs2 is not None and obs1 != obs2)
                or (av1 is not None and av2 is not None and av1 != av2)):
            invalid.append(lesson)
        obs = _int(obs1 if obs1 is not None else obs2)
        av = _int(av1 if av1 is not None else av2)
        if obs is None or av is None or obs > now or av > now: invalid.append(lesson)
        sources, evidence, events = set(), set(), set()
        for item in (raw, result) if raw is not result else (raw,):
            sid_raw = item.get("source_id")
            if sid_raw is not None:
                sid = _str(sid_raw)
                if sid is None:
                    invalid.append(lesson)
                else:
                    sources.add(sid)
            vals = item.get("source_ids", [])
            if vals is not None:
                if not isinstance(vals, (list, tuple)):
                    invalid.append(lesson)
                else:
                    normalized = [_str(x) for x in vals]
                    if any(x is None for x in normalized) or len(normalized) != len(set(normalized)):
                        invalid.append(lesson)
                    sources.update(x for x in normalized if x)
            for key, target in (("evidence_ids", evidence), ("event_ids", events)):
                vals = item.get(key, [])
                if vals is not None:
                    if not isinstance(vals, (list, tuple)):
                        invalid.append(lesson)
                    else:
                        normalized = [_str(x) for x in vals]
                        if any(x is None for x in normalized) or len(normalized) != len(set(normalized)):
                            invalid.append(lesson)
                        target.update(x for x in normalized if x)
        if not sources: no_source.append(lesson)
        if not evidence: no_evidence.append(lesson)
        for value in evidence: evidence_owners.setdefault(value, []).append(lesson)
        for value in events: event_owners.setdefault(value, []).append(lesson)
    internal = {20, 25, 30, 35, 40, 45, 50}
    # Lesson 48 is a derived context view of 41/42, not a second market observation.
    derived = {48}
    evidence_overlap = {k: sorted(set(v)) for k, v in evidence_owners.items()
                        if len(set(v)-internal-derived) > 1}
    event_overlap = {k: sorted(set(v)) for k, v in event_owners.items()
                     if len(set(v)-internal-derived) > 1}
    l45raw = lesson_results.get("45", lesson_results.get(45, {}))
    l45 = l45raw.get("result", l45raw) if isinstance(l45raw, dict) else {}
    audit45_ready = isinstance(l45, dict) and l45.get("audit_ready") is True
    ready = not (missing or partial or invalid or no_source or no_evidence
                 or evidence_overlap or event_overlap) and audit45_ready
    reasons = []
    if missing: reasons.append("LESSON_1_TO_49_MISSING")
    if partial: reasons.append("LESSON_1_TO_49_NOT_AVAILABLE")
    if invalid: reasons.append("LESSON_EVIDENCE_TIME_OR_METADATA_INVALID")
    if no_source: reasons.append("LESSON_SOURCE_IDENTITY_MISSING")
    if no_evidence: reasons.append("LESSON_EVIDENCE_IDENTITY_MISSING")
    if evidence_overlap or event_overlap: reasons.append("CROSS_LESSON_OVERLAP_REQUIRES_DEDUP")
    if not audit45_ready: reasons.append("LESSON_45_AUDIT_NOT_READY")
    return {**_base(50, "available" if not (missing or partial or invalid or no_source or no_evidence) else "partial", now),
            "available_at_ms": now, "source_id": "storm_genesis_lesson_50_coordinator",
            "source_ids": ["storm_genesis_lesson_50_coordinator"],
            "evidence_ids": ["lesson50:final-audit"], "role": "non_voting_final_audit",
            "independent_vote": False, "required_lessons": 49,
            "missing_lessons": missing, "partial_lessons": partial,
            "invalid_lessons": sorted(set(invalid)), "lessons_without_source_identity": no_source,
            "lessons_without_evidence_identity": no_evidence,
            "overlap_audit": {"evidence_overlaps": evidence_overlap, "event_overlaps": event_overlap},
            "lesson_45_audit_ready": audit45_ready, "audit_ready": ready,
            "reason_codes": reasons, "genesis_score": None, "verdict": "UNKNOWN",
            "affects_radar_membership": False, "affects_radar_order": False,
            "affects_radar_rank": False, "real_orders_enabled": False}


def run_lessons_46_to_50(payload: dict, *, observed_at_ms: int) -> dict:
    now = _int(observed_at_ms)
    if now is None or not isinstance(payload, dict):
        return {"version": VERSION, "status": "invalid_request", "mode": "SHADOW_ONLY",
                "lessons": {}, "genesis_score": None, "verdict": "UNKNOWN"}
    upstream = payload.get("lesson_results_1_to_45")
    upstream = dict(upstream) if isinstance(upstream, dict) else {}
    l41 = upstream.get("41", upstream.get(41, {}))
    l42 = upstream.get("42", upstream.get(42, {}))
    lessons = {
        "46": analyze_realized_volatility_shock(payload.get("closed_bars"), observed_at_ms=now,
                policy=payload.get("volatility_policy", {})),
        "47": analyze_funding_dispersion(payload.get("funding_observations"), observed_at_ms=now,
                policy=payload.get("funding_dispersion_policy", {})),
        "48": analyze_liquidation_oi_stress(l41, l42, observed_at_ms=now),
        "49": analyze_cross_venue_depth_fragmentation(payload.get("venue_depth_snapshots"),
                observed_at_ms=now, policy=payload.get("depth_fragmentation_policy", {})),
    }
    combined = dict(upstream)
    combined.update(lessons)
    lessons["50"] = coordinate_lessons_1_to_49(combined, observed_at_ms=now)
    return {"version": VERSION, "status": "shadow_only", "mode": "SHADOW_ONLY",
            "read_only": True, "lessons": lessons, "audit_ready": lessons["50"]["audit_ready"],
            "genesis_score": None, "verdict": "UNKNOWN", "real_orders_enabled": False,
            "affects_radar_membership": False, "affects_radar_order": False,
            "affects_radar_rank": False}
