"""Storm Genesis lessons 26-30: daily-candle learning, volatility persistence,
cross-sectional strength, candidate exposure risk, and 1-29 integration audit.

All functions are deterministic, read-only, point-in-time, and SHADOW_ONLY.
No function creates a trade instruction, score, or live-order side effect.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any

VERSION = "storm-genesis-market-dynamics-v1"


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, float) and math.isfinite(value) and value.is_integer() and value > 0:
        return int(value)
    if isinstance(value, str):
        try:
            parsed = int(value.strip(), 10)
            return parsed if parsed > 0 else None
        except (ValueError, TypeError, OverflowError):
            return None
    return None


def _num(value: Any, *, minimum: float | None = None) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        return None
    return result


def _str(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _base(lesson: int, status: str, now: int | None) -> dict:
    return {
        "version": VERSION, "lesson": lesson, "status": status,
        "score": None, "stance": "unknown", "observed_at_ms": now,
        "available_at_ms": None, "source_id": None, "source_ids": [],
        "evidence_ids": [], "event_ids": [], "read_only": True,
        "real_orders_enabled": False,
    }


def evaluate_previous_day_candle_learning(
    training: Any, daily_candles: Any, *, observed_at_ms: int,
) -> dict:
    """Lesson 26: validate learned candle rules against closed daily OHLCV.

    This is a provenance/coverage adapter, not a pattern-profit classifier.
    Rule IDs and daily candle observations remain separate evidence families.
    """
    now = _int(observed_at_ms)
    if now is None or not isinstance(training, dict) or not isinstance(daily_candles, dict):
        return {**_base(26, "invalid_request", now),
                "reason": "training_and_daily_candle_objects_required"}
    train_source = _str(training.get("source_id"))
    train_available = _int(training.get("available_at_ms"))
    rules = training.get("trained_rules")
    daily_source = _str(daily_candles.get("source_id"))
    daily_available = _int(daily_candles.get("available_at_ms"))
    as_of = _int(daily_candles.get("as_of_ms"))
    timezone = _str(daily_candles.get("timezone"))
    bars = daily_candles.get("bars")
    if (training.get("status") != "available" or train_source is None
            or train_available is None or train_available > now
            or not isinstance(rules, (list, tuple)) or not rules
            or daily_candles.get("status") != "available" or daily_source is None
            or daily_available is None or daily_available > now
            or as_of is None or as_of > now or timezone is None
            or daily_candles.get("fully_closed") is not True
            or not isinstance(bars, (list, tuple)) or not bars):
        return {**_base(26, "partial", now),
                "reason": "trained_rules_and_closed_daily_candles_with_provenance_required"}
    rule_ids = []
    for rule in rules:
        if not isinstance(rule, dict) or _str(rule.get("rule_id")) is None:
            return {**_base(26, "invalid_data", now), "reason": "invalid_trained_rule"}
        rule_ids.append(rule["rule_id"].strip())
    if len(set(rule_ids)) != len(rule_ids):
        return {**_base(26, "invalid_data", now), "reason": "duplicate_trained_rule_id"}
    normalized = []
    seen = set()
    for row in bars:
        if not isinstance(row, dict):
            return {**_base(26, "invalid_data", now), "reason": "daily_bar_must_be_object"}
        op, hi, lo, cl = (_num(row.get(k), minimum=0.0)
                          for k in ("open", "high", "low", "close"))
        opened, closed, available = (_int(row.get(k))
                                     for k in ("open_time_ms", "close_time_ms", "available_at_ms"))
        evidence_id = _str(row.get("evidence_id"))
        if (None in (op, hi, lo, cl, opened, closed, available, evidence_id)
                or min(op, hi, lo, cl) <= 0 or hi < max(op, cl, lo)
                or lo > min(op, cl, hi) or closed <= opened
                or closed > now or available < closed or available > now
                or opened in seen):
            return {**_base(26, "invalid_data", now),
                    "reason": "daily_ohlc_time_or_identity_invalid"}
        seen.add(opened)
        span = hi - lo
        normalized.append({
            "evidence_id": evidence_id, "open_time_ms": opened,
            "close_time_ms": closed, "direction": "bullish" if cl > op
            else "bearish" if cl < op else "doji",
            "body_to_range": abs(cl-op)/span if span > 0 else 0.0,
        })
    normalized.sort(key=lambda item: item["open_time_ms"])
    if any(a["open_time_ms"] >= b["open_time_ms"]
           for a, b in zip(normalized, normalized[1:])):
        return {**_base(26, "invalid_data", now), "reason": "daily_bars_not_chronological"}
    return {
        **_base(26, "available", now), "stance": "neutral",
        "available_at_ms": max(train_available, daily_available),
        "source_ids": sorted({train_source, daily_source}),
        "evidence_ids": sorted({row["evidence_id"] for row in normalized}),
        "trained_rule_ids": sorted(set(rule_ids)),
        "trained_rule_count": len(set(rule_ids)),
        "daily_bar_count": len(normalized),
        "daily_candle_observations": normalized,
        "training_and_market_evidence_separate": True,
        "pattern_profitability_inferred": False,
    }


def analyze_volatility_clustering(
    returns: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """Lesson 27: measure persistence in absolute returns without forecasting."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(returns, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(27, "invalid_request", now), "reason": "returns_and_policy_required"}
    source = _str(policy.get("source_id"))
    instrument = _str(policy.get("instrument_id"))
    interval = _int(policy.get("interval_ms"))
    min_count = _int(policy.get("min_samples"))
    max_age = _int(policy.get("max_age_ms"))
    threshold = _num(policy.get("high_persistence_threshold"), minimum=0.0)
    if None in (source, instrument, interval, min_count, max_age, threshold) or threshold > 1:
        return {**_base(27, "invalid_request", now), "reason": "explicit_volatility_policy_required"}
    if min_count < 3:
        return {**_base(27, "invalid_request", now),
                "reason": "min_samples_must_be_at_least_three"}
    rows, seen, evidence_seen = [], set(), set()
    for row in returns:
        if not isinstance(row, dict):
            return {**_base(27, "invalid_data", now), "reason": "return_row_must_be_object"}
        stamp = _int(row.get("close_time_ms"))
        available = _int(row.get("available_at_ms"))
        value = _num(row.get("return_pct"))
        row_source = _str(row.get("source_id"))
        row_instrument = _str(row.get("instrument_id"))
        evidence_id = _str(row.get("evidence_id"))
        if (stamp is None or available is None or value is None
                or available < stamp or available > now or stamp > now
                or stamp in seen
                or (row_source is not None and row_source != source)
                or (row_instrument is not None and row_instrument != instrument)
                or (evidence_id is not None and evidence_id in evidence_seen)):
            return {**_base(27, "invalid_data", now),
                    "reason": "invalid_duplicate_or_cross_identity_return_observation"}
        seen.add(stamp)
        if evidence_id is not None:
            evidence_seen.add(evidence_id)
        rows.append((stamp, available, value, evidence_id))
    rows.sort(key=lambda item: item[0])
    if len(rows) < min_count or now - rows[-1][0] > max_age:
        return {**_base(27, "insufficient_data", now),
                "reason": "insufficient_or_stale_return_history"}
    if any(b[0]-a[0] != interval for a, b in zip(rows, rows[1:])):
        return {**_base(27, "partial", now),
                "reason": "return_series_gap_or_interval_mismatch"}
    magnitudes = [abs(row[2]) for row in rows]
    left, right = magnitudes[:-1], magnitudes[1:]
    mean_left, mean_right = math.fsum(left)/len(left), math.fsum(right)/len(right)
    numerator = math.fsum((a-mean_left)*(b-mean_right) for a, b in zip(left, right))
    denominator = math.sqrt(
        math.fsum((a-mean_left)**2 for a in left)
        * math.fsum((b-mean_right)**2 for b in right)
    )
    persistence = numerator/denominator if denominator > 0 else None
    if persistence is not None and not math.isfinite(persistence):
        return {**_base(27, "invalid_data", now), "reason": "non_finite_persistence"}
    high_persistence = persistence is not None and persistence >= threshold
    state = ("not_measurable" if persistence is None else
             "high_volatility_clustering" if high_persistence else
             "low_or_mixed_persistence")
    # Volatility persistence is risk context, never a directional market vote.
    return {
        **_base(27, "available", now), "stance": "neutral",
        "source_id": source, "source_ids": [source],
        "available_at_ms": max(row[1] for row in rows),
        "evidence_ids": [
            row[3] or f"vol-cluster:{instrument}:{row[0]}" for row in rows
        ],
        "instrument_id": instrument, "sample_count": len(rows),
        "lag1_abs_return_correlation": persistence,
        "volatility_persistence_state": state,
        "high_volatility_risk_flag": high_persistence,
        "identity_binding": "policy_scoped_series",
        "row_identity_verified": all(
            isinstance(item, dict)
            and _str(item.get("source_id")) == source
            and _str(item.get("instrument_id")) == instrument
            for item in returns
        ),
        "directional_interpretation": False,
        "risk_context_only": True,
        "forecast_generated": False,
    }


