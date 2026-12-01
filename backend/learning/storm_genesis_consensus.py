"""Cross-lesson evidence coordination for Storm Genesis.

This module averages explicit, verified lesson scores without imputing abstentions.
The resulting mean is informational only: it cannot approve/reject candidates or
activate trading until separately calibrated out-of-sample. It is read-only.
"""
from __future__ import annotations

import hashlib
import json
import math

from typing import Any


VERSION = "storm-genesis-consensus-v7"

LESSON_DOMAINS = {
    1: "microstructure",
    2: "price_action",
    3: "risk",
    4: "volume_liquidity",
    5: "price_action",
    6: "risk",
    7: "price_action",
    8: "microstructure",
    9: "derivatives",
    10: "cross_market",
    11: "cross_market",
    12: "cross_market",
    13: "volume_liquidity",
    14: "risk",
    15: "data_quality",
    16: "event_risk",
    17: "market_sentiment",
    18: "token_supply",
    19: "execution_cost",
    20: "coordination_checkpoint",
    21: "timeframe_structure",
    22: "venue_integrity",
    23: "network_activity",
    24: "walk_forward_validation",
    26: "daily_candle_learning",
    27: "volatility_persistence",
    28: "cross_sectional_strength",
    29: "candidate_exposure_risk",
}

VALID_STATUSES = {"available", "ok", "partial", "insufficient_data",
                  "insufficient_history", "unavailable", "invalid_data",
                  "invalid_input", "invalid_request", "not_evaluated"}

VALID_STANCES = {"supports", "contradicts", "neutral", "unknown"}


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    return None


