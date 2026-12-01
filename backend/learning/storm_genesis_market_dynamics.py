"""Storm Genesis lessons 26-30: daily-candle learning, volatility persistence,
cross-sectional strength, candidate exposure risk, and 1-29 integration audit.

All functions are deterministic, read-only, point-in-time, and SHADOW_ONLY.
No function creates a trade instruction, score, or live-order side effect.
"""
from __future__ import annotations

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
    """Lesson 26: apply explicit, point-in-time candle rules to closed daily OHLCV.

    This produces descriptive pattern observations only. It never infers
    profitability, creates a directional ballot, or assigns a market score.
    """
    now = _int(observed_at_ms)
    if now is None or not isinstance(training, dict) or not isinstance(daily_candles, dict):
        return {**_base(26, "invalid_request", now),
                "reason": "training_and_daily_candle_objects_required"}
    train_source = _str(training.get("source_id"))
    train_available = _int(training.get("available_at_ms"))
    train_cutoff = _int(training.get("training_cutoff_ms"))
    train_instrument = _str(training.get("instrument_id"))
    rules = training.get("trained_rules")
    daily_source = _str(daily_candles.get("source_id"))
    daily_available = _int(daily_candles.get("available_at_ms"))
    daily_instrument = _str(daily_candles.get("instrument_id"))
    as_of = _int(daily_candles.get("as_of_ms"))
    timezone = _str(daily_candles.get("timezone"))
    interval = _int(daily_candles.get("interval_ms"))
    max_bar_age = _int(daily_candles.get("max_bar_age_ms"))
    bars = daily_candles.get("bars")
    if (training.get("status") != "available" or train_source is None
            or train_available is None or train_cutoff is None or train_instrument is None
            or not isinstance(rules, (list, tuple)) or not rules
            or daily_candles.get("status") != "available" or daily_source is None
            or daily_available is None or daily_instrument is None
            or as_of is None or as_of > now or timezone != "UTC"
            or interval != 86_400_000 or max_bar_age is None
            or max_bar_age < interval
            or daily_candles.get("fully_closed") is not True
            or not isinstance(bars, (list, tuple)) or not bars):
        return {**_base(26, "partial", now),
                "reason": "training_cutoff_asset_and_explicit_utc_daily_policy_required"}
    if train_instrument.casefold() != daily_instrument.casefold():
        return {**_base(26, "invalid_data", now),
                "reason": "training_daily_instrument_mismatch"}
    if (train_available > as_of or daily_available > as_of
            or train_cutoff > as_of or train_cutoff > train_available):
        return {**_base(26, "invalid_data", now),
                "reason": "training_or_daily_feed_available_after_as_of_cutoff"}
    rule_ids = []
    rule_by_id = {}
    for rule in rules:
        if not isinstance(rule, dict) or _str(rule.get("rule_id")) is None:
            return {**_base(26, "invalid_data", now), "reason": "invalid_trained_rule"}
        rule_id = rule["rule_id"].strip().casefold()
        if rule_id not in ("doji", "engulfing"):
            return {**_base(26, "partial", now),
                    "reason": "unsupported_trained_rule_definition"}
        if rule_id in rule_by_id:
            return {**_base(26, "invalid_data", now), "reason": "duplicate_trained_rule_id"}
        if rule_id == "doji":
            threshold = _num(rule.get("max_body_to_range", 0.1), minimum=0.0)
            if threshold is None or threshold <= 0 or threshold > 0.25:
                return {**_base(26, "invalid_data", now), "reason": "invalid_doji_rule_threshold"}
            rule_by_id[rule_id] = {"max_body_to_range": threshold}
        else:
            rule_by_id[rule_id] = {}
        rule_ids.append(rule_id)
    normalized = []
    seen = set()
    seen_evidence_ids = set()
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
                or closed > as_of or available < closed or available > as_of
                or closed - opened not in (86_400_000 - 1, 86_400_000)
                or opened % 86_400_000 != 0
                or opened in seen or evidence_id in seen_evidence_ids):
            return {**_base(26, "invalid_data", now),
                    "reason": "daily_ohlc_time_or_identity_invalid"}
        seen.add(opened)
        seen_evidence_ids.add(evidence_id)
        span = hi - lo
        normalized.append({
            "evidence_id": evidence_id, "open_time_ms": opened,
            "close_time_ms": closed, "available_at_ms": available,
            "open": op, "high": hi, "low": lo, "close": cl,
            "direction": "bullish" if cl > op
            else "bearish" if cl < op else "doji",
            "body_to_range": abs(cl-op)/span if span > 0 else 0.0,
        })
    normalized.sort(key=lambda item: item["open_time_ms"])
    if any(b["open_time_ms"] - a["open_time_ms"] != 86_400_000
           for a, b in zip(normalized, normalized[1:])):
        return {**_base(26, "invalid_data", now), "reason": "daily_bar_gap_detected"}
    latest_close = max(row["close_time_ms"] for row in normalized)
    latest_available = max(row["available_at_ms"] for row in normalized)
    if daily_available < latest_available or as_of - latest_close > max_bar_age:
        return {**_base(26, "partial", now),
                "reason": "daily_feed_coverage_or_freshness_insufficient"}

    matches = []
    for rule_id in sorted(rule_by_id):
        rule_matches = []
        if rule_id == "doji":
            threshold = rule_by_id[rule_id]["max_body_to_range"]
            for row in normalized:
                if row["body_to_range"] <= threshold:
                    rule_matches.append({
                        "pattern": "doji", "direction": "neutral",
                        "evidence_ids": [row["evidence_id"]],
                        "open_time_ms": row["open_time_ms"],
                    })
        elif rule_id == "engulfing":
            for previous, current in zip(normalized, normalized[1:]):
                prev_low = min(previous["open"], previous["close"])
                prev_high = max(previous["open"], previous["close"])
                curr_low = min(current["open"], current["close"])
                curr_high = max(current["open"], current["close"])
                bullish = (previous["close"] < previous["open"]
                           and current["close"] > current["open"]
                           and curr_low <= prev_low and curr_high >= prev_high)
                bearish = (previous["close"] > previous["open"]
                           and current["close"] < current["open"]
                           and curr_low <= prev_low and curr_high >= prev_high)
                if bullish or bearish:
                    rule_matches.append({
                        "pattern": "engulfing",
                        "direction": "bullish" if bullish else "bearish",
                        "evidence_ids": [previous["evidence_id"], current["evidence_id"]],
                        "open_time_ms": current["open_time_ms"],
                    })
        matches.append({
            "rule_id": rule_id, "match_count": len(rule_matches),
            "matches": rule_matches,
        })
    all_matches = [match for item in matches for match in item["matches"]]
    return {
        **_base(26, "available", now), "stance": "neutral",
        "available_at_ms": max(train_available, daily_available),
        "as_of_ms": as_of, "interval_ms": interval,
        "max_bar_age_ms": max_bar_age,
        "instrument_id": train_instrument,
        "training_cutoff_ms": train_cutoff,
        "source_ids": sorted({train_source, daily_source}),
        "evidence_ids": sorted({row["evidence_id"] for row in normalized}),
        "event_ids": sorted({
            f"lesson26:{train_instrument.casefold()}:{match['pattern']}:{match['open_time_ms']}"
            for match in all_matches
        }),
        "trained_rule_ids": sorted(rule_ids),
        "trained_rule_count": len(rule_ids),
        "daily_bar_count": len(normalized),
        "pattern_match_count": len(all_matches),
        "pattern_matches_by_rule": matches,
        "daily_candle_observations": [
            {key: row[key] for key in (
                "evidence_id", "open_time_ms", "close_time_ms", "available_at_ms",
                "direction", "body_to_range"
            )} for row in normalized
        ],
        "training_and_market_evidence_separate": True,
        "pattern_profitability_inferred": False,
        "directional_vote_created": False,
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
    max_abs_return = _num(policy.get("max_abs_return_pct"), minimum=0.0)
    if (None in (source, instrument, interval, min_count, max_age, threshold,
                 max_abs_return)
            or threshold > 1 or min_count < 5):
        return {**_base(27, "invalid_request", now),
                "reason": "explicit_volatility_policy_and_at_least_five_samples_required"}
    rows, seen = [], set()
    for row in returns:
        if not isinstance(row, dict):
            return {**_base(27, "invalid_data", now), "reason": "return_row_must_be_object"}
        stamp = _int(row.get("close_time_ms"))
        available = _int(row.get("available_at_ms"))
        value = _num(row.get("return_pct"))
        if (stamp is None or available is None or value is None
                or value <= -100.0 or abs(value) > max_abs_return
                or available < stamp or available > now or stamp > now
                or stamp in seen):
            return {**_base(27, "invalid_data", now), "reason": "invalid_or_duplicate_return_observation"}
        seen.add(stamp)
        rows.append((stamp, available, value))
    rows.sort()
    if len(rows) < min_count or now - rows[-1][0] > max_age:
        return {**_base(27, "insufficient_data", now), "reason": "insufficient_or_stale_return_history"}
    if any(b[0]-a[0] != interval for a, b in zip(rows, rows[1:])):
        return {**_base(27, "partial", now), "reason": "return_series_gap_or_interval_mismatch"}
    magnitudes = [abs(row[2]) for row in rows]
    left, right = magnitudes[:-1], magnitudes[1:]

    def _stable_mean(values):
        scale = max((abs(value) for value in values), default=0.0)
        if scale == 0:
            return 0.0
        return scale * (math.fsum(value / scale for value in values) / len(values))

    mean_left, mean_right = _stable_mean(left), _stable_mean(right)
    left_dev = [value - mean_left for value in left]
    right_dev = [value - mean_right for value in right]
    scale_left = max((abs(value) for value in left_dev), default=0.0)
    scale_right = max((abs(value) for value in right_dev), default=0.0)
    if scale_left == 0 or scale_right == 0:
        persistence = None
    else:
        normalized_left = [value / scale_left for value in left_dev]
        normalized_right = [value / scale_right for value in right_dev]
        numerator = math.fsum(a * b for a, b in zip(normalized_left, normalized_right))
        denominator = math.sqrt(
            math.fsum(a * a for a in normalized_left)
            * math.fsum(b * b for b in normalized_right)
        )
        persistence = numerator / denominator if denominator > 0 else None
    if persistence is not None and (
        not math.isfinite(persistence) or persistence < -1.000000000001
        or persistence > 1.000000000001
    ):
        return {**_base(27, "invalid_data", now), "reason": "non_finite_persistence"}
    if persistence is not None:
        persistence = min(1.0, max(-1.0, persistence))
    if persistence is None:
        return {**_base(27, "partial", now), "reason": "volatility_persistence_not_measurable"}
    stance = "neutral"
    state = "low_or_mixed_persistence"
    if persistence is not None and persistence >= threshold:
        state = "high_volatility_clustering"
        stance = "contradicts"
    return {
        **_base(27, "available", now), "stance": stance,
        "source_id": source, "source_ids": [source],
        "available_at_ms": max(row[1] for row in rows),
        "evidence_ids": [f"vol-cluster:{instrument}:{row[0]}" for row in rows],
        "instrument_id": instrument, "sample_count": len(rows),
        "lag1_abs_return_correlation": persistence,
        "volatility_persistence_state": state,
        "forecast_generated": False,
    }


def analyze_cross_sectional_strength(
    observations: Any, *, observed_at_ms: int, policy: dict,
) -> dict:
    """Lesson 28: compare candidate return with a point-in-time, homogeneous peer cohort."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(observations, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(28, "invalid_request", now), "reason": "observations_and_policy_required"}
    min_assets = _int(policy.get("min_assets"))
    max_age = _int(policy.get("max_age_ms"))
    threshold = _num(policy.get("relative_strength_threshold_pct"), minimum=0.0)
    max_abs_return = _num(policy.get("max_abs_return_pct"), minimum=0.0)
    snapshot = _int(policy.get("snapshot_time_ms"))
    candidate = _str(policy.get("candidate_instrument_id"))
    source = _str(policy.get("source_id"))
    return_window = _int(policy.get("return_window_ms"))
    quote = _str(policy.get("quote_currency"))
    market_type = _str(policy.get("market_type"))
    universe_snapshot_id = _str(policy.get("universe_snapshot_id"))
    candidate_side = _str(policy.get("candidate_side"))
    if (None in (min_assets, max_age, threshold, max_abs_return, snapshot,
                 candidate, source, return_window, quote, market_type,
                 universe_snapshot_id)
            or min_assets < 3 or candidate_side not in (None, "long", "short")):
        return {**_base(28, "invalid_request", now),
                "reason": "explicit_homogeneous_peer_cohort_policy_required"}
    if snapshot > now:
        return {**_base(28, "invalid_request", now),
                "reason": "peer_snapshot_must_not_be_in_future"}
    valid, ids = [], set()
    for row in observations:
        if not isinstance(row, dict):
            return {**_base(28, "invalid_data", now), "reason": "peer_row_must_be_object"}
        instrument = _str(row.get("instrument_id"))
        row_source = _str(row.get("source_id"))
        stamp, available = _int(row.get("snapshot_time_ms")), _int(row.get("available_at_ms"))
        value = _num(row.get("return_pct"))
        row_window = _int(row.get("return_window_ms"))
        row_quote = _str(row.get("quote_currency"))
        row_market = _str(row.get("market_type"))
        row_universe = _str(row.get("universe_snapshot_id"))
        if (None in (instrument, row_source, stamp, available, value,
                     row_window, row_quote, row_market, row_universe)
                or value <= -100.0 or abs(value) > max_abs_return
                or stamp != snapshot or available < stamp or available > now
                or now - stamp > max_age
                or row_source != source or row_window != return_window
                or row_quote.casefold() != quote.casefold()
                or row_market.casefold() != market_type.casefold()
                or row_universe != universe_snapshot_id):
            return {**_base(28, "partial", now),
                    "reason": "peer_snapshot_source_window_quote_or_market_mismatch"}
        instrument_key = instrument.casefold()
        if instrument_key in ids:
            return {**_base(28, "partial", now),
                    "reason": "duplicate_peer_instrument_identity"}
        ids.add(instrument_key)
        valid.append((instrument, instrument_key, available, value))
    if len(valid) < min_assets or candidate.casefold() not in ids:
        return {**_base(28, "partial", now), "reason": "candidate_or_minimum_peer_coverage_missing"}
    candidate_row = next(row for row in valid if row[1] == candidate.casefold())
    candidate_return = candidate_row[3]
    peers = sorted(row[3] for row in valid if row[1] != candidate.casefold())
    if len(peers) % 2:
        median_peer = peers[len(peers) // 2]
    else:
        lower, upper = peers[len(peers) // 2 - 1], peers[len(peers) // 2]
        median_peer = lower + (upper - lower) / 2.0
    relative = candidate_return - median_peer
    if not math.isfinite(median_peer) or not math.isfinite(relative):
        return {**_base(28, "invalid_data", now), "reason": "non_finite_relative_strength"}
    market_state = (
        "outperforming" if relative > 0 else
        "underperforming" if relative < 0 else "in_line"
    )
    if candidate_side is None:
        stance = "unknown"
    elif candidate_side == "long":
        stance = ("supports" if relative > 0 and relative >= threshold else
                  "contradicts" if relative < 0 and relative <= -threshold else "neutral")
    else:
        stance = ("supports" if relative < 0 and relative <= -threshold else
                  "contradicts" if relative > 0 and relative >= threshold else "neutral")
    if policy.get("survivorship_controlled") is not True:
        return {
            **_base(28, "partial", now),
            "reason": "historical_universe_survivorship_control_required",
            "source_id": source, "source_ids": [source],
            "candidate_instrument_id": candidate,
            "market_relative_state": market_state,
        }
    return {
        **_base(28, "available", now), "stance": stance,
        "source_id": source, "source_ids": [source],
        "available_at_ms": max(row[2] for row in valid),
        "evidence_ids": [f"relative-strength:{row[0]}:{snapshot}:{return_window}" for row in valid],
        "candidate_instrument_id": candidate, "candidate_side": candidate_side,
        "candidate_return_pct": candidate_return,
        "peer_median_return_pct": median_peer, "relative_strength_pct": relative,
        "market_relative_state": market_state,
        "peer_count": len(valid)-1, "snapshot_time_ms": snapshot,
        "return_window_ms": return_window, "quote_currency": quote,
        "market_type": market_type,
        "universe_snapshot_id": universe_snapshot_id,
        "survivorship_bias_controlled": True,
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
    snapshot = _int(policy.get("snapshot_time_ms"))
    max_age = _int(policy.get("max_age_ms"))
    max_weight = _num(policy.get("max_single_bucket_weight"), minimum=0.0)
    max_hhi = _num(policy.get("max_concentration_hhi"), minimum=0.0)
    if (None in (source, available, snapshot, max_age, max_weight, max_hhi)
            or max_weight > 1 or max_hhi > 1 or snapshot > now
            or available > now or available < snapshot):
        return {**_base(29, "invalid_request", now),
                "reason": "explicit_exposure_limits_and_snapshot_metadata_required"}
    if now - snapshot > max_age:
        return {**_base(29, "insufficient_data", now),
                "reason": "portfolio_exposure_snapshot_stale"}
    buckets, ids = {}, set()
    total = 0.0
    for row in exposures:
        if not isinstance(row, dict):
            return {**_base(29, "invalid_data", now), "reason": "exposure_row_must_be_object"}
        bucket = _str(row.get("risk_bucket"))
        exposure_id = _str(row.get("exposure_id"))
        weight = _num(row.get("weight"), minimum=0.0)
        bucket_key = bucket.casefold() if bucket is not None else None
        exposure_key = exposure_id.casefold() if exposure_id is not None else None
        if bucket_key is None or exposure_key is None or weight is None or exposure_key in ids:
            return {**_base(29, "invalid_data", now), "reason": "invalid_or_duplicate_exposure"}
        ids.add(exposure_key); buckets[bucket_key] = buckets.get(bucket_key, 0.0) + weight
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
        "snapshot_time_ms": snapshot, "max_age_ms": max_age,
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
    statuses, missing, invalid, unavailable = {}, [], [], []
    provenance_invalid, invalid_id_fields, duplicate_ids_within_lesson = [], [], []
    event_owners, evidence_owners = {}, {}
    for lesson_id in range(1, 30):
        item = lesson_results.get(str(lesson_id), lesson_results.get(lesson_id))
        if not isinstance(item, dict):
            missing.append(lesson_id)
            statuses[str(lesson_id)] = "missing"
            continue
        result = item.get("result") if isinstance(item.get("result"), dict) else item
        status = result.get("status", item.get("status", "not_evaluated"))
        accepted_status = status in {"available", "ok"} or (
            lesson_id == 25 and status == "evidence_assembled_not_decision_ready"
        )
        if status not in {"available", "ok", "partial", "insufficient_data",
                          "insufficient_history", "unavailable", "invalid_data",
                          "invalid_input", "invalid_request", "not_evaluated",
                          "evidence_assembled_not_decision_ready"}:
            invalid.append(lesson_id)
            status = "invalid_status"
            accepted_status = False
        elif status == "evidence_assembled_not_decision_ready" and lesson_id != 25:
            invalid.append(lesson_id)
            status = "invalid_status"
            accepted_status = False
        statuses[str(lesson_id)] = status
        if not accepted_status:
            unavailable.append(lesson_id)

        # Lesson 20 is a non-voting checkpoint; Lesson 25 is the coordinator.
        # All other available lessons must carry point-in-time source metadata.
        if accepted_status and lesson_id not in (20, 25):
            source_id = _str(result.get("source_id") or item.get("source_id"))
            source_ids = result.get("source_ids") or item.get("source_ids", [])
            source_list_valid = (
                isinstance(source_ids, (list, tuple))
                and bool(source_ids)
                and all(_str(value) is not None for value in source_ids)
            )
            observed = _int(result.get("observed_at_ms") or item.get("observed_at_ms"))
            available = _int(result.get("available_at_ms") or item.get("available_at_ms"))
            if (source_id is None and not source_list_valid
                    or observed is None or available is None
                    or observed > now or available > now):
                provenance_invalid.append(lesson_id)

        # Abstaining lessons must not poison otherwise valid evidence owners.
        # Lesson 20 and 25 are orchestration/checkpoint layers, not evidence owners.
        if (lesson_id in (20, 25) or not accepted_status
                or lesson_id in provenance_invalid):
            continue
        pending_ids = {}
        local_id_invalid = False
        for field in ("event_ids", "evidence_ids"):
            values = item.get(field, result.get(field, []))
            if values is None:
                values = []
            if not isinstance(values, (list, tuple)):
                invalid_id_fields.append({"lesson_id": lesson_id, "field": field})
                local_id_invalid = True
                continue
            local_seen = set()
            pending = []
            for value in values:
                if not isinstance(value, str) or not value.strip():
                    invalid_id_fields.append({"lesson_id": lesson_id, "field": field})
                    local_id_invalid = True
                    continue
                value = value.strip()
                if value in local_seen:
                    duplicate_ids_within_lesson.append({
                        "lesson_id": lesson_id, "field": field, "id": value,
                    })
                    local_id_invalid = True
                    continue
                local_seen.add(value)
                pending.append(value)
            pending_ids[field] = pending
        if not local_id_invalid:
            for field, owners in (("event_ids", event_owners), ("evidence_ids", evidence_owners)):
                for value in pending_ids.get(field, []):
                    owners.setdefault(value, []).append(lesson_id)

    training = evaluate_previous_day_candle_learning(
        previous_day_candle_training, previous_day_candle_observations,
        observed_at_ms=now,
    )
    event_overlap = [{"event_id": key, "lesson_ids": sorted(set(value))}
                     for key, value in sorted(event_owners.items()) if len(set(value)) > 1]
    evidence_overlap = [{"evidence_id": key, "lesson_ids": sorted(set(value))}
                        for key, value in sorted(evidence_owners.items()) if len(set(value)) > 1]
    overlap_found = bool(event_overlap or evidence_overlap)
    overlap_affected = {
        lesson_id for entry in event_overlap + evidence_overlap
        for lesson_id in entry["lesson_ids"]
    }
    local_invalid = {
        entry["lesson_id"] for entry in invalid_id_fields + duplicate_ids_within_lesson
    }
    excluded = (
        set(unavailable) | set(invalid) | set(provenance_invalid)
        | local_invalid | overlap_affected
    )
    voting_lesson_ids = [lesson_id for lesson_id in range(1, 30)
                         if lesson_id not in (20, 25)]
    eligible_lessons = [
        lesson_id for lesson_id in voting_lesson_ids
        if lesson_id not in excluded
        and statuses.get(str(lesson_id)) in ("available", "ok")
    ]
    coverage_complete = (
        not missing and not invalid and not unavailable and not provenance_invalid
        and not invalid_id_fields and not duplicate_ids_within_lesson
        and not overlap_found and training["status"] == "available"
    )
    integration_ready = bool(eligible_lessons)
    reasons = []
    if missing: reasons.append("LESSON_1_TO_29_COVERAGE_INCOMPLETE")
    if invalid: reasons.append("INVALID_LESSON_STATUS")
    if unavailable: reasons.append("LESSON_EVIDENCE_NOT_COMPLETE")
    if provenance_invalid: reasons.append("LESSON_PROVENANCE_OR_TIME_INVALID")
    if invalid_id_fields: reasons.append("EVENT_OR_EVIDENCE_ID_SCHEMA_INVALID")
    if duplicate_ids_within_lesson: reasons.append("DUPLICATE_ID_WITHIN_LESSON")
    if overlap_found: reasons.append("CROSS_LESSON_OVERLAP_REQUIRES_DEDUPLICATION")
    if training["status"] != "available": reasons.append("PREVIOUS_DAY_CANDLE_LEARNING_GATE_BLOCKED")
    return {
        **_base(30, "available" if coverage_complete else "partial", now),
        "role": "non_voting_final_integration_audit", "independent_vote": False,
        "lesson_statuses": statuses, "missing_lessons": missing,
        "invalid_lessons": invalid, "unavailable_lessons": unavailable,
        "provenance_invalid_lessons": provenance_invalid,
        "excluded_lessons": sorted(set(voting_lesson_ids) - set(eligible_lessons)),
        "eligible_lessons": eligible_lessons,
        "overlap_affected_lessons": sorted(overlap_affected),
        "coverage_complete": coverage_complete,
        "non_voting_lessons": [20, 25],
        "invalid_id_fields": invalid_id_fields,
        "duplicate_ids_within_lesson": duplicate_ids_within_lesson,
        "previous_day_candle_learning": training,
        "cross_lesson_overlap": {"event_overlaps": event_overlap,
                                 "evidence_overlaps": evidence_overlap,
                                 "deduplication_required": overlap_found},
        "integration_gate": "pass" if integration_ready else "blocked",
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