def analyze_cross_sectional_strength(
    observations: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """Lesson 28: compare equal-horizon returns inside an attested historical universe.

    The caller's legacy survivorship_controlled boolean is deliberately ignored.
    A source-attested member manifest must match the complete observation cohort.
    The manifest is consistency-checked here, but its publisher is not cryptographically
    authenticated by this function; that limitation is explicit in the output.
    """
    now = _int(observed_at_ms)
    if now is None or not isinstance(observations, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(28, "invalid_request", now),
                "reason": "observations_and_policy_required"}

    min_assets = _int(policy.get("min_assets"))
    max_age = _int(policy.get("max_age_ms"))
    threshold = _num(policy.get("relative_strength_threshold_pct"), minimum=0.0)
    snapshot = _int(policy.get("snapshot_time_ms"))
    candidate = _str(policy.get("candidate_instrument_id"))
    if (None in (min_assets, max_age, threshold, snapshot, candidate)
            or min_assets < 3 or threshold <= 0):
        return {**_base(28, "invalid_request", now),
                "reason": "explicit_peer_cohort_policy_required"}

    manifest = policy.get("universe_manifest")
    if not isinstance(manifest, dict):
        return {
            **_base(28, "partial", now),
            "reason": "historical_universe_manifest_required",
            "survivorship_control_status": "missing_manifest",
            "legacy_boolean_ignored": "survivorship_controlled",
        }

    universe_id = _str(manifest.get("universe_id"))
    manifest_source = _str(manifest.get("source_id"))
    manifest_evidence = _str(manifest.get("evidence_id"))
    membership_rule = _str(manifest.get("membership_rule"))
    attestation_type = _str(manifest.get("attestation_type"))
    manifest_snapshot = _int(manifest.get("snapshot_time_ms"))
    manifest_available = _int(manifest.get("available_at_ms"))
    members_raw = manifest.get("member_instrument_ids")
    declared_count = _int(manifest.get("member_count"))
    if (None in (universe_id, manifest_source, manifest_evidence, membership_rule,
                 attestation_type, manifest_snapshot, manifest_available, declared_count)
            or not isinstance(members_raw, (list, tuple)) or not members_raw):
        return {
            **_base(28, "partial", now),
            "reason": "universe_manifest_fields_incomplete",
            "survivorship_control_status": "incomplete_manifest",
        }

    members = []
    for value in members_raw:
        member = _str(value)
        if member is None:
            return {**_base(28, "invalid_data", now),
                    "reason": "universe_manifest_contains_invalid_member"}
        members.append(member)
    if len(set(members)) != len(members):
        return {**_base(28, "invalid_data", now),
                "reason": "universe_manifest_contains_duplicate_members"}
    members = sorted(members)
    if declared_count != len(members):
        return {**_base(28, "invalid_data", now),
                "reason": "universe_manifest_member_count_mismatch"}
    if (manifest_snapshot != snapshot or manifest_snapshot > now
            or manifest_available < manifest_snapshot or manifest_available > now
            or now - manifest_snapshot > max_age):
        return {**_base(28, "partial", now),
                "reason": "universe_manifest_snapshot_or_availability_invalid",
                "survivorship_control_status": "manifest_time_unverified"}
    if manifest.get("completeness_attested") is not True:
        return {
            **_base(28, "partial", now),
            "reason": "source_completeness_attestation_required",
            "survivorship_control_status": "completeness_not_attested",
            "universe_id": universe_id,
        }
    if len(members) < min_assets or candidate not in set(members):
        return {
            **_base(28, "partial", now),
            "reason": "candidate_or_minimum_manifest_coverage_missing",
            "universe_id": universe_id,
            "universe_member_count": len(members),
        }

    window_start = _int(policy.get("return_window_start_ms"))
    window_end = _int(policy.get("return_window_end_ms"))
    window_ms = _int(policy.get("return_window_ms"))
    if None in (window_start, window_end, window_ms):
        return {
            **_base(28, "partial", now),
            "reason": "common_return_window_metadata_required",
            "universe_id": universe_id,
        }
    if (window_start >= window_end or window_end != snapshot
            or window_end - window_start != window_ms):
        return {
            **_base(28, "invalid_data", now),
            "reason": "policy_return_window_is_inconsistent",
            "universe_id": universe_id,
        }

    member_set = set(members)
    valid, ids, sources, evidence_ids = [], set(), {manifest_source}, {manifest_evidence}
    missing_row_metadata = []
    mixed_window_members = []
    for row in observations:
        if not isinstance(row, dict):
            return {**_base(28, "invalid_data", now),
                    "reason": "peer_row_must_be_object"}
        instrument = _str(row.get("instrument_id"))
        source = _str(row.get("source_id"))
        stamp = _int(row.get("snapshot_time_ms"))
        available = _int(row.get("available_at_ms"))
        value = _num(row.get("return_pct"))
        evidence_id = _str(row.get("evidence_id"))
        row_window_start = _int(row.get("return_window_start_ms"))
        row_window_end = _int(row.get("return_window_end_ms"))

        if instrument is None or instrument not in member_set:
            return {**_base(28, "invalid_data", now),
                    "reason": "peer_observation_not_in_attested_universe"}
        if instrument in ids:
            return {**_base(28, "invalid_data", now),
                    "reason": "duplicate_peer_instrument"}
        ids.add(instrument)
        if (stamp is None or stamp != snapshot or available is None
                or available < snapshot or available > now
                or now - stamp > max_age or value is None):
            return {
                **_base(28, "partial", now),
                "reason": "peer_snapshot_or_availability_unverified",
                "universe_id": universe_id,
            }
        if value <= -100.0:
            return {**_base(28, "invalid_data", now),
                    "reason": "spot_price_return_cannot_be_at_or_below_minus_100_pct",
                    "instrument_id": instrument}
        if source is None or evidence_id is None:
            missing_row_metadata.append(instrument)
            continue
        if evidence_id in evidence_ids:
            return {**_base(28, "invalid_data", now),
                    "reason": "duplicate_peer_or_manifest_evidence_id"}
        if row_window_start is None or row_window_end is None:
            missing_row_metadata.append(instrument)
            continue
        if row_window_start != window_start or row_window_end != window_end:
            mixed_window_members.append(instrument)
            continue
        sources.add(source)
        evidence_ids.add(evidence_id)
        valid.append((instrument, source, stamp, available, value, evidence_id))

    missing_members = sorted(member_set - ids)
    if missing_members or missing_row_metadata or mixed_window_members:
        return {
            **_base(28, "partial", now),
            "reason": (
                "historical_universe_observation_coverage_incomplete"
                if missing_members else
                "peer_return_window_metadata_missing"
                if missing_row_metadata else
                "mixed_return_windows_not_comparable"
            ),
            "universe_id": universe_id,
            "universe_member_count": len(members),
            "observed_member_count": len(ids),
            "missing_member_ids": missing_members,
            "missing_return_metadata_member_ids": sorted(missing_row_metadata),
            "mixed_return_window_member_ids": sorted(mixed_window_members),
            "survivorship_control_status": "manifest_coverage_not_complete",
            "stance": "unknown",
        }
    if len(valid) != len(members) or len(valid) < min_assets:
        return {
            **_base(28, "partial", now),
            "reason": "candidate_or_minimum_peer_coverage_missing",
            "universe_id": universe_id,
            "universe_member_count": len(members),
            "observed_member_count": len(valid),
        }

    candidate_row = next((row for row in valid if row[0] == candidate), None)
    if candidate_row is None:
        return {**_base(28, "partial", now),
                "reason": "candidate_observation_missing",
                "universe_id": universe_id}
    peers = sorted(row[4] for row in valid if row[0] != candidate)
    middle = len(peers) // 2
    median_peer = (peers[middle] if len(peers) % 2 else
                   peers[middle - 1] / 2.0 + peers[middle] / 2.0)
    candidate_return = candidate_row[4]
    relative = candidate_return - median_peer
    if not math.isfinite(median_peer) or not math.isfinite(relative):
        return {**_base(28, "invalid_data", now),
                "reason": "cross_sectional_strength_overflow",
                "universe_id": universe_id}
    stance = ("supports" if relative >= threshold else
              "contradicts" if relative <= -threshold else "neutral")

    # This digest makes the exact manifest membership replayable. It does not
    # authenticate the archive/provider or prove that an upstream index was honest.
    manifest_canonical = {
        "universe_id": universe_id,
        "source_id": manifest_source,
        "snapshot_time_ms": snapshot,
        "member_instrument_ids": members,
        "membership_rule": membership_rule,
    }
    manifest_hash = hashlib.sha256(
        json.dumps(manifest_canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    return {
        **_base(28, "available", now), "stance": stance,
        "source_ids": sorted(sources),
        "source_id": next(iter(sources)) if len(sources) == 1 else None,
        "available_at_ms": max(
            manifest_available, *(row[3] for row in valid)
        ),
        "evidence_ids": sorted(evidence_ids),
        "candidate_instrument_id": candidate,
        "candidate_return_pct": candidate_return,
        "peer_median_return_pct": median_peer,
        "relative_strength_pct": relative,
        "peer_count": len(valid) - 1,
        "snapshot_time_ms": snapshot,
        "return_window_start_ms": window_start,
        "return_window_end_ms": window_end,
        "return_window_ms": window_ms,
        "return_window_verified": True,
        "universe_id": universe_id,
        "universe_member_count": len(members),
        "observed_member_count": len(valid),
        "cohort_coverage_ratio": len(valid) / len(members),
        "manifest_membership_sha256": manifest_hash,
        "manifest_membership_consistent": True,
        "source_completeness_attested": True,
        "survivorship_bias_controlled": True,
        "survivorship_control_level": "source_attested_archive_cohort_consistency",
        "survivorship_control_status": "source_attested_manifest_and_full_member_coverage",
        "full_historical_listing_universe_independently_proven": False,
        "attestation_type": attestation_type,
        "source_attestation_cryptographically_authenticated": False,
        "independent_source_authentication": False,
        "legacy_boolean_ignored": "survivorship_controlled",
        "candidate_rank_within_cohort": (
            1 + sum(1 for row in valid if row[4] > candidate_return)
        ),
        "candidate_percentile_within_cohort": (
            100.0 * sum(1 for row in valid if row[4] <= candidate_return) / len(valid)
        ),
    }

def analyze_candidate_exposure_risk(
    exposures: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """Lesson 29: measure concentration and shared risk buckets; no portfolio orders."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(exposures, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(29, "invalid_request", now), "reason": "exposures_and_policy_required"}
    source = _str(policy.get("source_id"))
    available = _int(policy.get("available_at_ms"))
    max_weight = _num(policy.get("max_single_bucket_weight"), minimum=0.0)
    max_hhi = _num(policy.get("max_concentration_hhi"), minimum=0.0)
    if (None in (source, available, max_weight, max_hhi) or max_weight > 1
            or max_hhi > 1 or available > now):
        return {**_base(29, "invalid_request", now), "reason": "explicit_exposure_limits_required"}
    buckets, ids = {}, set()
    total = 0.0
    for row in exposures:
        if not isinstance(row, dict):
            return {**_base(29, "invalid_data", now), "reason": "exposure_row_must_be_object"}
        bucket = _str(row.get("risk_bucket"))
        exposure_id = _str(row.get("exposure_id"))
        weight = _num(row.get("weight"), minimum=0.0)
        if bucket is None or exposure_id is None or weight is None or exposure_id in ids:
            return {**_base(29, "invalid_data", now), "reason": "invalid_or_duplicate_exposure"}
        ids.add(exposure_id); buckets[bucket] = buckets.get(bucket, 0.0) + weight
        total += weight
    if not buckets or total > 1.0 + 1e-9:
        return {**_base(29, "invalid_data", now), "reason": "empty_or_overallocated_exposure"}
    hhi = sum((weight/total)**2 for weight in buckets.values()) if total > 0 else None
    largest = max(buckets.values())/total if total > 0 else None
    if hhi is None or largest is None or not math.isfinite(hhi+largest):
        return {**_base(29, "invalid_data", now), "reason": "non_finite_concentration"}
    stressed = largest > max_weight or hhi > max_hhi
    return {
        **_base(29, "available", now), "stance": "contradicts" if stressed else "neutral",
        "source_id": source, "source_ids": [source], "available_at_ms": available,
        "evidence_ids": [f"exposure:{item}" for item in sorted(ids)],
        "risk_bucket_weights": dict(sorted(buckets.items())),
        "total_allocated_weight": total, "concentration_hhi": hhi,
        "largest_bucket_weight": largest,
        "concentration_state": "concentrated" if stressed else "within_policy",
        "limits": {"max_single_bucket_weight": max_weight, "max_concentration_hhi": max_hhi},
    }


def coordinate_lessons_1_to_29(
    lesson_results: Any, *, observed_at_ms: int,
    previous_day_candle_training: Any, previous_day_candle_observations: Any,
) -> dict:
    """Lesson 30: non-voting completeness, provenance and overlap audit for lessons 1-29."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(lesson_results, dict):
        return {**_base(30, "invalid_request", now), "reason": "lesson_results_and_time_required"}
    statuses, missing, invalid, event_owners, evidence_owners = {}, [], [], {}, {}
    for lesson_id in range(1, 30):
        item = lesson_results.get(str(lesson_id), lesson_results.get(lesson_id))
        if not isinstance(item, dict):
            missing.append(lesson_id); statuses[str(lesson_id)] = "missing"; continue
        result = item.get("result") if isinstance(item.get("result"), dict) else item
        status = result.get("status", "not_evaluated")
        if status not in {"available", "ok", "partial", "insufficient_data",
                          "insufficient_history", "unavailable", "invalid_data",
                          "invalid_input", "invalid_request", "not_evaluated"}:
            invalid.append(lesson_id); status = "invalid_status"
        statuses[str(lesson_id)] = status
        for field, owners in (("event_ids", event_owners), ("evidence_ids", evidence_owners)):
            values = item.get(field, result.get(field, []))
            if isinstance(values, (list, tuple)):
                for value in values:
                    if isinstance(value, str) and value.strip():
                        owners.setdefault(value.strip(), []).append(lesson_id)
    training = evaluate_previous_day_candle_learning(
        previous_day_candle_training, previous_day_candle_observations,
        observed_at_ms=now,
    )
    event_overlap = [{"event_id": key, "lesson_ids": sorted(set(value))}
                     for key, value in sorted(event_owners.items()) if len(set(value)) > 1]
    evidence_overlap = [{"evidence_id": key, "lesson_ids": sorted(set(value))}
                        for key, value in sorted(evidence_owners.items()) if len(set(value)) > 1]
    unavailable = [int(key) for key, value in statuses.items()
                   if value not in ("available", "ok") and int(key) != 20]
    # Lesson 20 is a checkpoint, never an independent vote.
    ready = not missing and not invalid and not unavailable and training["status"] == "available"
    reasons = []
    if missing: reasons.append("LESSON_1_TO_29_COVERAGE_INCOMPLETE")
    if invalid: reasons.append("INVALID_LESSON_STATUS")
    if unavailable: reasons.append("LESSON_EVIDENCE_NOT_COMPLETE")
    if training["status"] != "available": reasons.append("PREVIOUS_DAY_CANDLE_LEARNING_GATE_BLOCKED")
    if event_overlap or evidence_overlap: reasons.append("CROSS_LESSON_OVERLAP_REQUIRES_DEDUPLICATION")
    return {
        **_base(30, "available" if ready else "partial", now),
        "role": "non_voting_final_integration_audit", "independent_vote": False,
        "lesson_statuses": statuses, "missing_lessons": missing,
        "invalid_lessons": invalid, "unavailable_lessons": unavailable,
        "previous_day_candle_learning": training,
        "cross_lesson_overlap": {"event_overlaps": event_overlap,
                                 "evidence_overlaps": evidence_overlap,
                                 "deduplication_required": bool(event_overlap or evidence_overlap)},
        "integration_gate": "pass" if ready and not event_overlap and not evidence_overlap else "blocked",
        "reason_codes": reasons,
        "genesis_score": None, "verdict": "UNKNOWN", "badge": "neutral",
        "mode": "SHADOW_ONLY", "affects_radar_membership": False,
        "affects_radar_order": False, "affects_radar_rank": False,
        "real_orders_enabled": False,
    }


def run_lessons_26_to_30(payload: dict, *, observed_at_ms: int) -> dict:
    """Execute lessons 26-29 and lesson 30 audit; absent evidence stays unevaluated."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(payload, dict):
        return {"version": VERSION, "status": "invalid_request", "mode": "SHADOW_ONLY",
                "lessons": {}, "genesis_score": None, "verdict": "UNKNOWN"}
    specs = (
        (26, "previous_day_training", "daily_candles", evaluate_previous_day_candle_learning),
    )
    results = {}
    for lesson_id, first, second, function in specs:
        results[str(lesson_id)] = function(payload.get(first), payload.get(second), observed_at_ms=now)
    results["27"] = analyze_volatility_clustering(
        payload.get("returns"), observed_at_ms=now, policy=payload.get("volatility_policy", {}))
    results["28"] = analyze_cross_sectional_strength(
        payload.get("peer_observations"), observed_at_ms=now,
        policy=payload.get("peer_policy", {}))
    results["29"] = analyze_candidate_exposure_risk(
        payload.get("candidate_exposures"), observed_at_ms=now,
        policy=payload.get("exposure_policy", {}))
    upstream = payload.get("lesson_results_1_to_25", {})
    combined = dict(upstream) if isinstance(upstream, dict) else {}
    combined.update(results)
    results["30"] = coordinate_lessons_1_to_29(
        combined, observed_at_ms=now,
        previous_day_candle_training=payload.get("previous_day_training"),
        previous_day_candle_observations=payload.get("daily_candles"),
    )
    return {
        "version": VERSION, "status": "shadow_only", "mode": "SHADOW_ONLY",
        "read_only": True, "lessons": results,
        "integration_gate": results["30"]["integration_gate"],
        "genesis_score": None, "verdict": "UNKNOWN", "badge": "neutral",
        "affects_radar_membership": False, "affects_radar_order": False,
        "affects_radar_rank": False, "real_orders_enabled": False,
    }
