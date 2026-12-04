"""Storm Genesis lessons 51-55. Read-only, point-in-time, fail-closed evidence."""
from __future__ import annotations
import math
from statistics import mean
from typing import Any

VERSION = "storm-genesis-lessons-51-55-v1"
DAY_MS = 86_400_000


def _int(v: Any) -> int | None:
    if isinstance(v, bool): return None
    if isinstance(v, int): return v if v > 0 else None
    if isinstance(v, float) and math.isfinite(v) and v.is_integer() and v > 0: return int(v)
    if isinstance(v, str):
        try:
            n = int(v.strip(), 10)
            return n if n > 0 else None
        except (ValueError, TypeError, OverflowError): return None
    return None


def _num(v: Any, minimum: float | None = None) -> float | None:
    if isinstance(v, bool): return None
    try: n = float(v)
    except (TypeError, ValueError, OverflowError): return None
    return n if math.isfinite(n) and (minimum is None or n >= minimum) else None


def _str(v: Any) -> str | None:
    return v.strip() if isinstance(v, str) and v.strip() else None


def _base(lesson: int, status: str, now: int | None) -> dict:
    return {"version": VERSION, "lesson": lesson, "status": status, "score": None,
            "stance": "unknown", "observed_at_ms": now, "available_at_ms": None,
            "source_id": None, "source_ids": [], "evidence_ids": [], "event_ids": [],
            "mode": "SHADOW_ONLY", "read_only": True, "directional_vote": False,
            "real_orders_enabled": False}


