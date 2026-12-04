"""Cross-lesson evidence coordination for Storm Genesis.

This module defines the final decision contract but intentionally does not score,
approve, or reject candidates until a separately versioned calibration has been
validated out-of-sample. It is read-only and sidecar-only.
"""
from __future__ import annotations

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
                  "insufficient_history", "insufficient_universe",
                  "insufficient_or_stale_evidence", "incompatible_market_metadata",
                  "unavailable", "invalid_data", "invalid_input",
                  "invalid_request", "not_evaluated"}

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


def _extract_lesson(item: Any) -> dict:
    """Extract a lesson and flag contradictory wrapper/result status metadata."""
    if not isinstance(item, dict):
        return {"status": "not_evaluated", "wrapper": {}, "result": {},
                "status_conflict": False}
    nested = item.get("result")
    if isinstance(nested, dict):
        outer_status, inner_status = item.get("status"), nested.get("status")
        conflict = (outer_status is not None and inner_status is not None
                    and outer_status != inner_status)
        return {"status": "invalid_data" if conflict else
                (inner_status if inner_status is not None else outer_status or "not_evaluated"),
                "wrapper": item, "result": nested, "status_conflict": conflict}
    return {"status": item.get("status", "not_evaluated"),
            "wrapper": item, "result": item, "status_conflict": False}


def _identity_declaration_invalid(container: dict, field: str) -> bool:
    """Reject malformed or duplicate identity declarations instead of normalizing them away."""
    if field not in container:
        return False
    value = container.get(field)
    if not isinstance(value, (list, tuple)):
        return True
    normalized = []
    for item in value:
        text = _string(item)
        if text is None:
            return True
        normalized.append(text)
    return len(normalized) != len(set(normalized))


def _scalar_identity_invalid(container: dict, field: str) -> bool:
    return field in container and container.get(field) is not None and _string(container.get(field)) is None


def _merged_ids(*values: Any) -> list[str]:
    merged = set()
    for value in values:
        merged.update(_list_strings(value))
    return sorted(merged)


def _timestamp_conflict(wrapper: dict, result: dict, field: str) -> bool:
    outer, inner = wrapper.get(field), result.get(field)
    return outer is not None and inner is not None and outer != inner


def _previous_day_component(value: Any, observed_at_ms: int, *, training: bool) -> dict:
    if not isinstance(value, dict):
        return {"status": "missing", "usable": False, "reason": "component_missing"}
    status = value.get("status")
    source = _string(value.get("source_id"))
    available = _positive_int(value.get("available_at_ms"))
    available_ok = available is not None and available <= observed_at_ms
    if training:
        raw_rules = value.get("trained_rule_ids")
        rules = _list_strings(raw_rules)
        rule_identity_valid = (
            isinstance(raw_rules, (list, tuple))
            and len(rules) == len(raw_rules)
            and bool(rules)
            and len(rules) == len(set(rules))
        )
        usable = (
            status == "available" and source is not None
            and rule_identity_valid and available_ok
        )
        return {
            "status": status if isinstance(status, str) else "invalid",
            "usable": usable, "source_id": source,
            "trained_rule_count": len(rules) if rule_identity_valid else 0,
            "invalid_rule_identity": not rule_identity_valid,
            "reason": None if usable else (
                "training_rule_identity_malformed_or_duplicated"
                if not rule_identity_valid else
                "training_rules_or_provenance_not_verified"
            ),
        }

    as_of = _positive_int(value.get("as_of_ms"))
    timezone = _string(value.get("timezone"))
    bars = value.get("bars")
    valid_bars = []
    invalid = 0
    seen_open_times = set()
    seen_evidence_ids = set()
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
                    or close_time > observed_at_ms or row_available is None
                    or row_available < close_time or row_available > observed_at_ms
                    or evidence_id is None or open_time in seen_open_times
                    or evidence_id in seen_evidence_ids):
                invalid += 1
                continue
            seen_open_times.add(open_time)
            seen_evidence_ids.add(evidence_id)
            valid_bars.append(row)
    chronological = sorted(
        valid_bars, key=lambda row: _positive_int(row.get("open_time_ms")) or 0
    )
    if any(
        _positive_int(left.get("close_time_ms")) > _positive_int(right.get("open_time_ms"))
        for left, right in zip(chronological, chronological[1:])
    ):
        invalid += 1
    usable = (
        status == "available" and source is not None and available_ok
        and as_of is not None and as_of <= observed_at_ms
        and timezone is not None and value.get("fully_closed") is True
        and bool(valid_bars) and invalid == 0
    )
    return {
        "status": status if isinstance(status, str) else "invalid",
        "usable": usable, "source_id": source,
        "bar_count": len(valid_bars), "invalid_bar_count": invalid,
        "timezone": timezone, "as_of_ms": as_of,
        "reason": None if usable else "closed_daily_candle_evidence_or_provenance_incomplete",
    }


