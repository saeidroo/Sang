"""Storm Genesis lessons 41-45: liquidation, open interest, book pressure,
aggressor flow, and a final non-voting provenance/readiness audit.
All adapters are deterministic, read-only, and fail closed.
"""
from __future__ import annotations

import math
from statistics import median
from typing import Any

VERSION = "storm-genesis-lessons-41-45-v1"
OK = {"available", "ok"}


def _int(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int) and v > 0:
        return v
    if isinstance(v, float) and math.isfinite(v) and v.is_integer() and v > 0:
        return int(v)
    return None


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


def _base(lesson: int, status: str, now: int | None) -> dict:
    return {"version": VERSION, "lesson": lesson, "status": status,
            "score": None, "stance": "unknown", "observed_at_ms": now,
            "available_at_ms": None, "source_id": None, "source_ids": [],
            "evidence_ids": [], "event_ids": [], "mode": "SHADOW_ONLY",
            "read_only": True, "real_orders_enabled": False}


def analyze_liquidation_pressure(rows: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """Lesson 41: observed forced-liquidation notional by side across venues."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(rows, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(41, "invalid_request", now), "reason": "rows_policy_time_required"}
    instrument, side = _str(policy.get("instrument_id")), policy.get("candidate_side")
    available, age = _int(policy.get("available_at_ms")), _int(policy.get("max_age_ms"))
    min_sources, min_venues = _int(policy.get("min_sources")), _int(policy.get("min_venues"))
    limit = _num(policy.get("max_adverse_notional"))
    if (None in (instrument, available, age, min_sources, min_venues, limit)
            or side not in {"long", "short"} or available > now
            or min_sources < 2 or min_venues < 2 or limit < 0):
        return {**_base(41, "invalid_request", now), "reason": "invalid_liquidation_policy"}
    sources, venues, seen, ids, events, avs, times = set(), set(), set(), [], [], [], []
    long_total = short_total = 0.0
    for row in rows:
        if not isinstance(row, dict):
            return {**_base(41, "invalid_data", now), "reason": "row_must_be_object"}
        src, venue, inst = (_str(row.get(k)) for k in ("source_id", "venue_id", "instrument_id"))
        ts, av = _int(row.get("event_time_ms")), _int(row.get("available_at_ms"))
        event, liquidation_side = _str(row.get("event_id")), row.get("liquidated_side")
        notional = _num(row.get("notional"))
        # A liquidation event reported by two feeds is still one event; reject duplicates globally.
        key = event
        if (None in (src, venue, inst, ts, av, event, notional)
                or inst != instrument or liquidation_side not in {"long", "short"}
                or ts > now or av > now or av < ts or notional <= 0 or key in seen):
            return {**_base(41, "invalid_data", now), "reason": "invalid_or_duplicate_liquidation"}
        seen.add(key); sources.add(src); venues.add(venue); times.append(ts); avs.append(av)
        if liquidation_side == "long":
            long_total += notional
            if not math.isfinite(long_total):
                return {**_base(41, "invalid_data", now), "reason": "liquidation_notional_sum_overflow"}
        else:
            short_total += notional
            if not math.isfinite(short_total):
                return {**_base(41, "invalid_data", now), "reason": "liquidation_notional_sum_overflow"}
        ids.append(_str(row.get("evidence_id")) or f"liquidation:{src}:{event}")
        events.append(event)
    if available < max(avs, default=0):
        return {**_base(41, "invalid_data", now), "reason": "policy_availability_predates_rows"}
    if (len(sources) < min_sources or len(venues) < min_venues or not times
            or now-max(times) > age):
        return {**_base(41, "partial", now), "reason": "liquidation_coverage_or_freshness_failed"}
    adverse = long_total if side == "long" else short_total
    return {**_base(41, "available", now),
            "stance": "contradicts" if adverse > limit else "neutral",
            "source_id": "multi_venue_liquidation_tape", "source_ids": sorted(sources),
            "available_at_ms": available, "evidence_ids": sorted(set(ids)),
            "event_ids": sorted(set(events)), "instrument_id": instrument,
            "candidate_side": side, "long_liquidation_notional": long_total,
            "short_liquidation_notional": short_total, "candidate_side_liquidation_notional": adverse,
            "source_count": len(sources), "venue_count": len(venues),
            "observed_forced_liquidations_only": True}


def analyze_open_interest_regime(rows: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """Lesson 42: open-interest change regime; not a standalone directional signal."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(rows, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(42, "invalid_request", now), "reason": "rows_policy_time_required"}
    instrument = _str(policy.get("instrument_id"))
    available, age = _int(policy.get("available_at_ms")), _int(policy.get("max_age_ms"))
    min_sources = _int(policy.get("min_sources"))
    threshold = _num(policy.get("min_abs_change_pct"))
    if None in (instrument, available, age, min_sources, threshold) or available > now or min_sources < 2 or threshold < 0:
        return {**_base(42, "invalid_request", now), "reason": "invalid_open_interest_policy"}
    sources, ids, times, avs, seen, changes, current_values = set(), [], [], [], set(), [], []
    for row in rows:
        if not isinstance(row, dict):
            return {**_base(42, "invalid_data", now), "reason": "row_must_be_object"}
        src, inst = _str(row.get("source_id")), _str(row.get("instrument_id"))
        ts, av = _int(row.get("snapshot_time_ms")), _int(row.get("available_at_ms"))
        previous, current = _num(row.get("previous_open_interest")), _num(row.get("open_interest"))
        key = (src, ts)
        if (None in (src, inst, ts, av, previous, current) or inst != instrument
                or ts > now or av > now or av < ts or previous <= 0 or current <= 0 or key in seen):
            return {**_base(42, "invalid_data", now), "reason": "invalid_or_duplicate_oi_snapshot"}
        seen.add(key); sources.add(src); times.append(ts); avs.append(av)
        change_value = (current / previous - 1.0) * 100.0
        if not math.isfinite(change_value):
            return {**_base(42, "invalid_data", now), "reason": "non_finite_open_interest_change"}
        changes.append(change_value)
        current_values.append(current)
        ids.append(_str(row.get("evidence_id")) or f"open-interest:{src}:{ts}")
    if available < max(avs, default=0):
        return {**_base(42, "invalid_data", now), "reason": "policy_availability_predates_rows"}
    if len(sources) < min_sources or not changes or now-max(times) > age:
        return {**_base(42, "partial", now), "reason": "oi_coverage_or_freshness_failed"}
    change = float(median(changes))
    median_oi = float(median(current_values))
    if not math.isfinite(change) or not math.isfinite(median_oi):
        return {**_base(42, "invalid_data", now), "reason": "non_finite_open_interest_median"}
    regime = "expanding" if change >= threshold else "contracting" if change <= -threshold else "stable"
    return {**_base(42, "available", now), "stance": "neutral",
            "source_id": "multi_source_open_interest", "source_ids": sorted(sources),
            "available_at_ms": available, "evidence_ids": sorted(set(ids)),
            "instrument_id": instrument, "median_open_interest_change_pct": change,
            "median_open_interest": median_oi,
            "open_interest_regime": regime, "source_count": len(sources),
            "directional_vote": False}


def analyze_order_book_pressure(rows: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """Lesson 43: persistent multi-level bid/ask depth imbalance, separate from recovery."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(rows, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(43, "invalid_request", now), "reason": "rows_policy_time_required"}
    instrument = _str(policy.get("instrument_id"))
    available, age = _int(policy.get("available_at_ms")), _int(policy.get("max_age_ms"))
    minimum, threshold = _int(policy.get("min_snapshots")), _num(policy.get("min_abs_imbalance"))
    side = policy.get("candidate_side")
    if (None in (instrument, available, age, minimum, threshold) or available > now
            or minimum < 2 or threshold < 0 or side not in {"long", "short"}):
        return {**_base(43, "invalid_request", now), "reason": "invalid_order_book_policy"}
    sources, ids, times, avs, seen, values = set(), [], [], [], set(), []
    for row in rows:
        if not isinstance(row, dict):
            return {**_base(43, "invalid_data", now), "reason": "row_must_be_object"}
        src, inst = _str(row.get("source_id")), _str(row.get("instrument_id"))
        ts, av = _int(row.get("snapshot_time_ms")), _int(row.get("available_at_ms"))
        bid, ask = _num(row.get("bid_depth")), _num(row.get("ask_depth"))
        key = (src, ts)
        if (None in (src, inst, ts, av, bid, ask) or inst != instrument
                or ts > now or av > now or av < ts or bid < 0 or ask < 0
                or not math.isfinite(bid + ask) or bid + ask <= 0 or key in seen):
            return {**_base(43, "invalid_data", now), "reason": "invalid_or_duplicate_book_snapshot"}
        seen.add(key); sources.add(src); times.append(ts); avs.append(av)
        imbalance_value = (bid - ask) / (bid + ask)
        if not math.isfinite(imbalance_value):
            return {**_base(43, "invalid_data", now), "reason": "non_finite_order_book_imbalance"}
        values.append(imbalance_value)
        ids.append(_str(row.get("evidence_id")) or f"book-pressure:{src}:{ts}")
    if available < max(avs, default=0):
        return {**_base(43, "invalid_data", now), "reason": "policy_availability_predates_rows"}
    if len(values) < minimum or now-max(times) > age:
        return {**_base(43, "partial", now), "reason": "book_snapshot_coverage_or_freshness_failed"}
    imbalance = float(median(values))
    aligned = imbalance if side == "long" else -imbalance
    stance = "supports" if aligned >= threshold else "contradicts" if aligned <= -threshold else "neutral"
    return {**_base(43, "available", now), "stance": stance,
            "source_id": "multi_snapshot_order_book_depth", "source_ids": sorted(sources),
            "available_at_ms": available, "evidence_ids": sorted(set(ids)),
            "instrument_id": instrument, "candidate_side": side,
            "median_bid_ask_imbalance": imbalance, "side_aligned_imbalance": aligned,
            "snapshot_count": len(values), "persistence_is_snapshot_median": True}


def analyze_aggressor_flow(rows: Any, *, observed_at_ms: int, policy: dict) -> dict:
    """Lesson 44: signed taker flow from unique trades; no inferred or duplicated prints."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(rows, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(44, "invalid_request", now), "reason": "rows_policy_time_required"}
    instrument, side = _str(policy.get("instrument_id")), policy.get("candidate_side")
    available, age = _int(policy.get("available_at_ms")), _int(policy.get("max_age_ms"))
    minimum, threshold = _int(policy.get("min_trades")), _num(policy.get("min_abs_imbalance"))
    if (None in (instrument, available, age, minimum, threshold) or available > now
            or minimum < 2 or threshold < 0 or side not in {"long", "short"}):
        return {**_base(44, "invalid_request", now), "reason": "invalid_aggressor_flow_policy"}
    sources, ids, times, avs, seen, buy, sell = set(), [], [], [], set(), 0.0, 0.0
    for row in rows:
        if not isinstance(row, dict):
            return {**_base(44, "invalid_data", now), "reason": "row_must_be_object"}
        src, inst, trade = (_str(row.get(k)) for k in ("source_id", "instrument_id", "trade_id"))
        ts, av = _int(row.get("trade_time_ms")), _int(row.get("available_at_ms"))
        notional, aggressor = _num(row.get("notional")), row.get("aggressor_side")
        # The same exchange trade repeated by multiple feeds must not be double-counted.
        key = trade
        if (None in (src, inst, trade, ts, av, notional) or inst != instrument
                or aggressor not in {"buy", "sell"} or ts > now or av > now
                or av < ts or notional <= 0 or key in seen):
            return {**_base(44, "invalid_data", now), "reason": "invalid_or_duplicate_trade"}
        seen.add(key); sources.add(src); times.append(ts); avs.append(av)
        if aggressor == "buy":
            buy += notional
            if not math.isfinite(buy):
                return {**_base(44, "invalid_data", now), "reason": "aggressor_notional_sum_overflow"}
        else:
            sell += notional
            if not math.isfinite(sell):
                return {**_base(44, "invalid_data", now), "reason": "aggressor_notional_sum_overflow"}
        ids.append(_str(row.get("evidence_id")) or f"aggressor:{src}:{trade}")
    if available < max(avs, default=0):
        return {**_base(44, "invalid_data", now), "reason": "policy_availability_predates_rows"}
    if len(seen) < minimum or now-max(times) > age:
        return {**_base(44, "partial", now), "reason": "trade_sample_or_freshness_failed"}
    total = buy + sell
    if not math.isfinite(total) or total <= 0:
        return {**_base(44, "invalid_data", now), "reason": "aggressor_notional_total_overflow"}
    imbalance = (buy - sell) / total
    aligned = imbalance if side == "long" else -imbalance
    if not math.isfinite(imbalance) or not math.isfinite(aligned):
        return {**_base(44, "invalid_data", now), "reason": "non_finite_aggressor_imbalance"}
    stance = "supports" if aligned >= threshold else "contradicts" if aligned <= -threshold else "neutral"
    return {**_base(44, "available", now), "stance": stance,
            "source_id": "observed_aggressor_trade_flow", "source_ids": sorted(sources),
            "available_at_ms": available, "evidence_ids": sorted(set(ids)),
            "instrument_id": instrument, "candidate_side": side,
            "buy_aggressor_notional": buy, "sell_aggressor_notional": sell,
            "net_aggressor_imbalance": imbalance, "side_aligned_imbalance": aligned,
            "trade_count": len(seen), "unique_trade_ids_required": True}


def coordinate_lessons_1_to_44(lesson_results: Any, *, observed_at_ms: int) -> dict:
    """Lesson 45: non-voting completeness, identity, time, overlap and upstream gate audit."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(lesson_results, dict):
        return {**_base(45, "invalid_request", now), "reason": "lesson_results_and_time_required"}
    missing, partial, bad_time, bad_identity, no_source, no_evidence = [], [], [], [], [], []
    owners, event_owners, provenance = {}, {}, {}
    for lesson in range(1, 45):
        raw = lesson_results.get(str(lesson), lesson_results.get(lesson))
        if not isinstance(raw, dict):
            missing.append(lesson)
            provenance[str(lesson)] = {"source_ids": [], "observed_at_ms": None,
                "available_at_ms": None, "evidence_ids": [], "event_ids": []}
            continue
        result = raw.get("result") if isinstance(raw.get("result"), dict) else raw
        status_outer, status_inner = raw.get("status"), result.get("status")
        conflict = result is not raw and status_outer is not None and status_inner is not None and status_outer != status_inner
        status = "invalid_data" if conflict else status_inner if status_inner is not None else status_outer or "not_evaluated"
        obs_outer, obs_inner = raw.get("observed_at_ms"), result.get("observed_at_ms")
        av_outer, av_inner = raw.get("available_at_ms"), result.get("available_at_ms")
        time_conflict = ((obs_outer is not None and obs_inner is not None and obs_outer != obs_inner)
                         or (av_outer is not None and av_inner is not None and av_outer != av_inner))
        obs = _int(obs_outer if obs_outer is not None else obs_inner)
        av = _int(av_outer if av_outer is not None else av_inner)
        if status not in OK: partial.append(lesson)
        if conflict or time_conflict or obs is None or av is None or obs > now or av > now:
            bad_time.append(lesson)
        containers = (raw, result) if result is not raw else (raw,)
        sources, evidence, events = set(), set(), set()
        identity_invalid = False
        for item in containers:
            sid_raw = item.get("source_id")
            sid = _str(sid_raw)
            if sid_raw is not None and sid is None:
                identity_invalid = True
            if sid: sources.add(sid)
            for field, target in (("source_ids", sources),
                                  ("evidence_ids", evidence), ("event_ids", events)):
                values = item.get(field, [])
                if field in item and not isinstance(values, (list, tuple)):
                    identity_invalid = True
                    continue
                cleaned = [_str(value) for value in values]
                valid = [value for value in cleaned if value is not None]
                if any(value is None for value in cleaned) or len(valid) != len(set(valid)):
                    identity_invalid = True
                target.update(valid)
        if identity_invalid:
            bad_identity.append(lesson)
            partial.append(lesson)
        if not sources: no_source.append(lesson)
        if not evidence: no_evidence.append(lesson)
        provenance[str(lesson)] = {"source_ids": sorted(sources), "observed_at_ms": obs,
            "available_at_ms": av, "evidence_ids": sorted(evidence), "event_ids": sorted(events)}
        for value in evidence: owners.setdefault(value, []).append(lesson)
        for value in events: event_owners.setdefault(value, []).append(lesson)
    # Internal coordinators/checkpoints may carry their own IDs, but their IDs
    # are not market observations and are excluded from cross-lesson duplication.
    internal = {20, 25, 30, 35, 40}
    overlaps = {k: sorted(set(v)) for k, v in owners.items() if len(set(v)-internal) > 1}
    event_overlaps = {k: sorted(set(v)) for k, v in event_owners.items() if len(set(v)-internal) > 1}
    l40_raw = lesson_results.get("40", lesson_results.get(40, {}))
    l40 = l40_raw.get("result", l40_raw) if isinstance(l40_raw, dict) else {}
    upstream_ready = isinstance(l40, dict) and l40.get("vote_ready") is True
    ready = not (missing or partial or bad_time or bad_identity or no_source or no_evidence or overlaps or event_overlaps) and upstream_ready
    reasons = []
    if missing: reasons.append("LESSON_1_TO_44_MISSING")
    if partial: reasons.append("LESSON_1_TO_44_NOT_AVAILABLE")
    if bad_time: reasons.append("LESSON_EVIDENCE_TIME_INVALID")
    if bad_identity: reasons.append("LESSON_EVIDENCE_IDENTITY_MALFORMED_OR_DUPLICATED")
    if no_source: reasons.append("LESSON_SOURCE_IDENTITY_MISSING")
    if no_evidence: reasons.append("LESSON_EVIDENCE_IDENTITY_MISSING")
    if overlaps or event_overlaps: reasons.append("CROSS_LESSON_EVIDENCE_OVERLAP")
    if not upstream_ready: reasons.append("LESSON_40_COORDINATOR_NOT_READY")
    return {**_base(45, "available" if not (missing or partial or bad_time or no_source or no_evidence) else "partial", now),
            "available_at_ms": now, "source_id": "storm_genesis_lesson_45_coordinator",
            "source_ids": ["storm_genesis_lesson_45_coordinator"],
            "evidence_ids": ["lesson45:final-audit"], "role": "non_voting_final_audit",
            "independent_vote": False, "required_lessons": 44, "missing_lessons": missing,
            "partial_lessons": partial, "time_invalid_lessons": sorted(set(bad_time)), "identity_invalid_lessons": sorted(set(bad_identity)),
            "lessons_without_source_identity": no_source,
            "lessons_without_evidence_identity": no_evidence,
            "overlap_audit": {"evidence_overlaps": overlaps, "event_overlaps": event_overlaps,
                              "deduplication_required": bool(overlaps or event_overlaps)},
            "lesson_40_coordinator_ready": upstream_ready, "audit_ready": ready,
            "reason_codes": reasons, "genesis_score": None, "verdict": "UNKNOWN",
            "affects_radar_membership": False, "affects_radar_order": False,
            "affects_radar_rank": False, "real_orders_enabled": False}


def run_lessons_41_to_45(payload: dict, *, observed_at_ms: int) -> dict:
    """Run lessons 41-44 from explicit observations, then audit lessons 1-44."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(payload, dict):
        return {"version": VERSION, "status": "invalid_request", "mode": "SHADOW_ONLY",
                "lessons": {}, "genesis_score": None, "verdict": "UNKNOWN"}
    lessons = {
        "41": analyze_liquidation_pressure(payload.get("liquidation_events"), observed_at_ms=now,
                policy=payload.get("liquidation_policy", {})),
        "42": analyze_open_interest_regime(payload.get("open_interest_snapshots"), observed_at_ms=now,
                policy=payload.get("open_interest_policy", {})),
        "43": analyze_order_book_pressure(payload.get("order_book_snapshots"), observed_at_ms=now,
                policy=payload.get("order_book_policy", {})),
        "44": analyze_aggressor_flow(payload.get("aggressor_trades"), observed_at_ms=now,
                policy=payload.get("aggressor_flow_policy", {})),
    }
    combined = dict(payload.get("lesson_results_1_to_40", {})) if isinstance(payload.get("lesson_results_1_to_40"), dict) else {}
    combined.update({k: v for k, v in lessons.items()})
    lessons["45"] = coordinate_lessons_1_to_44(combined, observed_at_ms=now)
    return {"version": VERSION, "status": "shadow_only", "mode": "SHADOW_ONLY",
            "read_only": True, "lessons": lessons, "audit_ready": lessons["45"]["audit_ready"],
            "genesis_score": None, "verdict": "UNKNOWN", "real_orders_enabled": False,
            "affects_radar_membership": False, "affects_radar_order": False,
            "affects_radar_rank": False}