def analyze_futures_curve(rows: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """51: dated futures term structure versus a timestamped spot reference."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(rows, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(51, "invalid_request", now), "reason": "rows_policy_time_required"}
    instrument, spot = _str(policy.get("instrument_id")), policy.get("spot_reference")
    age, skew, minimum = (_int(policy.get(k)) for k in ("max_age_ms", "max_time_skew_ms", "min_contracts"))
    max_basis = _num(policy.get("max_abs_annualized_basis_pct"), 0.0)
    if instrument is None or not isinstance(spot, dict) or None in (age, skew, minimum, max_basis) or minimum < 2:
        return {**_base(51, "invalid_request", now), "reason": "invalid_futures_curve_policy"}
    sp, ss, se = _num(spot.get("price"), 1e-9), _str(spot.get("source_id")), _str(spot.get("evidence_id"))
    st, sa = _int(spot.get("observed_at_ms")), _int(spot.get("available_at_ms"))
    if None in (sp, ss, se, st, sa) or sa < st or sa > now or st > now or now-st > age:
        return {**_base(51, "invalid_data", now), "reason": "spot_reference_invalid_or_stale"}
    contracts, sources, ids, times, avs, curve = set(), {ss}, {se}, [st], [sa], []
    for row in rows:
        if not isinstance(row, dict):
            return {**_base(51, "invalid_data", now), "reason": "contract_row_must_be_object"}
        src, venue, inst = (_str(row.get(k)) for k in ("source_id", "venue_id", "instrument_id"))
        contract, evidence = _str(row.get("contract_id")), _str(row.get("evidence_id"))
        expiry, stamp, available = (_int(row.get(k)) for k in ("expiry_time_ms", "snapshot_time_ms", "available_at_ms"))
        price = _num(row.get("price"), 1e-9)
        if (None in (src, venue, inst, contract, evidence, expiry, stamp, available, price)
                or inst != instrument or expiry <= now or stamp > now or available < stamp
                or available > now or contract in contracts or evidence in ids):
            return {**_base(51, "invalid_data", now), "reason": "invalid_or_duplicate_futures_contract"}
        contracts.add(contract); sources.add(src); ids.add(evidence); times.append(stamp); avs.append(available)
        basis = ((price/sp)-1.0) * DAY_MS/(expiry-stamp) * 365.0 * 100.0
        if not math.isfinite(basis):
            return {**_base(51, "invalid_data", now), "reason": "non_finite_annualized_basis"}
        curve.append({"contract_id": contract, "expiry_time_ms": expiry,
                      "price": price, "annualized_basis_pct": basis})
    if len(curve) < minimum or len({x["expiry_time_ms"] for x in curve}) < 2:
        return {**_base(51, "partial", now), "reason": "insufficient_distinct_expiries"}
    if max(times)-min(times) > skew or now-min(times) > age:
        return {**_base(51, "partial", now), "reason": "futures_curve_time_alignment_failed"}
    curve.sort(key=lambda x: x["expiry_time_ms"])
    curve_slope = curve[-1]["annualized_basis_pct"] - curve[0]["annualized_basis_pct"]
    if not math.isfinite(curve_slope):
        return {**_base(51, "invalid_data", now), "reason": "non_finite_curve_slope"}
    return {**_base(51, "available", now), "stance": "neutral",
            "source_id": "dated_futures_curve", "source_ids": sorted(sources),
            "evidence_ids": sorted(ids), "available_at_ms": max(avs), "instrument_id": instrument,
            "contract_count": len(curve), "front_annualized_basis_pct": curve[0]["annualized_basis_pct"],
            "back_annualized_basis_pct": curve[-1]["annualized_basis_pct"],
            "curve_slope_pct_points": curve_slope,
            "curve_regime": "dislocated" if any(abs(x["annualized_basis_pct"]) > max_basis for x in curve) else "contained",
            "max_abs_annualized_basis_pct": max_basis, "curve": curve, "forecast_generated": False}


def analyze_spot_volume_concentration(rows: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """52: Herfindahl concentration of reported spot volume; never labels wash trading."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(rows, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(52, "invalid_request", now), "reason": "rows_policy_time_required"}
    instrument = _str(policy.get("instrument_id"))
    start, end, age, minimum = (_int(policy.get(k)) for k in
                                ("window_start_ms", "window_end_ms", "max_age_ms", "min_venues"))
    threshold = _num(policy.get("high_concentration_hhi"), 0.0)
    if None in (instrument, start, end, age, minimum, threshold) or end <= start or end > now or minimum < 2 or threshold > 1:
        return {**_base(52, "invalid_request", now), "reason": "invalid_volume_concentration_policy"}
    venues, sources, ids, volumes, avs = set(), set(), set(), [], []
    for row in rows:
        if not isinstance(row, dict):
            return {**_base(52, "invalid_data", now), "reason": "volume_row_must_be_object"}
        src, venue, inst = (_str(row.get(k)) for k in ("source_id", "venue_id", "instrument_id"))
        rs, re, av = (_int(row.get(k)) for k in ("window_start_ms", "window_end_ms", "available_at_ms"))
        volume, evidence = _num(row.get("base_volume"), 0.0), _str(row.get("evidence_id"))
        if (None in (src, venue, inst, rs, re, av, volume, evidence) or inst != instrument
                or rs != start or re != end or av < end or av > now or venue in venues or evidence in ids):
            return {**_base(52, "invalid_data", now), "reason": "invalid_or_duplicate_venue_volume"}
        venues.add(venue); sources.add(src); ids.add(evidence); volumes.append(volume); avs.append(av)
    try:
        total = math.fsum(volumes)
    except (OverflowError, ValueError):
        return {**_base(52, "invalid_data", now), "reason": "reported_volume_sum_overflow"}
    if not math.isfinite(total):
        return {**_base(52, "invalid_data", now), "reason": "non_finite_reported_volume_sum"}
    if len(venues) < minimum or total <= 0 or now-end > age:
        return {**_base(52, "partial", now), "reason": "venue_coverage_volume_or_freshness_failed"}
    hhi = math.fsum((v/total)**2 for v in volumes)
    effective_venues = 1.0/hhi if hhi > 0 else math.inf
    if not math.isfinite(hhi) or not 0 < hhi <= 1 or not math.isfinite(effective_venues):
        return {**_base(52, "invalid_data", now), "reason": "non_finite_volume_concentration_statistic"}
    return {**_base(52, "available", now), "stance": "neutral",
            "source_id": "reported_spot_volume_concentration", "source_ids": sorted(sources),
            "evidence_ids": sorted(ids), "available_at_ms": max(avs), "instrument_id": instrument,
            "window_start_ms": start, "window_end_ms": end, "venue_count": len(venues),
            "total_reported_base_volume": total, "volume_hhi": hhi,
            "effective_venue_count": effective_venues,
            "concentration_regime": "high" if hhi >= threshold else "distributed",
            "wash_trading_detected": False}


def _pearson(a: list[float], b: list[float]) -> float | None:
    if len(a) != len(b) or len(a) < 2: return None
    am, bm = mean(a), mean(b)
    numerator = sum((x-am)*(y-bm) for x, y in zip(a, b))
    denominator = math.sqrt(sum((x-am)**2 for x in a)*sum((y-bm)**2 for y in b))
    if denominator <= 0: return None
    value = numerator/denominator
    return value if math.isfinite(value) else None


def analyze_cross_asset_correlation(rows: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """53: synchronized cross-asset return correlation, distinct from relative strength."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(rows, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(53, "invalid_request", now), "reason": "rows_policy_time_required"}
    interval, min_assets, min_samples, age = (_int(policy.get(k)) for k in
        ("interval_ms", "min_assets", "min_samples", "max_age_ms"))
    threshold = _num(policy.get("high_average_correlation"), 0.0)
    if None in (interval, min_assets, min_samples, age, threshold) or interval <= 0 or min_assets < 3 or min_samples < 3 or threshold > 1:
        return {**_base(53, "invalid_request", now), "reason": "invalid_correlation_policy"}
    series, sources, ids, avs = {}, set(), set(), []
    for row in rows:
        if not isinstance(row, dict):
            return {**_base(53, "invalid_data", now), "reason": "return_row_must_be_object"}
        inst, src = _str(row.get("instrument_id")), _str(row.get("source_id"))
        stamp, av = _int(row.get("close_time_ms")), _int(row.get("available_at_ms"))
        value, evidence = _num(row.get("return_pct")), _str(row.get("evidence_id"))
        if None in (inst, src, stamp, av, value, evidence) or stamp > now or av < stamp or av > now:
            return {**_base(53, "invalid_data", now), "reason": "invalid_return_observation"}
        bucket = series.setdefault(inst, {})
        if stamp in bucket:
            return {**_base(53, "invalid_data", now), "reason": "duplicate_instrument_timestamp"}
        bucket[stamp] = value; sources.add(src); ids.add(evidence); avs.append(av)
    if len(series) < min_assets:
        return {**_base(53, "partial", now), "reason": "insufficient_asset_coverage"}
    common = set.intersection(*(set(x) for x in series.values()))
    stamps = sorted(common)
    if len(stamps) < min_samples:
        return {**_base(53, "partial", now), "reason": "insufficient_synchronized_samples"}
    if any(set(values) != common for values in series.values()):
        return {**_base(53, "partial", now), "reason": "cross_asset_timestamp_coverage_mismatch"}
    if now-stamps[-1] > age or any(b-a != interval for a, b in zip(stamps, stamps[1:])):
        return {**_base(53, "partial", now), "reason": "correlation_history_stale_or_gapped"}
    instruments, correlations = sorted(series), []
    for i, left in enumerate(instruments):
        for right in instruments[i+1:]:
            corr = _pearson([series[left][t] for t in stamps], [series[right][t] for t in stamps])
            if corr is None:
                return {**_base(53, "partial", now), "reason": "zero_variance_or_invalid_pair"}
            correlations.append(corr)
    avg = mean(correlations)
    return {**_base(53, "available", now), "stance": "neutral",
            "source_id": "synchronized_cross_asset_returns", "source_ids": sorted(sources),
            "evidence_ids": sorted(ids), "available_at_ms": max(avs),
            "instrument_count": len(instruments), "sample_count": len(stamps),
            "average_pairwise_correlation": avg,
            "correlation_regime": "high" if avg >= threshold else "normal_or_low",
            "pair_count": len(correlations), "forecast_generated": False}


def analyze_scheduled_event_window(events: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """54: scheduled event proximity; separate from news sentiment and requires coverage declaration."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(events, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(54, "invalid_request", now), "reason": "events_policy_time_required"}
    instrument = _str(policy.get("instrument_id"))
    before, after, start, end, available, minimum = (_int(policy.get(k)) for k in
        ("window_before_ms", "window_after_ms", "coverage_start_ms", "coverage_end_ms",
         "available_at_ms", "min_coverage_sources"))
    max_age = _int(policy.get("max_age_ms"))
    declared_raw = policy.get("coverage_source_ids")
    if (instrument is None or None in (before, after, start, end, available, minimum)
            or not isinstance(declared_raw, (list, tuple)) or policy.get("coverage_complete") is not True
            or start > now-before or end < now+after or available > now or max_age is None
            or now-available > max_age or minimum < 2):
        return {**_base(54, "partial", now), "reason": "complete_multi_source_calendar_coverage_required"}
    normalized_declared = [_str(x) for x in declared_raw]
    if (any(x is None for x in normalized_declared)
            or len(normalized_declared) != len(set(normalized_declared))):
        return {**_base(54, "invalid_data", now), "reason": "invalid_calendar_coverage_source_ids"}
    declared = set(normalized_declared)
    if len(declared) < minimum:
        return {**_base(54, "partial", now), "reason": "insufficient_calendar_coverage_sources"}
    seen, ids, included, avs = set(), set(), [], [available]
    for row in events:
        if not isinstance(row, dict):
            return {**_base(54, "invalid_data", now), "reason": "event_row_must_be_object"}
        event_id, scope = _str(row.get("event_id")), _str(row.get("instrument_scope"))
        event_time, event_av = _int(row.get("event_time_ms")), _int(row.get("available_at_ms"))
        impact, status, evidence = _str(row.get("impact_level")), _str(row.get("status")), _str(row.get("evidence_id"))
        raw_sources = row.get("source_ids")
        normalized_sources = ([_str(x) for x in raw_sources]
                              if isinstance(raw_sources, (list, tuple)) else [])
        sources = {x for x in normalized_sources if x}
        if (any(x is None for x in normalized_sources)
                or len(normalized_sources) != len(set(normalized_sources))
                or not isinstance(raw_sources, (list, tuple))):
            return {**_base(54, "invalid_data", now), "reason": "invalid_event_source_ids"}
        if (None in (event_id, scope, event_time, event_av, impact, status, evidence)
                or event_id in seen or len(sources) < 2 or not sources.issubset(declared)
                or event_av > now or impact not in {"low", "medium", "high"}
                or status not in {"scheduled", "cancelled"} or evidence in ids):
            return {**_base(54, "invalid_data", now), "reason": "invalid_or_duplicate_calendar_event"}
        seen.add(event_id); ids.add(evidence); avs.append(event_av)
        if scope in {"ALL", instrument} and now-before <= event_time <= now+after and status == "scheduled":
            included.append({"event_id": event_id, "event_time_ms": event_time,
                             "impact_level": impact, "source_ids": sorted(sources)})
    upcoming = sorted((x for x in included if x["event_time_ms"] >= now), key=lambda x: x["event_time_ms"])
    return {**_base(54, "available", now), "stance": "neutral",
            "source_id": "scheduled_event_calendar_context", "source_ids": sorted(declared),
            "evidence_ids": sorted(ids), "event_ids": sorted(seen), "available_at_ms": max(avs),
            "instrument_id": instrument, "window_before_ms": before, "window_after_ms": after,
            "events_in_window": len(included),
            "high_impact_events_in_window": sum(x["impact_level"] == "high" for x in included),
            "nearest_upcoming_event": upcoming[0] if upcoming else None,
            "calendar_coverage_claimed_complete": True,
            "calendar_completeness_independently_proven": False, "news_sentiment_inferred": False}


def coordinate_lessons_1_to_54(lesson_results: Any, *, observed_at_ms: int) -> dict:
    """55: non-voting audit of all 54 lessons; requires lesson 50 audit readiness."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(lesson_results, dict):
        return {**_base(55, "invalid_request", now), "reason": "lesson_results_and_time_required"}
    missing, partial, invalid, no_source, no_evidence = [], [], [], [], []
    evidence_owners, event_owners = {}, {}
    for lesson in range(1, 55):
        raw = lesson_results.get(str(lesson), lesson_results.get(lesson))
        if not isinstance(raw, dict):
            missing.append(lesson); continue
        result = raw.get("result") if isinstance(raw.get("result"), dict) else raw
        so, si = raw.get("status"), result.get("status")
        if so is not None and si is not None and so != si: invalid.append(lesson)
        if (si if si is not None else so or "not_evaluated") not in {"available", "ok"}: partial.append(lesson)
        oo, oi = raw.get("observed_at_ms"), result.get("observed_at_ms")
        ao, ai = raw.get("available_at_ms"), result.get("available_at_ms")
        if ((oo is not None and oi is not None and oo != oi) or (ao is not None and ai is not None and ao != ai)):
            invalid.append(lesson)
        obs, av = _int(oo if oo is not None else oi), _int(ao if ao is not None else ai)
        if obs is None or av is None or obs > now or av > now or av < obs: invalid.append(lesson)
        sources, evidence, events = set(), set(), set()
        for item in (raw, result) if raw is not result else (raw,):
            sid_raw = item.get("source_id")
            if sid_raw is not None:
                sid = _str(sid_raw)
                if sid is None: invalid.append(lesson)
                else: sources.add(sid)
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
    internal, derived = {20, 25, 30, 35, 40, 45, 50, 55}, {48}
    eover = {k: sorted(set(v)) for k, v in evidence_owners.items() if len(set(v)-internal-derived) > 1}
    tover = {k: sorted(set(v)) for k, v in event_owners.items() if len(set(v)-internal-derived) > 1}
    raw50 = lesson_results.get("50", lesson_results.get(50, {}))
    l50 = raw50.get("result", raw50) if isinstance(raw50, dict) else {}
    upstream_ready = isinstance(l50, dict) and l50.get("audit_ready") is True
    ready = not (missing or partial or invalid or no_source or no_evidence or eover or tover) and upstream_ready
    reasons = []
    if missing: reasons.append("LESSON_1_TO_54_MISSING")
    if partial: reasons.append("LESSON_1_TO_54_NOT_AVAILABLE")
    if invalid: reasons.append("LESSON_EVIDENCE_TIME_OR_METADATA_INVALID")
    if no_source: reasons.append("LESSON_SOURCE_IDENTITY_MISSING")
    if no_evidence: reasons.append("LESSON_EVIDENCE_IDENTITY_MISSING")
    if eover or tover: reasons.append("CROSS_LESSON_OVERLAP_REQUIRES_DEDUP")
    if not upstream_ready: reasons.append("LESSON_50_AUDIT_NOT_READY")
    return {**_base(55, "available" if not (missing or partial or invalid or no_source or no_evidence) else "partial", now),
            "available_at_ms": now, "source_id": "storm_genesis_lesson_55_coordinator",
            "source_ids": ["storm_genesis_lesson_55_coordinator"],
            "evidence_ids": ["lesson55:final-audit"], "role": "non_voting_final_audit",
            "independent_vote": False, "required_lessons": 54, "missing_lessons": missing,
            "partial_lessons": partial, "invalid_lessons": sorted(set(invalid)),
            "lessons_without_source_identity": no_source, "lessons_without_evidence_identity": no_evidence,
            "overlap_audit": {"evidence_overlaps": eover, "event_overlaps": tover},
            "lesson_50_audit_ready": upstream_ready, "audit_ready": ready, "reason_codes": reasons,
            "genesis_score": None, "verdict": "UNKNOWN", "affects_radar_membership": False,
            "affects_radar_order": False, "affects_radar_rank": False, "real_orders_enabled": False}


def run_lessons_51_to_55(payload: dict, *, observed_at_ms: int) -> dict:
    now = _int(observed_at_ms)
    if now is None or not isinstance(payload, dict):
        return {"version": VERSION, "status": "invalid_request", "mode": "SHADOW_ONLY",
                "lessons": {}, "genesis_score": None, "verdict": "UNKNOWN", "real_orders_enabled": False}
    lessons = {
        "51": analyze_futures_curve(payload.get("futures_curve"), observed_at_ms=now, policy=payload.get("futures_curve_policy", {})),
        "52": analyze_spot_volume_concentration(payload.get("spot_volume_by_venue"), observed_at_ms=now, policy=payload.get("spot_volume_policy", {})),
        "53": analyze_cross_asset_correlation(payload.get("cross_asset_returns"), observed_at_ms=now, policy=payload.get("cross_asset_policy", {})),
        "54": analyze_scheduled_event_window(payload.get("scheduled_events"), observed_at_ms=now, policy=payload.get("event_calendar_policy", {})),
    }
    upstream = payload.get("lesson_results_1_to_50")
    combined = dict(upstream) if isinstance(upstream, dict) else {}
    combined.update(lessons)
    lessons["55"] = coordinate_lessons_1_to_54(combined, observed_at_ms=now)
    return {"version": VERSION, "status": "shadow_only", "mode": "SHADOW_ONLY", "read_only": True,
            "lessons": lessons, "audit_ready": lessons["55"]["audit_ready"], "genesis_score": None,
            "verdict": "UNKNOWN", "real_orders_enabled": False, "affects_radar_membership": False,
            "affects_radar_order": False, "affects_radar_rank": False}