def aggregate_genesis_evidence(
    lesson_results: dict,
    *,
    observed_at_ms: int,
    previous_day_candle_training: dict,
    previous_day_candle_observations: dict,
    candidate_id: str | None = None,
    calibration_registry: dict | None = None,
) -> dict:
    """Coordinate analytic lessons 1-24 and 26-29; lessons 20/25/30 never vote."""
    observed = _positive_int(observed_at_ms)
    base = {
        "engine": "storm_genesis",
        "version": VERSION,
        "mode": "SHADOW_ONLY",
        "score_semantics": "evidence_quality_not_profit_probability",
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
    invalid_identity_lessons = []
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
        metadata_conflict = extracted.get("status_conflict", False)
        identity_invalid = any(
            _identity_declaration_invalid(container, field)
            for container in (wrapper, result)
            for field in ("source_ids", "evidence_ids", "event_ids")
        ) or any(
            _scalar_identity_invalid(container, "source_id")
            for container in (wrapper, result)
        )
        if identity_invalid:
            invalid_identity_lessons.append(lesson_id)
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
        time_valid = (not metadata_conflict and not time_conflict
                      and as_of is not None and available is not None
                      and as_of <= observed and available <= observed)
        if status not in ("available", "ok"):
            partial.append(lesson_id)
        normalized[lesson_id] = {
            "status": status, "stance": stance,
            "evidence_ids": sorted(set(evidence_ids)),
            "event_ids": sorted(set(event_ids)),
            "source_id": source, "source_ids": sorted(set(source_ids)),
            "observed_at_ms": as_of,
            "available_at_ms": available, "time_valid": time_valid,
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
        supports = [lesson_id for lesson_id in lesson_ids if lesson_id != 20
                    and normalized[lesson_id]["status"] in ("available", "ok")
                    and normalized[lesson_id].get("time_valid") is True
                    and normalized[lesson_id]["stance"] == "supports"]
        contradicts = [lesson_id for lesson_id in lesson_ids if lesson_id != 20
                       and normalized[lesson_id]["status"] in ("available", "ok")
                       and normalized[lesson_id].get("time_valid") is True
                       and normalized[lesson_id]["stance"] == "contradicts"]
        domains[domain] = {
            "lessons": lesson_ids,
            "available_lessons": available_ids,
            "partial_lessons": partial_ids,
            "coverage_count": len(available_ids),
            "coverage_required": len(lesson_ids),
            "stance_summary": {
                "supports": supports, "contradicts": contradicts,
                "neutral": [i for i in lesson_ids if normalized[i]["stance"] == "neutral"],
                "unknown": [i for i in lesson_ids if normalized[i]["stance"] == "unknown"],
            },
            "conflict": bool(supports and contradicts),
        }

    event_owners = {}
    for lesson_id, item in normalized.items():
        for event_id in item["event_ids"]:
            event_owners.setdefault(event_id, []).append(lesson_id)
    overlaps = [
        {"event_id": event_id, "lesson_ids": sorted(set(owners))}
        for event_id, owners in sorted(event_owners.items())
        if len(set(owners)) > 1
    ]
    evidence_owners = {}
    for lesson_id, item in normalized.items():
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
        if item["status"] in ("available", "ok") and item.get("time_valid") is not True
    ]
    domain_conflicts = [name for name, item in domains.items() if item["conflict"]]

    lesson15_result = normalized[15].get("result", {})
    lesson15_quality = lesson15_result.get("quality", {}) if isinstance(lesson15_result, dict) else {}
    data_gate = (
        normalized[15]["status"] == "available"
        and normalized[15].get("time_valid") is True
        and isinstance(lesson15_result, dict)
        and lesson15_result.get("evidence_gate") == "pass"
        and isinstance(lesson15_quality, dict)
        and lesson15_quality.get("interval_spacing_verified") is True
    )
    candle_gate = training["usable"] and daily["usable"]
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
    if invalid_identity_lessons:
        reasons.append("LESSON_PROVENANCE_IDENTITY_MALFORMED_OR_DUPLICATED")

    # A caller-supplied flag can never turn scoring on. Calibration must be
    # registered and independently validated by a later reviewed release.
    calibration = {
        "registry_supplied": isinstance(calibration_registry, dict),
        "calibration_activated": False,
        "reason": "scoring_activation_requires_separate_reviewed_oos_release",
    }
    return {
        **base,
        "status": "evidence_assembled_not_decision_ready",
        "candidate_id": _string(candidate_id),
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
            "invalid_identity_lessons": sorted(set(invalid_identity_lessons)),
            "all_lessons_present": all_lessons_present,
            "all_domains_covered": all_domains_covered,
        },
        "domains": domains,
        "previous_day_candle_evidence": {
            "training": training, "observations": daily,
            "mandatory": True,
            "both_components_usable": candle_gate,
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
        },
        "conflicts": {
            "domains_with_internal_conflict": domain_conflicts,
            "stance_is_caller_asserted_not_inferred_from_raw_numbers": True,
        },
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
            }
            for lesson_id, item in normalized.items()
        },
        "calibration": calibration,
        "decision_readiness": "BLOCKED_SCORING_NOT_CALIBRATED",
        "reason_codes": sorted(set(reasons)),
        "genesis_score": None,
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
        evaluate_previous_day_candle_learning, resolve_previous_day_candle_inputs,
        analyze_volatility_clustering,
        analyze_cross_sectional_strength, analyze_candidate_exposure_risk,
        coordinate_lessons_1_to_29,
    )
    from .storm_genesis_lessons_31_35 import run_lessons_31_to_35
    from .storm_genesis_lessons_36_40 import run_lessons_36_to_40
    from .storm_genesis_lessons_41_45 import run_lessons_41_to_45
    from .storm_genesis_lessons_46_50 import run_lessons_46_to_50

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
    # Resolve Lesson 26 exactly once. Explicit app payloads remain authoritative;
    # otherwise the same verified 1d history adapter used by the 26-30 runner
    # can split, train and evaluate historical candles without synthetic IDs.
    lesson26_resolution = resolve_previous_day_candle_inputs({
        "previous_day_training": payload.get("previous_day_candle_training"),
        "daily_candles": payload.get("previous_day_candle_observations"),
        "lesson26_daily_history": payload.get("lesson26_daily_history"),
        "lesson26_training_cutoff_time_ms": payload.get("lesson26_training_cutoff_time_ms"),
        "lesson26_evaluation_start_time_ms": payload.get("lesson26_evaluation_start_time_ms"),
        "previous_day_training_policy": payload.get(
            "previous_day_candle_training_policy",
            payload.get("previous_day_training_policy", {}),
        ),
    }, observed_at_ms=observed)
    training26 = lesson26_resolution["training"]
    daily26 = lesson26_resolution["daily_candles"]
    if lesson26_resolution["status"] == "available":
        market26 = evaluate_previous_day_candle_learning(
            training26, daily26, observed_at_ms=observed
        )
    else:
        market26 = {
            "version": "storm-genesis-market-dynamics-v1",
            "lesson": 26, "status": lesson26_resolution["status"],
            "score": None, "stance": "unknown", "observed_at_ms": observed,
            "available_at_ms": None, "source_id": None,
            "source_ids": [], "evidence_ids": [], "event_ids": [],
            "reason": lesson26_resolution.get("reason"),
            "read_only": True, "real_orders_enabled": False,
            "training_and_market_evidence_separate": True,
        }
    market26["lesson26_input_mode"] = lesson26_resolution["input_mode"]
    market26["history_split_verified"] = lesson26_resolution["history_adapter"].get(
        "point_in_time_split_verified", False
    )
    market26["history_adapter_status"] = lesson26_resolution["history_adapter"].get("status")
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
        "lesson26_input_mode": lesson26_resolution["input_mode"],
        "lesson26_history_adapter": lesson26_resolution["history_adapter"],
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
        previous_day_candle_training=training26,
        previous_day_candle_observations=daily26,
        candidate_id=payload.get("candidate_id"),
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

    # Flat, UI/API-friendly runtime view. No engineering/curriculum grade is produced.
    lesson_results = {str(key): value for key, value in results.items()}
    lesson_results["25"] = consensus
    lesson_results["30"] = lesson30
    for lesson_id in range(31, 35):
        lesson_results[str(lesson_id)] = lessons35.get("lessons", {}).get(str(lesson_id), {})
    lesson_results["35"] = lessons35.get("lessons", {}).get("35", {})
    for lesson_id in range(36, 40):
        lesson_results[str(lesson_id)] = lessons40.get("lessons", {}).get(str(lesson_id), {})
    lesson_results["40"] = lessons40.get("lessons", {}).get("40", {})
    for lesson_id in range(41, 45):
        lesson_results[str(lesson_id)] = lessons45.get("lessons", {}).get(str(lesson_id), {})
    lesson_results["45"] = lessons45.get("lessons", {}).get("45", {})
    for lesson_id in range(46, 50):
        lesson_results[str(lesson_id)] = lessons50.get("lessons", {}).get(str(lesson_id), {})
    lesson_results["50"] = lessons50.get("lessons", {}).get("50", {})
    for lesson_id in range(51, 55):
        lesson_results[str(lesson_id)] = lessons55.get("lessons", {}).get(str(lesson_id), {})
    lesson_results["55"] = lessons55.get("lessons", {}).get("55", {})
    for lesson_id in range(56, 60):
        lesson_results[str(lesson_id)] = lessons56.get("lessons", {}).get(str(lesson_id), {})
    lesson_results["60"] = lessons56.get("lessons", {}).get("60", {})
    for lesson_id in range(61, 64):
        lesson_results[str(lesson_id)] = lessons64.get("lessons", {}).get(str(lesson_id), {})
    lesson_results["64"] = lessons64.get("lessons", {}).get("64", {})
    for lesson_id in range(1, 65):
        item = lesson_results.get(str(lesson_id))
        if not isinstance(item, dict) or not item:
            lesson_results[str(lesson_id)] = {
                "lesson": lesson_id, "status": "not_evaluated", "score": None,
                "reason_codes": ["LESSON_RESULT_MISSING_FROM_RUNNER"],
            }

    status_fa = {
        "available": "اجرا شد؛ جزئیات و شواهد همین درس در خروجی موجود است.",
        "ok": "اجرا شد؛ جزئیات و شواهد همین درس در خروجی موجود است.",
        "partial": "بخشی از ورودی‌ها یا شواهد این درس ناقص است.",
        "insufficient_data": "دادهٔ کافی برای ارزیابی این درس وجود ندارد.",
        "insufficient_history": "تاریخچهٔ کافی برای ارزیابی این درس وجود ندارد.",
        "unavailable": "منبع یا دادهٔ موردنیاز این درس در دسترس نیست.",
        "not_evaluated": "این درس در این اجرا ارزیابی نشده است.",
        "invalid_data": "دادهٔ ورودی نامعتبر یا ناسازگار بوده و پذیرفته نشده است.",
        "invalid_input": "ساختار ورودی این درس معتبر نیست.",
        "invalid_request": "درخواست این درس معتبر نیست.",
    }
    lesson_explanations = []
    for lesson_id in range(1, 65):
        item = lesson_results[str(lesson_id)]
        status = str(item.get("status") or "not_evaluated")
        reason = item.get("reason") or item.get("error")
        reason_codes = item.get("reason_codes")
        reason_text = ", ".join(str(code) for code in reason_codes) if isinstance(reason_codes, (list, tuple)) and reason_codes else None
        explanation = status_fa.get(status, f"وضعیت اجرا: {status}")
        if reason:
            explanation += f" دلیل: {str(reason)[:500]}"
        elif reason_text:
            explanation += f" کدهای علت: {reason_text[:500]}"
        lesson_explanations.append({
            "lesson_id": lesson_id, "status": status,
            "score": item.get("score", item.get("score_1_to_10")),
            "stance": item.get("stance", "unknown"),
            "explanation_fa": explanation,
            "reason": reason, "reason_codes": reason_codes or [],
            "source_id": item.get("source_id"),
            "source_ids": item.get("source_ids", []),
            "evidence_ids": item.get("evidence_ids", []),
            "observed_at_ms": item.get("observed_at_ms"),
            "available_at_ms": item.get("available_at_ms"),
        })

    return {
        "engine": "storm_genesis", "version": VERSION,
        "status": "shadow_only", "mode": "SHADOW_ONLY",
        "read_only": True, "real_orders_enabled": False,
        "affects_radar_membership": False, "affects_radar_order": False,
        "affects_radar_rank": False,
        "as_of_ms": observed,
        "lesson_results": lesson_results,
        "lesson_explanations": lesson_explanations,
        "lesson_coverage": {
            "total": 64,
            "available": sum(1 for item in lesson_results.values() if item.get("status") in ("available", "ok")),
            "partial": sum(1 for item in lesson_results.values() if item.get("status") == "partial"),
            "not_evaluated": sum(1 for item in lesson_results.values() if item.get("status") == "not_evaluated"),
            "other_status": sum(1 for item in lesson_results.values() if item.get("status") not in ("available", "ok", "partial", "not_evaluated")),
        },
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
        "lesson_30_integration_gate": lesson30["integration_gate"],
        "genesis_score": None, "verdict": "UNKNOWN", "badge": "neutral",
    }