def _string(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _list_strings(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    output = []
    for item in value:
        text = _string(item)
        if text is not None:
            output.append(text)
    return output


def _validated_identifier_field(owner: dict, field: str) -> tuple[list[str], bool]:
    """Validate one ID list without silently discarding malformed or duplicate IDs."""
    if field not in owner or owner.get(field) is None:
        return [], True
    raw = owner.get(field)
    if not isinstance(raw, (list, tuple)):
        return [], False
    values = []
    seen = set()
    for item in raw:
        value = _string(item)
        if value is None or value in seen:
            return [], False
        seen.add(value)
        values.append(value)
    return values, True


def _validated_source_metadata(owner: dict) -> bool:
    scalar = owner.get("source_id")
    if scalar is not None and _string(scalar) is None:
        return False
    _, list_valid = _validated_identifier_field(owner, "source_ids")
    return list_valid


def _validated_instrument_metadata(owner: dict) -> bool:
    values = []
    for field in ("instrument_id", "candidate_instrument_id"):
        raw = owner.get(field)
        if raw is None:
            continue
        value = _string(raw)
        if value is None:
            return False
        values.append(value)
    return len(set(values)) <= 1


def _validated_lesson_identifiers(
    wrapper: dict, result: dict
) -> tuple[bool, bool, bool]:
    source_valid = all(
        _validated_source_metadata(layer) for layer in (wrapper, result)
    )
    evidence_valid = all(
        _validated_identifier_field(layer, field)[1]
        for layer in (wrapper, result)
        for field in ("evidence_ids", "event_ids")
    )
    instrument_valid = all(
        _validated_instrument_metadata(layer) for layer in (wrapper, result)
    )
    return source_valid, evidence_valid, instrument_valid


def _extract_lesson(item: Any) -> dict:
    """Extract a lesson and flag contradictory wrapper/result status metadata."""
    if not isinstance(item, dict):
        return {"status": "not_evaluated", "wrapper": {}, "result": {},
                "status_conflict": False, "stance_conflict": False,
                "source_conflict": False, "instrument_conflict": False}
    nested = item.get("result")
    if isinstance(nested, dict):
        outer_status, inner_status = item.get("status"), nested.get("status")
        outer_stance, inner_stance = item.get("stance"), nested.get("stance")
        outer_source, inner_source = _string(item.get("source_id")), _string(nested.get("source_id"))
        outer_instrument = (
            _string(item.get("instrument_id"))
            or _string(item.get("candidate_instrument_id"))
        )
        inner_instrument = (
            _string(nested.get("instrument_id"))
            or _string(nested.get("candidate_instrument_id"))
        )
        status_conflict = (outer_status is not None and inner_status is not None
                           and outer_status != inner_status)
        stance_conflict = (outer_stance is not None and inner_stance is not None
                           and outer_stance != inner_stance)
        source_conflict = (outer_source is not None and inner_source is not None
                           and outer_source != inner_source)
        instrument_conflict = (
            outer_instrument is not None and inner_instrument is not None
            and outer_instrument != inner_instrument
        )
        metadata_conflict = (
            status_conflict or stance_conflict or source_conflict or instrument_conflict
        )
        return {"status": "invalid_data" if metadata_conflict else
                (inner_status if inner_status is not None else outer_status or "not_evaluated"),
                "wrapper": item, "result": nested,
                "status_conflict": status_conflict,
                "stance_conflict": stance_conflict,
                "source_conflict": source_conflict,
                "instrument_conflict": instrument_conflict}
    return {"status": item.get("status", "not_evaluated"),
            "wrapper": item, "result": item, "status_conflict": False}


def _merged_ids(*values: Any) -> list[str]:
    merged = set()
    for value in values:
        merged.update(_list_strings(value))
    return sorted(merged)


def _timestamp_conflict(wrapper: dict, result: dict, field: str) -> bool:
    outer, inner = wrapper.get(field), result.get(field)
    return outer is not None and inner is not None and outer != inner

LESSON_SCORE_IDS = tuple(range(1, 20))  # Lesson 20 is a non-voting checkpoint.


def _aggregate_available_lesson_scores(
    normalized: dict[int, dict], *,
    candidate_instrument_id: str | None,
    excluded_reasons: dict[str, str] | None = None,
) -> dict:
    """Average explicit scores only after candidate binding and evidence checks.

    The arithmetic mean is informational, not a calibrated profit probability.
    Missing/abstaining lessons, unbound assets, provenance failures, conflicts,
    and lessons sharing evidence/events with another lesson are excluded.
    """
    eligible: list[tuple[int, float]] = []
    excluded: dict[str, str] = dict(excluded_reasons or {})
    unbound: list[int] = []
    mismatched: list[int] = []
    considered = 0
    for lesson_id in LESSON_SCORE_IDS:
        item = normalized.get(lesson_id)
        if not isinstance(item, dict):
            excluded.setdefault(str(lesson_id), "LESSON_RESULT_MISSING")
            continue
        if item.get("status") not in ("available", "ok"):
            excluded.setdefault(str(lesson_id), "LESSON_ABSTAINED_OR_UNAVAILABLE")
            continue

        wrapper = item.get("wrapper") if isinstance(item.get("wrapper"), dict) else {}
        result = item.get("result") if isinstance(item.get("result"), dict) else {}
        outer = wrapper.get("score_1_to_10")
        if outer is None:
            outer = wrapper.get("score")
        inner = result.get("score_1_to_10")
        if inner is None:
            inner = result.get("score")
        if outer is not None and inner is not None and outer != inner:
            excluded.setdefault(str(lesson_id), "SCORE_METADATA_CONFLICT")
            continue
        raw_score = outer if outer is not None else inner
        if raw_score is None:
            excluded.setdefault(str(lesson_id), "LESSON_SCORE_MISSING")
            continue
        if (isinstance(raw_score, bool) or not isinstance(raw_score, (int, float))
                or not math.isfinite(float(raw_score))
                or not 1.0 <= float(raw_score) <= 10.0):
            excluded.setdefault(str(lesson_id), "LESSON_SCORE_INVALID")
            continue
        considered += 1

        if str(lesson_id) in excluded:
            continue
        if item.get("time_valid") is not True:
            excluded[str(lesson_id)] = "TIME_OR_SOURCE_VALIDATION_FAILED"
            continue
        if item.get("evidence_identity_valid") is not True or not item.get("evidence_ids"):
            excluded[str(lesson_id)] = "EVIDENCE_ID_MISSING_OR_INVALID"
            continue
        if candidate_instrument_id is None:
            excluded[str(lesson_id)] = "CANDIDATE_INSTRUMENT_ID_REQUIRED"
            unbound.append(lesson_id)
            continue

        outer_instrument = (
            _string(wrapper.get("instrument_id"))
            or _string(wrapper.get("candidate_instrument_id"))
        )
        inner_instrument = (
            _string(result.get("instrument_id"))
            or _string(result.get("candidate_instrument_id"))
        )
        instrument_id = inner_instrument or outer_instrument
        if instrument_id is None:
            excluded[str(lesson_id)] = "LESSON_INSTRUMENT_ID_UNVERIFIED"
            unbound.append(lesson_id)
            continue
        if instrument_id != candidate_instrument_id:
            excluded[str(lesson_id)] = "LESSON_INSTRUMENT_MISMATCH"
            mismatched.append(lesson_id)
            continue
        eligible.append((lesson_id, float(raw_score)))

    score = (
        round(math.fsum(value for _, value in eligible) / len(eligible), 2)
        if eligible else None
    )
    binding_status = (
        "candidate_instrument_missing" if candidate_instrument_id is None
        else "conflict" if mismatched
        else "partial" if unbound
        else "verified" if eligible
        else "no_scored_lesson_evidence"
    )
    return {
        "status": "available" if eligible else "no_eligible_lesson_scores",
        "score_1_to_10": score,
        "eligible_lesson_ids": [lesson_id for lesson_id, _ in eligible],
        "excluded_lessons": excluded,
        "eligible_lesson_count": len(eligible),
        "excluded_lesson_count": len(excluded),
        "considered_scored_lesson_count": considered,
        "candidate_instrument_binding": {
            "candidate_instrument_id": candidate_instrument_id,
            "status": binding_status,
            "unbound_lesson_ids": sorted(set(unbound)),
            "mismatched_lesson_ids": sorted(set(mismatched)),
            "verified_scored_lesson_ids": [lesson_id for lesson_id, _ in eligible],
        },
        "scope": "candidate_bound_lessons_1_to_19_only",
        "lesson_20_is_voting": False,
        "formula": "arithmetic_mean_of_explicit_valid_candidate_bound_lesson_scores_1_to_10",
        "missing_or_abstaining_lessons_are_zero": False,
        "missing_or_abstaining_lessons_are_imputed": False,
        "decision_calibration_passed": False,
        "score_is_profit_probability": False,
    }



def _previous_day_component(value: Any, observed_at_ms: int, *, training: bool) -> dict:
    if not isinstance(value, dict):
        return {"status": "missing", "usable": False, "reason": "component_missing"}
    status = value.get("status")
    source = _string(value.get("source_id"))
    available = _positive_int(value.get("available_at_ms"))
    available_ok = available is not None and available <= observed_at_ms
    if training:
        rules = value.get("trained_rules")
        rule_ids = [
            item.get("rule_id", "").strip().casefold()
            for item in rules if isinstance(item, dict)
            and isinstance(item.get("rule_id"), str) and item.get("rule_id").strip()
        ] if isinstance(rules, (list, tuple)) else []
        declared_rule_ids = value.get("trained_rule_ids")
        cutoff = _positive_int(value.get("training_cutoff_ms"))
        instrument = _string(value.get("instrument_id"))
        evidence_ids = value.get("training_evidence_ids")
        bar_count = _positive_int(value.get("training_bar_count"))
        first_open = _positive_int(value.get("training_first_open_time_ms"))
        last_open = _positive_int(value.get("training_last_open_time_ms"))
        last_close = _positive_int(value.get("training_last_close_time_ms"))
        minimum = _positive_int(value.get("min_samples"))
        try:
            cost = float(value.get("all_in_cost_bps"))
            edge = float(value.get("min_edge_bps"))
        except (TypeError, ValueError, OverflowError):
            cost, edge = float("nan"), float("nan")
        fingerprint = _string(value.get("training_fingerprint_sha256"))
        manifest_valid = (
            isinstance(evidence_ids, (list, tuple)) and bool(evidence_ids)
            and all(isinstance(item, str) and item.strip() and item == item.strip()
                    for item in evidence_ids)
            and len(set(evidence_ids)) == len(evidence_ids)
            and bar_count == len(evidence_ids)
            and first_open is not None and last_open is not None
            and last_close is not None and last_close == cutoff
            and last_close-last_open in (86_400_000-1, 86_400_000)
            and last_open-first_open == (bar_count-1)*86_400_000
            and isinstance(declared_rule_ids, (list, tuple))
            and list(declared_rule_ids) == rule_ids and len(rule_ids) == len(rules)
            and len(set(rule_ids)) == len(rule_ids)
            and rules and minimum is not None and minimum >= 2
            and math.isfinite(cost) and cost >= 0
            and math.isfinite(edge) and edge >= 0
            and fingerprint is not None and len(fingerprint) == 64
        )
        if manifest_valid:
            manifest = {
                "instrument_id": instrument, "source_id": source,
                "training_cutoff_ms": cutoff,
                "training_evidence_ids": list(evidence_ids),
                "trained_rules": list(rules),
                "all_in_cost_bps": cost, "min_edge_bps": edge,
                "min_samples": minimum,
            }
            expected_fingerprint = hashlib.sha256(
                json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            manifest_valid = fingerprint.casefold() == expected_fingerprint
        usable = (
            status == "available" and source is not None and bool(rule_ids)
            and available_ok and cutoff is not None and cutoff <= available
            and cutoff <= observed_at_ms and instrument is not None
            and manifest_valid
        )
        return {
            "status": status if isinstance(status, str) else "invalid",
            "usable": usable, "source_id": source,
            "instrument_id": instrument,
            "training_cutoff_ms": cutoff,
            "training_last_close_time_ms": last_close,
            "training_evidence_ids": list(evidence_ids) if manifest_valid else [],
            "training_bar_count": bar_count,
            "trained_rule_count": len(set(rule_ids)),
            "training_fingerprint_verified": manifest_valid,
            "reason": None if usable else "training_rules_asset_manifest_cutoff_provenance_or_fingerprint_not_verified",
        }

    as_of = _positive_int(value.get("as_of_ms"))
    timezone = _string(value.get("timezone"))
    instrument = _string(value.get("instrument_id"))
    interval = _positive_int(value.get("interval_ms"))
    max_age = _positive_int(value.get("max_bar_age_ms"))
    feed_available = _positive_int(value.get("available_at_ms"))
    bars = value.get("bars")
    valid_bars = []
    invalid = 0
    seen_open = set()
    seen_evidence = set()
    if isinstance(bars, (list, tuple)):
        for row in bars:
            if not isinstance(row, dict):
                invalid += 1
                continue
            close_time = _positive_int(row.get("close_time_ms"))
            open_time = _positive_int(row.get("open_time_ms"))
            row_available = _positive_int(row.get("available_at_ms"))
            evidence_id = _string(row.get("evidence_id"))
            if (close_time is None or open_time is None or close_time <= open_time
                    or close_time > (as_of or 0) or row_available is None
                    or row_available < close_time or row_available > (as_of or 0)
                    or evidence_id is None or evidence_id in seen_evidence
                    or open_time in seen_open or interval is None
                    or close_time-open_time not in (interval-1, interval)
                    or open_time % interval != 0):
                invalid += 1
                continue
            seen_open.add(open_time)
            seen_evidence.add(evidence_id)
            valid_bars.append(row)
    valid_bars.sort(key=lambda row: row["open_time_ms"])
    continuous = bool(valid_bars) and all(
        right["open_time_ms"]-left["open_time_ms"] == (interval or 0)
        for left, right in zip(valid_bars, valid_bars[1:])
    )
    freshness_ok = (
        as_of is not None and max_age is not None and bool(valid_bars)
        and as_of-valid_bars[-1]["close_time_ms"] <= max_age
        and feed_available is not None
        and feed_available >= max(row["available_at_ms"] for row in valid_bars)
    )
    usable = (
        status == "available" and source is not None and available_ok
        and feed_available is not None and as_of is not None
        and as_of <= observed_at_ms and feed_available <= as_of
        and timezone == "UTC" and instrument is not None
        and interval == 86_400_000 and max_age is not None
        and value.get("fully_closed") is True
        and bool(valid_bars) and invalid == 0 and continuous and freshness_ok
    )
    return {
        "status": status if isinstance(status, str) else "invalid",
        "usable": usable, "source_id": source, "instrument_id": instrument,
        "bar_count": len(valid_bars), "invalid_bar_count": invalid,
        "timezone": timezone, "as_of_ms": as_of,
        "first_open_time_ms": valid_bars[0]["open_time_ms"] if valid_bars else None,
        "evidence_ids": [row["evidence_id"] for row in valid_bars],
        "reason": None if usable else "closed_daily_candle_evidence_or_provenance_incomplete",
    }


def aggregate_genesis_evidence(
    lesson_results: dict,
    *,
    observed_at_ms: int,
    previous_day_candle_training: dict,
    previous_day_candle_observations: dict,
    candidate_id: str | None = None,
    candidate_instrument_id: str | None = None,
    calibration_registry: dict | None = None,
) -> dict:
    """Coordinate analytic lessons 1-24 and 26-29; lessons 20/25/30 never vote."""
    observed = _positive_int(observed_at_ms)
    base = {
        "engine": "storm_genesis",
        "version": VERSION,
        "mode": "SHADOW_ONLY",
        "score_semantics": "mean_of_explicit_verified_lesson_scores_not_profit_probability",
        "genesis_score": None,
        "verdict": "UNKNOWN",
        "badge": "neutral",
        "affects_radar_membership": False,
        "affects_radar_order": False,
        "affects_radar_rank": False,
        "real_orders_enabled": False,
    }
    if observed is None or not isinstance(lesson_results, dict):
        return {**base, "status": "invalid_request",
                "reason_codes": ["INVALID_OBSERVATION_TIME_OR_LESSON_RESULTS"]}

    normalized = {}
    missing = []
    invalid_statuses = []
    partial = []
    required_lesson_ids = (*range(1, 25), *range(26, 30))
    for lesson_id in required_lesson_ids:
        raw = lesson_results.get(str(lesson_id), lesson_results.get(lesson_id))
        if raw is None:
            missing.append(lesson_id)
            normalized[lesson_id] = {
                "status": "missing", "stance": "unknown",
                "evidence_ids": [], "event_ids": [], "source_id": None,
                "observed_at_ms": None, "available_at_ms": None,
            }
            continue
        extracted = _extract_lesson(raw)
        result, wrapper = extracted["result"], extracted["wrapper"]
        status = extracted["status"]
        metadata_conflict = (extracted.get("status_conflict", False)
                            or extracted.get("stance_conflict", False)
                            or extracted.get("source_conflict", False)
                            or extracted.get("instrument_conflict", False))
        source_conflict = extracted.get("source_conflict", False)
        (
            source_metadata_valid, evidence_metadata_valid,
            instrument_metadata_valid,
        ) = _validated_lesson_identifiers(wrapper, result)
        if (not source_metadata_valid or not evidence_metadata_valid
                or not instrument_metadata_valid):
            invalid_statuses.append(lesson_id)
            status = "invalid_data"
        if status not in VALID_STATUSES:
            status = "invalid_status"
            invalid_statuses.append(lesson_id)
        if metadata_conflict:
            invalid_statuses.append(lesson_id)
        stance = wrapper.get("stance", result.get("stance", "unknown"))
        if stance not in VALID_STANCES:
            stance = "unknown"
            invalid_statuses.append(lesson_id)
        evidence_ids = _merged_ids(wrapper.get("evidence_ids"), result.get("evidence_ids"))
        event_ids = _merged_ids(wrapper.get("event_ids"), result.get("event_ids"))
        evidence_identity_valid = evidence_metadata_valid and bool(evidence_ids)
        source = _string(wrapper.get("source_id")) or _string(result.get("source_id"))
        source_ids = _merged_ids(
            wrapper.get("source_ids"), result.get("source_ids"),
            [wrapper.get("source_id")], [result.get("source_id")],
        )
        if source is None and len(source_ids) == 1:
            source = source_ids[0]
        # Empty wrapper metadata must not mask valid timestamps on the lesson result.
        # If both layers provide values, _timestamp_conflict below still rejects disagreement.
        as_of_raw = wrapper.get("observed_at_ms")
        if as_of_raw is None:
            as_of_raw = result.get("observed_at_ms")
        available_raw = wrapper.get("available_at_ms")
        if available_raw is None:
            available_raw = result.get("available_at_ms")
        as_of = _positive_int(as_of_raw)
        available = _positive_int(available_raw)
        time_conflict = (_timestamp_conflict(wrapper, result, "observed_at_ms")
                         or _timestamp_conflict(wrapper, result, "available_at_ms"))
        source_identity_valid = (
            bool(source_ids) and not source_conflict and source_metadata_valid
        )
        time_metadata_valid = (
            not metadata_conflict and not time_conflict
            and as_of is not None and available is not None
            and as_of <= observed and available <= observed
        )
        time_valid = (
            time_metadata_valid and source_identity_valid and evidence_metadata_valid
            and instrument_metadata_valid
        )
        if status not in ("available", "ok"):
            partial.append(lesson_id)
        normalized[lesson_id] = {
            "status": status, "stance": stance,
            "evidence_ids": sorted(set(evidence_ids)),
            "event_ids": sorted(set(event_ids)),
            "source_id": source, "source_ids": sorted(set(source_ids)),
            "observed_at_ms": as_of,
            "available_at_ms": available, "time_valid": time_valid,
            "time_metadata_valid": time_metadata_valid,
            "source_identity_valid": source_identity_valid,
            "evidence_identity_valid": evidence_identity_valid,
            "evidence_event_metadata_valid": evidence_metadata_valid,
            "instrument_metadata_valid": instrument_metadata_valid,
            "identifier_metadata_valid": (
                source_metadata_valid and evidence_metadata_valid and instrument_metadata_valid
            ),
            "wrapper": wrapper,
            "result": result,
        }

    training = _previous_day_component(
        previous_day_candle_training, observed, training=True)
    daily = _previous_day_component(
        previous_day_candle_observations, observed, training=False)

    domains = {}
    for domain in sorted(set(LESSON_DOMAINS.values())):
        lesson_ids = [lesson_id for lesson_id, name in LESSON_DOMAINS.items()
                      if name == domain]
        available_ids = [lesson_id for lesson_id in lesson_ids
                         if normalized[lesson_id]["status"] in ("available", "ok")
                         and normalized[lesson_id].get("time_valid") is True]
        partial_ids = [lesson_id for lesson_id in lesson_ids
                       if normalized[lesson_id]["status"] == "partial"]
        excluded_ids = [lesson_id for lesson_id in lesson_ids
                        if lesson_id not in available_ids]
        valid_stance_ids = [
            lesson_id for lesson_id in lesson_ids
            if normalized[lesson_id]["status"] in ("available", "ok")
            and normalized[lesson_id].get("time_valid") is True
        ]
        supports = [lesson_id for lesson_id in valid_stance_ids if lesson_id != 20
                    and normalized[lesson_id]["stance"] == "supports"]
        contradicts = [lesson_id for lesson_id in valid_stance_ids if lesson_id != 20
                       and normalized[lesson_id]["stance"] == "contradicts"]
        domains[domain] = {
            "lessons": lesson_ids,
            "available_lessons": available_ids,
            "partial_lessons": partial_ids,
            "excluded_lessons": excluded_ids,
            "coverage_count": len(available_ids),
            "coverage_required": len(lesson_ids),
            "stance_summary": {
                "supports": supports, "contradicts": contradicts,
                "neutral": [i for i in valid_stance_ids if i != 20
                            and normalized[i]["stance"] == "neutral"],
                "unknown": [i for i in valid_stance_ids if i != 20
                            and normalized[i]["stance"] == "unknown"],
            },
            "conflict": bool(supports and contradicts),
        }

    event_owners = {}
    for lesson_id, item in normalized.items():
        if lesson_id == 20 or item.get("evidence_event_metadata_valid") is not True:
            continue
        for event_id in item["event_ids"]:
            event_owners.setdefault(event_id, []).append(lesson_id)
    overlaps = [
        {"event_id": event_id, "lesson_ids": sorted(set(owners))}
        for event_id, owners in sorted(event_owners.items())
        if len(set(owners)) > 1
    ]
    evidence_owners = {}
    for lesson_id, item in normalized.items():
        if lesson_id == 20 or item.get("evidence_event_metadata_valid") is not True:
            continue
        for evidence_id in item["evidence_ids"]:
            evidence_owners.setdefault(evidence_id, []).append(lesson_id)
    evidence_overlaps = [
        {"evidence_id": evidence_id, "lesson_ids": sorted(set(owners))}
        for evidence_id, owners in sorted(evidence_owners.items())
        if len(set(owners)) > 1
    ]

    available_count = sum(
        1 for item in normalized.values()
        if item["status"] in ("available", "ok") and item.get("time_valid") is True
    )
    time_invalid = [
        lesson_id for lesson_id, item in normalized.items()
        if item["status"] in ("available", "ok")
        and item.get("time_metadata_valid") is not True
    ]
    source_invalid = [
        lesson_id for lesson_id, item in normalized.items()
        if item["status"] in ("available", "ok")
        and item.get("source_identity_valid") is not True
    ]
    domain_conflicts = [name for name, item in domains.items() if item["conflict"]]
    domain_conflict_lesson_ids = sorted({
        lesson_id
        for name in domain_conflicts
        for lesson_id in domains[name]["stance_summary"]["supports"]
        + domains[name]["stance_summary"]["contradicts"]
    })
    overlap_lesson_ids = sorted({
        lesson_id
        for entry in overlaps + evidence_overlaps
        for lesson_id in entry["lesson_ids"]
    })
    score_exclusions = {
        str(lesson_id): "CROSS_LESSON_EVIDENCE_OVERLAP"
        for lesson_id in overlap_lesson_ids
    }
    for lesson_id in domain_conflict_lesson_ids:
        score_exclusions.setdefault(str(lesson_id), "WITHIN_DOMAIN_STANCE_CONFLICT")

    lesson15_result = normalized[15].get("result", {})
    lesson15_quality = lesson15_result.get("quality", {}) if isinstance(lesson15_result, dict) else {}
    lesson15_source_identity_present = (
        normalized[15].get("source_id") is not None
        and isinstance(lesson15_result, dict)
        and _string(lesson15_result.get("instrument_id")) is not None
    )
    data_gate = (
        normalized[15]["status"] == "available"
        and normalized[15].get("time_valid") is True
        and lesson15_source_identity_present
        and isinstance(lesson15_result, dict)
        and lesson15_result.get("evidence_gate") == "pass"
        and isinstance(lesson15_quality, dict)
        and lesson15_quality.get("interval_spacing_verified") is True
    )
    candle_instrument_match = (
        training.get("instrument_id") is not None
        and daily.get("instrument_id") is not None
        and training["instrument_id"].casefold() == daily["instrument_id"].casefold()
    )
    training_daily_time_separated = (
        _positive_int(training.get("training_last_close_time_ms")) is not None
        and _positive_int(daily.get("first_open_time_ms")) is not None
        and training["training_last_close_time_ms"] <= daily["first_open_time_ms"]
    )
    training_daily_ids_separated = (
        training["usable"] and not (
            set(training.get("training_evidence_ids", []))
            & set(daily.get("evidence_ids", []))
        )
    )
    candle_gate = (
        training["usable"] and daily["usable"] and candle_instrument_match
        and training_daily_time_separated and training_daily_ids_separated
    )
    lesson24_result = normalized[24].get("result", {})
    validation_gate = (
        normalized[24]["status"] == "available"
        and normalized[24].get("time_valid") is True
        and isinstance(lesson24_result, dict)
        and lesson24_result.get("validation_gate") == "pass"
        and lesson24_result.get("validation_ready") is True
        and lesson24_result.get("calibration_activated") is False
    )
    lesson26_result = normalized[26].get("result", {})
    daily_learning_gate = (
        normalized[26]["status"] == "available"
        and normalized[26].get("time_valid") is True
        and isinstance(lesson26_result, dict)
        and lesson26_result.get("training_and_market_evidence_separate") is True
        and _positive_int(lesson26_result.get("daily_bar_count")) is not None
    )
    all_lessons_present = not missing
    all_domains_covered = all(item["coverage_count"] > 0 for item in domains.values())

    reasons = ["SCORING_NOT_CALIBRATED_OR_OUT_OF_SAMPLE_VALIDATED"]
    if missing:
        reasons.append("LESSON_COVERAGE_INCOMPLETE")
    if partial:
        reasons.append("ONE_OR_MORE_LESSONS_PARTIAL_OR_UNAVAILABLE")
    if time_invalid:
        reasons.append("LESSON_EVIDENCE_TIME_OR_AVAILABILITY_UNVERIFIED")
    if source_invalid:
        reasons.append("LESSON_SOURCE_IDENTITY_UNVERIFIED")
    if any(item.get("identifier_metadata_valid") is not True for item in normalized.values()):
        reasons.append("LESSON_EVIDENCE_OR_EVENT_IDENTIFIER_INVALID")
    if not data_gate:
        reasons.append("LESSON_15_DATA_QUALITY_GATE_NOT_PASSED")
    if not candle_gate:
        reasons.append("PREVIOUS_DAY_CANDLE_TRAINING_AND_OBSERVATIONS_REQUIRED")
    if not validation_gate:
        reasons.append("WALK_FORWARD_OUTCOME_VALIDATION_NOT_PASSED")
    if not daily_learning_gate:
        reasons.append("LESSON_26_PREVIOUS_DAY_CANDLE_LEARNING_NOT_PASSED")
    if domain_conflicts:
        reasons.append("WITHIN_DOMAIN_EVIDENCE_CONFLICT")
    if overlaps or evidence_overlaps:
        reasons.append("CROSS_LESSON_EVIDENCE_OVERLAP_DEDUPLICATION_REQUIRED")
    if not all_domains_covered:
        reasons.append("ONE_OR_MORE_EVIDENCE_DOMAINS_UNCOVERED")
    if invalid_statuses:
        reasons.append("INVALID_LESSON_STATUS_OR_STANCE")

    # A caller-supplied flag can never turn scoring on. Calibration must be
    # registered and independently validated by a later reviewed release.
    calibration = {
        "registry_supplied": isinstance(calibration_registry, dict),
        "calibration_activated": False,
        "reason": "scoring_activation_requires_separate_reviewed_oos_release",
    }
    candidate_instrument_id = _string(candidate_instrument_id)
    lesson_score_aggregation = _aggregate_available_lesson_scores(
        normalized,
        candidate_instrument_id=candidate_instrument_id,
        excluded_reasons=score_exclusions,
    )
    return {
        **base,
        "status": "evidence_assembled_not_decision_ready",
        "candidate_id": _string(candidate_id),
        "candidate_instrument_id": candidate_instrument_id,
        "candidate_instrument_binding": lesson_score_aggregation[
            "candidate_instrument_binding"
        ],
        "as_of_ms": observed,
        "coverage": {
            "available_lessons": available_count,
            "required_lessons": 28,
            "ratio": available_count / 28.0,
            "available_analytic_lessons": sum(
                1 for lesson_id, item in normalized.items()
                if lesson_id != 20 and item["status"] in ("available", "ok")
                and item.get("time_valid") is True
            ),
            "required_analytic_lessons": 27,
            "missing_lessons": missing,
            "partial_lessons": partial,
            "time_unverified_lessons": time_invalid,
            "source_unverified_lessons": source_invalid,
            "identifier_invalid_lessons": [
                lesson_id for lesson_id, item in normalized.items()
                if item.get("status") != "missing"
                and item.get("identifier_metadata_valid") is not True
            ],
            "all_lessons_present": all_lessons_present,
            "all_domains_covered": all_domains_covered,
        },
        "domains": domains,
        "previous_day_candle_evidence": {
            "training": training, "observations": daily,
            "mandatory": True,
            "both_components_usable": candle_gate,
            "instrument_binding": "matched" if candle_instrument_match else "missing_or_mismatched",
            "training_daily_time_separated": training_daily_time_separated,
            "training_daily_evidence_separated": training_daily_ids_separated,
            "double_count_policy": "training_rules_and_market_observations_are_separate_evidence_types",
        },
        "data_quality_gate": {
            "lesson_15_passed": data_gate,
            "lesson_15_status": normalized[15]["status"],
            "evidence_gate_passed": (
                isinstance(lesson15_result, dict)
                and lesson15_result.get("evidence_gate") == "pass"
            ),
            "interval_spacing_verified": (
                isinstance(lesson15_quality, dict)
                and lesson15_quality.get("interval_spacing_verified") is True
            ),
            "source_identity_present": lesson15_source_identity_present,
            "time_metadata_valid": normalized[15].get("time_valid") is True,
        },
        "walk_forward_validation_gate": {
            "lesson_24_passed": validation_gate,
            "lesson_24_status": normalized[24]["status"],
            "validation_ready": (
                isinstance(lesson24_result, dict)
                and lesson24_result.get("validation_ready") is True
            ),
            "validation_gate": (
                lesson24_result.get("validation_gate")
                if isinstance(lesson24_result, dict) else None
            ),
            "calibration_activated": False,
        },
        "previous_day_learning_gate": {
            "lesson_26_passed": daily_learning_gate,
            "lesson_26_status": normalized[26]["status"],
            "training_and_market_evidence_separate": (
                isinstance(lesson26_result, dict)
                and lesson26_result.get("training_and_market_evidence_separate") is True
            ),
        },
        "cross_lesson_overlap": {
            "event_overlaps": overlaps,
            "evidence_overlaps": evidence_overlaps,
            "deduplication_required": bool(overlaps or evidence_overlaps),
            "excluded_from_score_lesson_ids": overlap_lesson_ids,
        },
        "conflicts": {
            "domains_with_internal_conflict": domain_conflicts,
            "stance_is_caller_asserted_not_inferred_from_raw_numbers": True,
        },
        "score_exclusion_audit": {
            "cross_lesson_overlap_excluded_lesson_ids": overlap_lesson_ids,
            "within_domain_conflict_excluded_lesson_ids": domain_conflict_lesson_ids,
        },
        "lesson_score_aggregation": lesson_score_aggregation,
        "lesson_statuses": {
            str(lesson_id): {
                "status": item["status"],
                "stance": item["stance"],
                "evidence_count": len(item["evidence_ids"]),
                "event_count": len(item["event_ids"]),
                "source_id": item["source_id"],
                "source_ids": item.get("source_ids", []),
                "observed_at_ms": item.get("observed_at_ms"),
                "available_at_ms": item.get("available_at_ms"),
                "time_valid": item.get("time_valid", False),
                "time_metadata_valid": item.get("time_metadata_valid", False),
                "source_identity_valid": item.get("source_identity_valid", False),
                "evidence_identity_valid": item.get("evidence_identity_valid", False),
                "evidence_event_metadata_valid": item.get("evidence_event_metadata_valid", False),
                "instrument_metadata_valid": item.get("instrument_metadata_valid", False),
                "identifier_metadata_valid": item.get("identifier_metadata_valid", False),
            }
            for lesson_id, item in normalized.items()
        },
        "calibration": calibration,
        "decision_readiness": "BLOCKED_SCORING_NOT_CALIBRATED",
        "reason_codes": sorted(set(reasons)),
        "genesis_score": lesson_score_aggregation["score_1_to_10"],
        "verdict": "UNKNOWN",
        "badge": "neutral",
        "affects_radar_membership": False,
        "affects_radar_order": False,
        "affects_radar_rank": False,
        "real_orders_enabled": False,
    }


def run_full_genesis_evidence(payload: dict) -> dict:
    """Execute lessons 1-64 and assemble one auditable, still-UNKNOWN candidate sidecar.

    Sub-payloads must carry real source data. This adapter does not invent feed
    timestamps, event ids, source ids, previous-day training, or candle history.
    """
    observed = _positive_int(payload.get("observed_at_ms")) if isinstance(payload, dict) else None
    if observed is None:
        return {
            "engine": "storm_genesis", "version": VERSION,
            "status": "invalid_request", "mode": "SHADOW_ONLY",
            "genesis_score": None, "verdict": "UNKNOWN", "badge": "neutral",
            "real_orders_enabled": False, "affects_radar_membership": False,
            "affects_radar_order": False, "affects_radar_rank": False,
            "reason_codes": ["INVALID_OBSERVATION_TIME"],
        }

    from .storm_genesis_foundation import run_foundation
    from .storm_genesis_context import run_context
    from .storm_genesis_advanced import run_advanced
    from .storm_genesis_extended import run_lessons_16_to_19
    from .storm_genesis_research import run_lessons_21_to_24
    from .storm_genesis_market_dynamics import (
        evaluate_previous_day_candle_learning, analyze_volatility_clustering,
        analyze_cross_sectional_strength, analyze_candidate_exposure_risk,
        coordinate_lessons_1_to_29,
    )
    from .storm_genesis_lessons_31_35 import run_lessons_31_to_35
    from .storm_genesis_lessons_36_40 import run_lessons_36_to_40
    from .storm_genesis_lessons_41_45 import run_lessons_41_to_45
    from .storm_genesis_lessons_46_50 import run_lessons_46_to_50
    from .storm_genesis_curriculum_grading import build_curriculum_grading

    foundation_input = payload.get("foundation_payload")
    if not isinstance(foundation_input, dict):
        foundation_input = {}
    else:
        foundation_input = dict(foundation_input)
    foundation_input["observed_at_ms"] = observed
    foundation = run_foundation(foundation_input)

    context_input = payload.get("context_payload")
    if not isinstance(context_input, dict):
        context_input = {}
    else:
        context_input = dict(context_input)
    context_input["observed_at_ms"] = observed
    if "bars" not in context_input and "bars" in foundation_input:
        context_input["bars"] = foundation_input["bars"]
    if ("expected_interval_ms" not in context_input
            and "interval_ms" in foundation_input):
        context_input["expected_interval_ms"] = foundation_input["interval_ms"]
    context = run_context(context_input)

    advanced_input = payload.get("advanced_payload")
    if not isinstance(advanced_input, dict):
        advanced_input = {}
    else:
        advanced_input = dict(advanced_input)
    advanced_input["observed_at_ms"] = observed
    if "bars" not in advanced_input and "bars" in foundation_input:
        advanced_input["bars"] = foundation_input["bars"]
    if ("expected_interval_ms" not in advanced_input
            and "interval_ms" in foundation_input):
        advanced_input["expected_interval_ms"] = foundation_input["interval_ms"]

    # Lesson 12 is a coordinator over Lessons 5, 6, 10 and 11. In the
    # full-pipeline path, route those real upstream results automatically;
    # explicit caller-supplied evidence always takes precedence.
    foundation_structure = foundation.get("lesson_5_trend_structure")
    context_lessons_for_regime = context.get("lessons", {})
    upstream_regime_evidence = {
        "structure_evidence": foundation_structure,
        "volatility_evidence": (
            context_lessons_for_regime.get("6")
            if isinstance(context_lessons_for_regime, dict) else None
        ),
        "breadth_evidence": (
            context_lessons_for_regime.get("10")
            if isinstance(context_lessons_for_regime, dict) else None
        ),
    }
    for evidence_key, evidence_value in upstream_regime_evidence.items():
        if evidence_key not in advanced_input and isinstance(evidence_value, dict):
            advanced_input[evidence_key] = evidence_value

    advanced = run_advanced(advanced_input)

    extended_input = payload.get("extended_payload")
    if not isinstance(extended_input, dict):
        extended_input = {}
    extended = run_lessons_16_to_19(extended_input, observed_at_ms=observed)

    research_input = payload.get("research_payload")
    if not isinstance(research_input, dict):
        research_input = {}
    research = run_lessons_21_to_24(research_input, observed_at_ms=observed)

    # Lessons 26-29 are separate analytic evidence producers. Adapt only explicit
    # source fields; never fabricate a candle, timestamp, rule, or provider.
    raw_training = payload.get("previous_day_candle_training")
    if isinstance(raw_training, dict):
        training26 = dict(raw_training)
        if "trained_rules" not in training26 and isinstance(training26.get("trained_rule_ids"), (list, tuple)):
            training26["trained_rules"] = [
                {"rule_id": rule_id} for rule_id in training26["trained_rule_ids"]
            ]
    else:
        training26 = raw_training
    raw_daily = payload.get("previous_day_candle_observations")
    if isinstance(raw_daily, dict):
        daily26 = dict(raw_daily)
        if isinstance(daily26.get("bars"), (list, tuple)):
            daily26["bars"] = [
                {**row, "evidence_id": row.get("evidence_id") or
                 f"daily-candle:{daily26.get('source_id')}:{row.get('open_time_ms')}"}
                if isinstance(row, dict) else row
                for row in daily26["bars"]
            ]
    else:
        daily26 = raw_daily
    market26 = evaluate_previous_day_candle_learning(
        training26, daily26, observed_at_ms=observed
    )
    dynamics_payload = payload.get("market_dynamics_payload")
    if not isinstance(dynamics_payload, dict):
        dynamics_payload = {}
    lesson27 = analyze_volatility_clustering(
        dynamics_payload.get("returns"), observed_at_ms=observed,
        policy=dynamics_payload.get("volatility_policy", {}),
    )
    lesson28 = analyze_cross_sectional_strength(
        dynamics_payload.get("peer_observations"), observed_at_ms=observed,
        policy=dynamics_payload.get("peer_policy", {}),
    )
    lesson29 = analyze_candidate_exposure_risk(
        dynamics_payload.get("candidate_exposures"), observed_at_ms=observed,
        policy=dynamics_payload.get("exposure_policy", {}),
    )
    market_dynamics = {"status": "shadow_only", "mode": "SHADOW_ONLY",
        "lessons": {"26": market26, "27": lesson27, "28": lesson28, "29": lesson29}}

    results = {}
    for lesson_id, key in (
        (1, "lesson_1_market_structure"),
        (2, "lesson_2_candles"),
        (3, "lesson_3_returns_risk"),
        (4, "lesson_4_volume_quality"),
        (5, "lesson_5_trend_structure"),
    ):
        result = foundation.get(key) if isinstance(foundation, dict) else None
        if not isinstance(result, dict):
            result = {"lesson": lesson_id, "status": "not_evaluated", "score": None}
        results[str(lesson_id)] = result

    context_lessons = context.get("lessons", {}) if isinstance(context, dict) else {}
    for lesson_id in range(6, 11):
        result = context_lessons.get(str(lesson_id)) if isinstance(context_lessons, dict) else None
        if not isinstance(result, dict):
            result = {"lesson": lesson_id, "status": "not_evaluated", "score": None}
        results[str(lesson_id)] = result

    advanced_lessons = advanced.get("lessons", {}) if isinstance(advanced, dict) else {}
    for lesson_id in range(11, 16):
        result = advanced_lessons.get(str(lesson_id)) if isinstance(advanced_lessons, dict) else None
        if not isinstance(result, dict):
            result = {"lesson": lesson_id, "status": "not_evaluated", "score": None}
        results[str(lesson_id)] = result

    extended_lessons = extended.get("lessons", {}) if isinstance(extended, dict) else {}
    for lesson_id in range(16, 20):
        result = extended_lessons.get(str(lesson_id)) if isinstance(extended_lessons, dict) else None
        if not isinstance(result, dict):
            result = {"lesson": lesson_id, "status": "not_evaluated", "score": None}
        results[str(lesson_id)] = result

    research_lessons = research.get("lessons", {}) if isinstance(research, dict) else {}
    for lesson_id in range(21, 25):
        result = research_lessons.get(str(lesson_id)) if isinstance(research_lessons, dict) else None
        if not isinstance(result, dict):
            result = {"lesson": lesson_id, "status": "not_evaluated", "score": None}
        results[str(lesson_id)] = result

    market_lessons = market_dynamics.get("lessons", {})
    for lesson_id in range(26, 30):
        result = market_lessons.get(str(lesson_id)) if isinstance(market_lessons, dict) else None
        if not isinstance(result, dict):
            result = {"lesson": lesson_id, "status": "not_evaluated", "score": None}
        results[str(lesson_id)] = result

    # Lesson 20 is a deterministic internal checkpoint over lessons 1-19,
    # not an independent evidence vote and never an extra score contribution.
    checkpoint_statuses = {
        str(lesson_id): results[str(lesson_id)].get("status", "not_evaluated")
        for lesson_id in range(1, 20)
    }
    checkpoint = {
        "version": VERSION, "lesson": 20, "status": "available",
        "role": "non_voting_coordination_checkpoint",
        "independent_vote": False, "score": None, "stance": "unknown",
        "source_id": "storm_genesis_internal_checkpoint",
        "observed_at_ms": observed, "available_at_ms": observed,
        "evidence_ids": [f"checkpoint:{lesson_id}" for lesson_id in range(1, 20)],
        "event_ids": [], "upstream_lesson_statuses": checkpoint_statuses,
    }
    results["20"] = checkpoint

    metadata = payload.get("lesson_evidence_metadata", {})
    if not isinstance(metadata, dict):
        metadata = {}
    wrapped_results = {}
    for lesson_id in (*range(1, 25), *range(26, 30)):
        item_meta = metadata.get(str(lesson_id), metadata.get(lesson_id, {}))
        if lesson_id == 20:
            item_meta = {}
        if not isinstance(item_meta, dict):
            item_meta = {}
        wrapped_results[str(lesson_id)] = {
            "result": results[str(lesson_id)],
            "instrument_id": item_meta.get(
                "instrument_id", results[str(lesson_id)].get("instrument_id")
            ),
            "candidate_instrument_id": item_meta.get(
                "candidate_instrument_id",
                results[str(lesson_id)].get("candidate_instrument_id"),
            ),
            "source_id": item_meta.get("source_id", results[str(lesson_id)].get("source_id")),
            "source_ids": item_meta.get("source_ids", results[str(lesson_id)].get("source_ids", [])),
            "observed_at_ms": item_meta.get("observed_at_ms", results[str(lesson_id)].get("observed_at_ms")),
            "available_at_ms": item_meta.get("available_at_ms", results[str(lesson_id)].get("available_at_ms")),
            "evidence_ids": item_meta.get("evidence_ids", results[str(lesson_id)].get("evidence_ids", [])),
            "event_ids": item_meta.get("event_ids", results[str(lesson_id)].get("event_ids", [])),
            "stance": item_meta.get("stance", results[str(lesson_id)].get("stance", "unknown")),
        }

    # Lesson 25 is the analytic coordinator, not an independent evidence vote.
    consensus = aggregate_genesis_evidence(
        wrapped_results,
        observed_at_ms=observed,
        previous_day_candle_training=payload.get("previous_day_candle_training"),
        previous_day_candle_observations=payload.get("previous_day_candle_observations"),
        candidate_id=payload.get("candidate_id"),
        candidate_instrument_id=payload.get("candidate_instrument_id"),
    )
    audit_results = dict(wrapped_results)
    audit_results["25"] = {
        "status": "available", "stance": "unknown", "independent_vote": False,
        "source_id": "storm_genesis_lesson25_coordinator",
        "observed_at_ms": observed, "available_at_ms": observed,
        "evidence_ids": ["lesson25:aggregate"], "event_ids": [],
    }
    lesson30 = coordinate_lessons_1_to_29(
        audit_results, observed_at_ms=observed,
        previous_day_candle_training=training26,
        previous_day_candle_observations=daily26,
    )

    # Lessons 31-34 add distinct evidence families; lesson 35 performs a
    # domain-balanced, non-trading consensus vote across lessons 1-34.
    lessons35_payload = payload.get("lessons_31_to_35_payload")
    if not isinstance(lessons35_payload, dict):
        lessons35_payload = {}
    else:
        lessons35_payload = dict(lessons35_payload)
    upstream_34 = dict(wrapped_results)
    upstream_34["25"] = {
        "result": {
            **consensus, "lesson": 25, "status": "available",
            "coordinator_status": consensus.get("status"),
        },
        "status": "available", "stance": "unknown",
        "source_id": "storm_genesis_lesson25_coordinator",
        "observed_at_ms": observed, "available_at_ms": observed,
        "evidence_ids": ["lesson25:aggregate"], "event_ids": [],
    }
    upstream_34["30"] = {
        "result": lesson30, "status": lesson30.get("status", "partial"),
        "stance": "unknown", "source_id": "storm_genesis_lesson30_audit",
        "observed_at_ms": observed, "available_at_ms": observed,
        "evidence_ids": ["lesson30:integration-audit"], "event_ids": [],
    }
    lessons35_payload["lesson_results_1_to_30"] = upstream_34
    lessons35 = run_lessons_31_to_35(lessons35_payload, observed_at_ms=observed)

    # Lesson 40 receives the actual upstream 1-35 result wrappers plus the
    # four new evidence producers. Checkpoints remain non-voting.
    upstream_39 = dict(upstream_34)
    lesson35_results = lessons35.get("lessons", {})
    for lesson_id in ("31", "32", "33", "34", "35"):
        result = lesson35_results.get(lesson_id, {})
        upstream_39[lesson_id] = {
            "result": result,
            "status": result.get("status", "not_evaluated"),
            "stance": result.get("stance", "unknown"),
            "source_id": (
                result.get("source_id")
                or ("storm_genesis_lesson_35_coordinator" if lesson_id == "35" else None)
            ),
            "observed_at_ms": result.get("observed_at_ms"),
            "available_at_ms": (result.get("available_at_ms")
                                  if result.get("available_at_ms") is not None
                                  else observed if lesson_id == "35" else None),
            "evidence_ids": result.get("evidence_ids", []),
            "event_ids": result.get("event_ids", []),
        }
    lessons40_payload = payload.get("lessons_36_to_40_payload")
    if not isinstance(lessons40_payload, dict):
        lessons40_payload = {}
    else:
        lessons40_payload = dict(lessons40_payload)
    lessons40_payload["lesson_results_1_to_35"] = upstream_39
    lessons40 = run_lessons_36_to_40(lessons40_payload, observed_at_ms=observed)

    # Lessons 41-44 add liquidation, open-interest, order-book and aggressor-flow
    # evidence. Lesson 45 is a non-voting provenance/readiness audit of lessons 1-44.
    upstream_40 = dict(upstream_39)
    lessons40_results = lessons40.get("lessons", {})
    lesson40_result = lessons40_results.get("40", {})
    upstream_40["40"] = {
        "result": lesson40_result,
        "status": lesson40_result.get("status", "not_evaluated"),
        "stance": "unknown",
        "source_id": lesson40_result.get("source_id"),
        "source_ids": lesson40_result.get("source_ids", []),
        "observed_at_ms": lesson40_result.get("observed_at_ms"),
        "available_at_ms": lesson40_result.get("available_at_ms"),
        "evidence_ids": lesson40_result.get("evidence_ids", []),
        "event_ids": lesson40_result.get("event_ids", []),
    }
    lessons45_payload = payload.get("lessons_41_to_45_payload")
    if not isinstance(lessons45_payload, dict):
        lessons45_payload = {}
    else:
        lessons45_payload = dict(lessons45_payload)
    lessons45_payload["lesson_results_1_to_40"] = upstream_40
    lessons45 = run_lessons_41_to_45(lessons45_payload, observed_at_ms=observed)

    # Lessons 46-49 add distinct volatility/funding/depth context; Lesson 50
    # is a non-voting final audit of lessons 1-49.
    upstream_45 = dict(upstream_40)
    for lesson_key in ("41", "42", "43", "44", "45"):
        item = lessons45.get("lessons", {}).get(lesson_key, {})
        upstream_45[lesson_key] = {
            "result": item, "status": item.get("status", "not_evaluated"),
            "stance": item.get("stance", "unknown"),
            "source_id": item.get("source_id"), "source_ids": item.get("source_ids", []),
            "observed_at_ms": item.get("observed_at_ms"),
            "available_at_ms": item.get("available_at_ms"),
            "evidence_ids": item.get("evidence_ids", []),
            "event_ids": item.get("event_ids", []),
            "audit_ready": item.get("audit_ready"),
        }
    lessons50_payload = payload.get("lessons_46_to_50_payload")
    lessons50_payload = dict(lessons50_payload) if isinstance(lessons50_payload, dict) else {}
    lessons50_payload["lesson_results_1_to_45"] = upstream_45
    lessons50 = run_lessons_46_to_50(lessons50_payload, observed_at_ms=observed)

    # Lessons 51-54 add independent context families. Lesson 55 is a
    # non-voting provenance/completeness audit that requires lesson 50 readiness.
    upstream_50 = dict(upstream_45)
    lessons50_results = lessons50.get("lessons", {})
    for lesson_key in ("46", "47", "48", "49", "50"):
        item = lessons50_results.get(lesson_key, {})
        upstream_50[lesson_key] = {
            "result": item, "status": item.get("status", "not_evaluated"),
            "stance": item.get("stance", "unknown"),
            "source_id": item.get("source_id"), "source_ids": item.get("source_ids", []),
            "observed_at_ms": item.get("observed_at_ms"),
            "available_at_ms": item.get("available_at_ms"),
            "evidence_ids": item.get("evidence_ids", []),
            "event_ids": item.get("event_ids", []),
            "audit_ready": item.get("audit_ready"),
        }
    from backend.learning.storm_genesis_lessons_51_55 import run_lessons_51_to_55
    lessons55_payload = payload.get("lessons_51_to_55_payload")
    lessons55_payload = dict(lessons55_payload) if isinstance(lessons55_payload, dict) else {}
    lessons55_payload["lesson_results_1_to_50"] = upstream_50
    lessons55 = run_lessons_51_to_55(lessons55_payload, observed_at_ms=observed)

    # Lessons 56-59 build independent news evidence and descriptive closed-bar
    # reactions. Lesson 60 audits stage completeness and rolls up existing domain
    # ballots; it adds no independent lesson vote.
    upstream_55 = dict(upstream_50)
    lessons55_results = lessons55.get("lessons", {})
    for lesson_key in ("51", "52", "53", "54", "55"):
        item = lessons55_results.get(lesson_key, {})
        upstream_55[lesson_key] = {
            "result": item, "status": item.get("status", "not_evaluated"),
            "stance": item.get("stance", "unknown"),
            "source_id": item.get("source_id"), "source_ids": item.get("source_ids", []),
            "observed_at_ms": item.get("observed_at_ms"),
            "available_at_ms": item.get("available_at_ms"),
            "evidence_ids": item.get("evidence_ids", []),
            "event_ids": item.get("event_ids", []),
            "audit_ready": item.get("audit_ready"),
        }
    from backend.learning.storm_genesis_lessons_56_60 import run_lessons_56_to_60
    lessons56_payload = payload.get("lessons_56_to_60_payload")
    lessons56_payload = dict(lessons56_payload) if isinstance(lessons56_payload, dict) else {}
    # Bridge the exact RSS records and per-provider timestamps returned by the
    # existing V23 News panel into L56. Preserve explicit caller payload values.
    news_alert = payload.get("news_alert")
    news_feed = news_alert.get("genesis_news_feed") if isinstance(news_alert, dict) else None
    if isinstance(news_feed, dict):
        if "articles" not in lessons56_payload:
            lessons56_payload["articles"] = news_feed.get("articles", [])
        if "feed_metadata" not in lessons56_payload:
            lessons56_payload["feed_metadata"] = news_feed.get("feeds", {})
        if "target_asset" not in lessons56_payload:
            lessons56_payload["target_asset"] = (
                news_feed.get("symbol") or news_alert.get("asset")
            )
        if "asset_alias_registry" not in lessons56_payload:
            aliases = news_feed.get("asset_alias_registry")
            if not isinstance(aliases, dict):
                aliases = payload.get("news_asset_alias_registry")
            if isinstance(aliases, dict):
                lessons56_payload["asset_alias_registry"] = aliases
        # Conservative deterministic defaults for provenance freshness and
        # duplicate-story grouping. The reaction lesson still requires caller-
        # supplied closed bars and an explicit interval policy.
        lessons56_payload.setdefault("article_policy", {
            "max_age_ms": 900_000, "max_future_skew_ms": 2_000,
        })
        lessons56_payload.setdefault("syndication_policy", {
            "title_similarity_threshold": 0.94,
            "max_publication_skew_ms": 7_200_000,
        })
    if "closed_bars" not in lessons56_payload:
        reaction = payload.get("news_reaction_payload")
        if isinstance(reaction, dict):
            lessons56_payload["closed_bars"] = reaction.get("closed_bars", [])
            for key in ("reaction_policy",):
                if key in reaction and key not in lessons56_payload:
                    lessons56_payload[key] = reaction[key]
    lessons56_payload["lesson_results_1_to_55"] = upstream_55
    lessons56 = run_lessons_56_to_60(lessons56_payload, observed_at_ms=observed)

    # Lesson 64 consumes the exact V23 News API payload when the caller supplies
    # it. A panel-only packet is never mistaken for a complete L1-L64 audit.
    upstream_60 = dict(upstream_55)
    lessons56_results = lessons56.get("lessons", {})
    for lesson_key in ("56", "57", "58", "59", "60"):
        item = lessons56_results.get(lesson_key, {})
        upstream_60[lesson_key] = {
            "result": item, "status": item.get("status", "not_evaluated"),
            "stance": item.get("stance", "unknown"),
            "source_id": item.get("source_id"), "source_ids": item.get("source_ids", []),
            "observed_at_ms": item.get("observed_at_ms"),
            "available_at_ms": item.get("available_at_ms"),
            "evidence_ids": item.get("evidence_ids", []),
            "event_ids": item.get("event_ids", []),
            "audit_ready": item.get("audit_ready"),
        }
    from backend.learning.storm_genesis_lessons_61_64 import run_lessons_61_to_64
    lessons64_payload = payload.get("lessons_61_to_64_payload")
    lessons64_payload = dict(lessons64_payload) if isinstance(lessons64_payload, dict) else {}
    if "news_alert" not in lessons64_payload and isinstance(payload.get("news_alert"), dict):
        lessons64_payload["news_alert"] = payload["news_alert"]
    lessons64_payload["lesson_results_1_to_60"] = upstream_60
    lessons64 = run_lessons_61_to_64(lessons64_payload, observed_at_ms=observed)
    curriculum_grading = build_curriculum_grading()
    return {
        "engine": "storm_genesis", "version": VERSION,
        "status": "shadow_only", "mode": "SHADOW_ONLY",
        "read_only": True, "real_orders_enabled": False,
        "affects_radar_membership": False, "affects_radar_order": False,
        "affects_radar_rank": False,
        "as_of_ms": observed,
        "curriculum_grading": curriculum_grading,
        "lesson_1_to_5": foundation,
        "lesson_6_to_10": context,
        "lesson_11_to_15": advanced,
        "lesson_16_to_19": extended,
        "lesson_20_coordination_checkpoint": checkpoint,
        "lesson_21_to_24": research,
        "lesson_26_to_29": market_dynamics,
        "lesson_25_final_coordination": consensus,
        "lesson_30_final_integration_audit": lesson30,
        "lesson_31_to_34": {
            key: value for key, value in lessons35.get("lessons", {}).items()
            if key in {"31", "32", "33", "34"}
        },
        "lesson_35_final_consensus": lessons35.get("lessons", {}).get("35", {}),
        "lesson_35_consensus_vote": lessons35.get("consensus_vote", "ABSTAIN"),
        "lesson_35_vote_ready": lessons35.get("vote_ready", False),
        "lesson_36_to_39": {
            key: value for key, value in lessons40.get("lessons", {}).items()
            if key in {"36", "37", "38", "39"}
        },
        "lesson_40_final_consensus": lessons40.get("lessons", {}).get("40", {}),
        "lesson_40_consensus_vote": lessons40.get("consensus_vote", "ABSTAIN"),
        "lesson_40_vote_ready": lessons40.get("vote_ready", False),
        "lesson_41_to_44": {
            key: value for key, value in lessons45.get("lessons", {}).items()
            if key in {"41", "42", "43", "44"}
        },
        "lesson_45_final_audit": lessons45.get("lessons", {}).get("45", {}),
        "lesson_45_audit_ready": lessons45.get("audit_ready", False),
        "lesson_46_to_49": {
            key: value for key, value in lessons50.get("lessons", {}).items()
            if key in {"46", "47", "48", "49"}
        },
        "lesson_50_final_audit": lessons50.get("lessons", {}).get("50", {}),
        "lesson_50_audit_ready": lessons50.get("audit_ready", False),
        "lesson_51_to_54": {
            key: value for key, value in lessons55.get("lessons", {}).items()
            if key in {"51", "52", "53", "54"}
        },
        "lesson_55_final_audit": lessons55.get("lessons", {}).get("55", {}),
        "lesson_55_audit_ready": lessons55.get("audit_ready", False),
        "lesson_56_to_59": {
            key: value for key, value in lessons56.get("lessons", {}).items()
            if key in {"56", "57", "58", "59"}
        },
        "lesson_60_stage_audit": lessons56.get("lessons", {}).get("60", {}),
        "lesson_60_audit_ready": lessons56.get("audit_ready", False),
        "lesson_60_consensus_vote": lessons56.get("lessons", {}).get("60", {}).get("consensus_vote", "ABSTAIN"),
        "lesson_60_vote_ready": lessons56.get("lessons", {}).get("60", {}).get("vote_ready", False),
        "lesson_60_ballot_lesson_ids": lessons56.get("lessons", {}).get("60", {}).get("ballot_lesson_ids", []),
        "lesson_60_non_neutral_domain_count": lessons56.get("lessons", {}).get("60", {}).get("non_neutral_domain_count", 0),
        "lesson_60_consensus_semantics": lessons56.get("lessons", {}).get("60", {}).get("consensus_semantics"),
        "lesson_61_to_63": {
            key: value for key, value in lessons64.get("lessons", {}).items()
            if key in {"61", "62", "63"}
        },
        "lesson_64_news_bridge": lessons64.get("lessons", {}).get("64", {}),
        "lesson_64_news_packet_ready": lessons64.get("news_packet_ready", False),
        "lesson_64_bridge_ready": lessons64.get("bridge_ready", False),
        "lesson_64_full_curriculum_ready": lessons64.get("full_curriculum_ready", False),
        "lesson_20_final_coordination": consensus,
        "legacy_final_coordination_alias": "lesson_20_final_coordination",
        "consensus": consensus,
        "lesson_score_aggregation": consensus.get("lesson_score_aggregation", {}),
        "lesson_30_integration_gate": lesson30["integration_gate"],
        "genesis_score": consensus.get("genesis_score"),
        "verdict": "UNKNOWN", "badge": "neutral",
    }
