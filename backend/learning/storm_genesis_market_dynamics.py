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


def train_previous_day_candle_rules(
    history: Any, *, observed_at_ms: int, policy: dict | None = None,
) -> dict:
    """Derive descriptive candle-shape rules from a strictly historical OHLC sample.

    This is unsupervised morphology aggregation, not a profitable-pattern claim.
    The training cutoff must precede the evaluation candle window.
    """
    now = _int(observed_at_ms)
    policy = policy if isinstance(policy, dict) else {}
    if now is None or not isinstance(history, dict):
        return {**_base(26, "invalid_request", now), "reason": "historical_candle_training_object_required"}
    source = _str(history.get("source_id"))
    available_at = _int(history.get("available_at_ms"))
    cutoff = _int(history.get("training_cutoff_time_ms"))
    bars = history.get("bars")
    min_samples = _int(policy.get("min_samples", 20))
    min_rule_samples = _int(policy.get("min_rule_samples", 3))
    if (source is None or available_at is None or cutoff is None
            or available_at > now or cutoff > now
            or min_samples is None or min_rule_samples is None
            or min_samples < 3 or min_rule_samples < 1
            or not isinstance(bars, (list, tuple))):
        return {**_base(26, "partial", now), "reason": "historical_training_provenance_or_policy_missing"}
    seen, evidence_seen, normalized, rejected = set(), set(), [], 0
    for row in bars:
        if not isinstance(row, dict):
            rejected += 1
            continue
        op, hi, lo, cl = (_num(row.get(k), minimum=0.0) for k in ("open", "high", "low", "close"))
        opened, closed, row_available = (_int(row.get(k)) for k in ("open_time_ms", "close_time_ms", "available_at_ms"))
        evidence_id = _str(row.get("evidence_id"))
        if (None in (op, hi, lo, cl, opened, closed, row_available, evidence_id)
                or min(op, hi, lo, cl) <= 0 or hi < max(op, cl, lo)
                or lo > min(op, cl, hi) or closed <= opened
                or closed > cutoff or row_available < closed or row_available > cutoff
                or opened in seen or evidence_id in evidence_seen):
            rejected += 1
            continue
        seen.add(opened)
        evidence_seen.add(evidence_id)
        span = hi - lo
        body = abs(cl - op) / span if span > 0 else 0.0
        body_band = "small" if body < 0.25 else "medium" if body < 0.60 else "large"
        direction = "bullish" if cl > op else "bearish" if cl < op else "doji"
        upper_wick = hi - max(op, cl)
        lower_wick = min(op, cl) - lo
        wick_shape = "upper_dominant" if upper_wick > lower_wick * 1.5 else "lower_dominant" if lower_wick > upper_wick * 1.5 else "balanced"
        normalized.append({"open_time_ms": opened, "close_time_ms": closed,
                           "available_at_ms": row_available, "evidence_id": evidence_id,
                           "pattern_key": f"{direction}:{body_band}:{wick_shape}", "body_to_range": body})
    normalized.sort(key=lambda x: x["open_time_ms"])
    if len(normalized) < min_samples:
        return {**_base(26, "insufficient_data", now), "reason": "historical_training_sample_below_minimum",
                "accepted_samples": len(normalized), "rejected_samples": rejected,
                "minimum_samples": min_samples}
    if any(a["open_time_ms"] >= b["open_time_ms"] or a["close_time_ms"] > b["open_time_ms"]
           for a, b in zip(normalized, normalized[1:])):
        return {**_base(26, "invalid_data", now), "reason": "historical_training_bars_overlap_or_are_not_chronological"}
    groups = {}
    for row in normalized:
        groups.setdefault(row["pattern_key"], []).append(row)
    rules = []
    for key, rows_for_key in sorted(groups.items()):
        if len(rows_for_key) < min_rule_samples:
            continue
        rule_id = "candle-shape:" + hashlib.sha256(f"{source}|{cutoff}|{key}".encode()).hexdigest()[:20]
        rules.append({"rule_id": rule_id, "pattern_key": key,
                      "observations": len(rows_for_key),
                      "mean_body_to_range": math.fsum(x["body_to_range"] for x in rows_for_key) / len(rows_for_key),
                      "evidence_ids": [x["evidence_id"] for x in rows_for_key]})
    if not rules:
        return {**_base(26, "insufficient_data", now), "reason": "no_candle_shape_reached_minimum_rule_samples",
                "accepted_samples": len(normalized), "rejected_samples": rejected}
    return {**_base(26, "available", now), "source_id": source, "source_ids": [source],
            "available_at_ms": max(available_at, max(x["available_at_ms"] for x in normalized)),
            "training_cutoff_time_ms": cutoff, "training_end_time_ms": max(x["close_time_ms"] for x in normalized),
            "training_sample_count": len(normalized), "rejected_samples": rejected,
            "trained_rules": rules, "training_method": "descriptive_ohlc_morphology_frequency_v1",
            "predictive_accuracy_claimed": False, "profitability_claimed": False,
            "evidence_ids": [x["evidence_id"] for x in normalized]}


def build_lesson26_inputs_from_history(
    history: Any, *, observed_at_ms: int, training_cutoff_time_ms: int,
    evaluation_start_time_ms: int,
) -> dict:
    """Split a clean history-reader 1d stream into point-in-time train/eval inputs."""
    now = _int(observed_at_ms)
    cutoff = _int(training_cutoff_time_ms)
    evaluation_start = _int(evaluation_start_time_ms)
    if (now is None or cutoff is None or evaluation_start is None
            or cutoff >= evaluation_start or evaluation_start > now
            or not isinstance(history, dict)):
        return {"status": "invalid_request", "reason": "invalid_lesson26_history_split_policy"}
    if (history.get("status") != "available" or history.get("timeframe") != "1d"
            or history.get("live_network_used") is not False
            or history.get("source_venue_mixing") is not False):
        return {"status": "partial", "reason": "clean_historical_daily_reader_result_required"}
    source = _str(history.get("source_id"))
    bars = history.get("bars")
    if source is None or not isinstance(bars, (list, tuple)):
        return {"status": "partial", "reason": "daily_history_source_or_bars_missing"}
    training_rows, evaluation_rows = [], []
    for row in bars:
        if not isinstance(row, dict):
            return {"status": "invalid_data", "reason": "history_reader_bar_must_be_object"}
        opened, closed, available = (_int(row.get(k)) for k in ("open_time_ms", "close_time_ms", "available_at_ms"))
        if None in (opened, closed, available) or closed <= opened:
            return {"status": "invalid_data", "reason": "history_reader_bar_time_invalid"}
        normalized = {key: row.get(key) for key in (
            "open_time_ms", "close_time_ms", "available_at_ms", "open", "high", "low", "close", "evidence_id")}
        if closed <= cutoff and available <= cutoff:
            training_rows.append(normalized)
        elif opened >= evaluation_start and closed <= now and available <= now:
            evaluation_rows.append(normalized)
    training_rows.sort(key=lambda x: x["open_time_ms"])
    evaluation_rows.sort(key=lambda x: x["open_time_ms"])
    if not training_rows or not evaluation_rows:
        return {"status": "partial", "reason": "historical_train_or_evaluation_window_empty",
                "training_rows": len(training_rows), "evaluation_rows": len(evaluation_rows)}
    training_evidence_ids = {
        evidence_id for row in training_rows
        if (evidence_id := _str(row.get("evidence_id"))) is not None
    }
    evaluation_evidence_ids = {
        evidence_id for row in evaluation_rows
        if (evidence_id := _str(row.get("evidence_id"))) is not None
    }
    if training_evidence_ids.intersection(evaluation_evidence_ids):
        return {
            "status": "invalid_data",
            "reason": "lesson26_train_evaluation_evidence_identity_overlap",
        }
    if (any(a["open_time_ms"] >= b["open_time_ms"] or a["close_time_ms"] > b["open_time_ms"]
            for a, b in zip(training_rows, training_rows[1:]))
            or any(a["open_time_ms"] >= b["open_time_ms"] or a["close_time_ms"] > b["open_time_ms"]
                   for a, b in zip(evaluation_rows, evaluation_rows[1:]))
            or training_rows[-1]["close_time_ms"] >= evaluation_rows[0]["open_time_ms"]):
        return {"status": "invalid_data", "reason": "lesson26_train_evaluation_windows_overlap_or_duplicate"}
    training = {"status": "available", "source_id": source,
                "available_at_ms": max(row["available_at_ms"] for row in training_rows),
                "training_cutoff_time_ms": cutoff, "bars": training_rows}
    daily = {"status": "available", "source_id": source,
             "available_at_ms": max(row["available_at_ms"] for row in evaluation_rows),
             "as_of_ms": now, "timezone": "UTC", "fully_closed": True,
             "bars": evaluation_rows}
    return {"status": "available", "training": training, "daily_candles": daily,
            "training_bar_count": len(training_rows), "evaluation_bar_count": len(evaluation_rows),
            "source_id": source, "point_in_time_split_verified": True,
            "live_network_used": False}


def resolve_previous_day_candle_inputs(
    payload: Any, *, observed_at_ms: int,
) -> dict:
    """Resolve Lesson 26 inputs once for both the standalone and full-curriculum runners.

    Explicit training/observation inputs remain authoritative. The 1d archive
    bridge is used only when both explicit inputs are absent; partial explicit
    payloads are never silently completed from a second data path.
    """
    now = _int(observed_at_ms)
    if now is None or not isinstance(payload, dict):
        return {
            "status": "invalid_request", "reason": "lesson26_payload_and_time_required",
            "training": None, "daily_candles": None, "input_mode": "invalid_request",
            "history_adapter": {"status": "not_used", "point_in_time_split_verified": False},
        }

    raw_training = payload.get("previous_day_training")
    raw_daily = payload.get("daily_candles")
    input_mode = "explicit_inputs" if raw_training is not None or raw_daily is not None else "missing_inputs"
    history_adapter = {
        "status": "not_used", "reason": None,
        "point_in_time_split_verified": False,
        "training_bar_count": 0, "evaluation_bar_count": 0,
        "live_network_used": False,
    }

    history = payload.get("lesson26_daily_history")
    if raw_training is None and raw_daily is None and isinstance(history, dict):
        input_mode = "history_1d_split"
        split = build_lesson26_inputs_from_history(
            history, observed_at_ms=now,
            training_cutoff_time_ms=payload.get("lesson26_training_cutoff_time_ms"),
            evaluation_start_time_ms=payload.get("lesson26_evaluation_start_time_ms"),
        )
        history_adapter = {
            "status": split.get("status", "partial"),
            "reason": split.get("reason"),
            "point_in_time_split_verified": split.get("point_in_time_split_verified", False),
            "training_bar_count": split.get("training_bar_count", 0),
            "evaluation_bar_count": split.get("evaluation_bar_count", 0),
            "live_network_used": split.get("live_network_used", False),
        }
        if split.get("status") != "available":
            return {
                "status": split.get("status", "partial"),
                "reason": split.get("reason", "historical_daily_split_unavailable"),
                "training": None, "daily_candles": None,
                "input_mode": input_mode, "history_adapter": history_adapter,
            }
        raw_training, raw_daily = split["training"], split["daily_candles"]

    training = dict(raw_training) if isinstance(raw_training, dict) else raw_training
    daily = dict(raw_daily) if isinstance(raw_daily, dict) else raw_daily

    if isinstance(training, dict) and "trained_rules" not in training:
        raw_rule_ids = training.get("trained_rule_ids")
        if isinstance(raw_rule_ids, (list, tuple)):
            training["trained_rules"] = [{"rule_id": rule_id} for rule_id in raw_rule_ids]
        elif isinstance(training.get("bars"), (list, tuple)):
            input_mode = (
                "history_1d_split" if input_mode == "history_1d_split"
                else "explicit_training_history"
            )
            training = train_previous_day_candle_rules(
                training, observed_at_ms=now,
                policy=payload.get("previous_day_training_policy", {}),
            )

    if isinstance(training, dict) and isinstance(training.get("trained_rules"), (list, tuple)):
        # Preserve every declared rule identity, including malformed entries,
        # so downstream strict validators can reject rather than silently drop it.
        training.setdefault(
            "trained_rule_ids",
            [
                rule.get("rule_id") if isinstance(rule, dict) else None
                for rule in training["trained_rules"]
            ],
        )

    if not isinstance(training, dict) or not isinstance(daily, dict):
        reason = "previous_day_training_and_daily_candles_not_supplied"
        if raw_training is not None or raw_daily is not None:
            reason = "both_training_and_daily_candle_inputs_are_required"
        return {
            "status": "partial", "reason": reason,
            "training": training, "daily_candles": daily,
            "input_mode": input_mode, "history_adapter": history_adapter,
        }

    training_status = training.get("status")
    if training_status != "available":
        return {
            "status": training_status if isinstance(training_status, str) else "partial",
            "reason": training.get("reason", "previous_day_training_not_available"),
            "training": training, "daily_candles": daily,
            "input_mode": input_mode, "history_adapter": history_adapter,
        }

    return {
        "status": "available", "reason": None,
        "training": training, "daily_candles": daily,
        "input_mode": input_mode, "history_adapter": history_adapter,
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
    evidence_seen = set()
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
                or opened in seen or evidence_id in evidence_seen):
            return {**_base(26, "invalid_data", now),
                    "reason": "daily_ohlc_time_or_identity_invalid"}
        seen.add(opened)
        evidence_seen.add(evidence_id)
        span = hi - lo
        body_to_range = abs(cl - op) / span if span > 0 else 0.0
        body_band = ("small" if body_to_range < 0.25 else
                     "medium" if body_to_range < 0.60 else "large")
        direction = "bullish" if cl > op else "bearish" if cl < op else "doji"
        upper_wick = hi - max(op, cl)
        lower_wick = min(op, cl) - lo
        wick_shape = (
            "upper_dominant" if upper_wick > lower_wick * 1.5 else
            "lower_dominant" if lower_wick > upper_wick * 1.5 else "balanced"
        )
        normalized.append({
            "evidence_id": evidence_id, "open_time_ms": opened,
            "close_time_ms": closed, "direction": direction,
            "body_to_range": body_to_range,
            "pattern_key": f"{direction}:{body_band}:{wick_shape}",
        })
    normalized.sort(key=lambda item: item["open_time_ms"])
    if any(a["open_time_ms"] >= b["open_time_ms"]
           for a, b in zip(normalized, normalized[1:])):
        return {**_base(26, "invalid_data", now), "reason": "daily_bars_not_chronological"}
    training_end = _int(training.get("training_end_time_ms"))
    if training_end is not None and training_end >= normalized[0]["open_time_ms"]:
        return {**_base(26, "invalid_data", now),
                "reason": "training_history_overlaps_daily_evaluation_window"}

    # Compare observed closed-candle morphology with the exact rule vocabulary
    # emitted by train_previous_day_candle_rules. Legacy rules without pattern
    # keys remain provenance-valid, but are explicitly marked non-comparable.
    pattern_rules = {}
    legacy_rule_ids = []
    valid_directions = {"bullish", "bearish", "doji"}
    valid_body_bands = {"small", "medium", "large"}
    valid_wick_shapes = {"upper_dominant", "lower_dominant", "balanced"}
    for rule in rules:
        rule_id = rule["rule_id"].strip()
        pattern_key = _str(rule.get("pattern_key"))
        if pattern_key is None:
            legacy_rule_ids.append(rule_id)
            continue
        parts = pattern_key.split(":")
        if (len(parts) != 3 or parts[0] not in valid_directions
                or parts[1] not in valid_body_bands
                or parts[2] not in valid_wick_shapes):
            return {**_base(26, "invalid_data", now),
                    "reason": "trained_rule_pattern_key_invalid"}
        if pattern_key in pattern_rules:
            return {**_base(26, "invalid_data", now),
                    "reason": "duplicate_trained_rule_pattern_key"}
        pattern_rules[pattern_key] = rule_id

    matching_enabled = not legacy_rule_ids
    observed_pattern_keys = sorted({row["pattern_key"] for row in normalized})
    matched_rule_ids = (
        sorted(pattern_rules[key] for key in observed_pattern_keys if key in pattern_rules)
        if matching_enabled else []
    )
    unmatched_rule_ids = (
        sorted(rule_id for key, rule_id in pattern_rules.items()
               if key not in set(observed_pattern_keys))
        if matching_enabled else []
    )
    matched_observation_count = (
        sum(1 for row in normalized if row["pattern_key"] in pattern_rules)
        if matching_enabled else None
    )
    return {
        **_base(26, "available", now), "stance": "neutral",
        "available_at_ms": max(train_available, daily_available),
        "source_ids": sorted({train_source, daily_source}),
        "evidence_ids": sorted({row["evidence_id"] for row in normalized}),
        "trained_rule_ids": sorted(set(rule_ids)),
        "trained_rule_count": len(set(rule_ids)),
        # Carry training provenance through the Lesson 30 audit adapter.
        "training_sample_count": _int(training.get("training_sample_count")),
        "training_rejected_samples": _int(training.get("rejected_samples")),
        "training_cutoff_time_ms": _int(training.get("training_cutoff_time_ms")),
        "training_end_time_ms": training_end,
        "daily_bar_count": len(normalized),
        "daily_candle_observations": normalized,
        "pattern_matching_status": (
            "evaluated" if matching_enabled else "not_comparable_legacy_rules"
        ),
        "observed_pattern_keys": observed_pattern_keys,
        "matched_rule_ids": matched_rule_ids,
        "unmatched_rule_ids": unmatched_rule_ids,
        "matched_observation_count": matched_observation_count,
        "legacy_rule_ids_without_pattern_key": sorted(legacy_rule_ids),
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
    """Lesson 29: audit portfolio concentration as non-directional risk context.

    The policy scopes one point-in-time exposure snapshot. Concentration never
    becomes a bullish/bearish vote: it is a risk flag for a later risk layer.
    """
    now = _int(observed_at_ms)
    if now is None or not isinstance(exposures, (list, tuple)) or not isinstance(policy, dict):
        return {**_base(29, "invalid_request", now),
                "reason": "exposures_and_policy_required"}

    source = _str(policy.get("source_id"))
    snapshot = _int(policy.get("snapshot_time_ms"))
    available = _int(policy.get("available_at_ms"))
    max_age = _int(policy.get("max_age_ms"))
    max_weight = _num(policy.get("max_single_bucket_weight"), minimum=0.0)
    max_hhi = _num(policy.get("max_concentration_hhi"), minimum=0.0)
    if (None in (source, snapshot, available, max_age, max_weight, max_hhi)
            or max_weight > 1 or max_hhi > 1):
        return {**_base(29, "invalid_request", now),
                "reason": "explicit_exposure_provenance_and_limits_required"}

    if (snapshot > now or available < snapshot or available > now
            or now - snapshot > max_age):
        return {
            **_base(29, "partial", now),
            "reason": "exposure_snapshot_stale_or_time_unverified",
            "source_id": source, "source_ids": [source],
            "snapshot_time_ms": snapshot, "available_at_ms": available,
            "max_age_ms": max_age,
            "time_valid": False,
        }

    if not exposures:
        return {**_base(29, "insufficient_data", now),
                "reason": "no_exposure_rows_supplied",
                "source_id": source, "source_ids": [source],
                "snapshot_time_ms": snapshot, "available_at_ms": available,
                "time_valid": True}

    bucket_weights: dict[str, list[float]] = {}
    exposure_ids: set[str] = set()
    evidence_ids: set[str] = set()
    instrument_buckets: dict[str, str] = {}
    row_available_times = []
    normalized_rows = []

    for row in exposures:
        if not isinstance(row, dict):
            return {**_base(29, "invalid_data", now),
                    "reason": "exposure_row_must_be_object"}
        bucket_raw = _str(row.get("risk_bucket"))
        exposure_id = _str(row.get("exposure_id"))
        weight = _num(row.get("weight"), minimum=0.0)
        instrument_raw = row.get("instrument_id")
        source_raw = row.get("source_id")
        snapshot_raw = row.get("snapshot_time_ms")
        available_raw = row.get("available_at_ms")
        evidence_raw = row.get("evidence_id")
        instrument = _str(instrument_raw)
        row_source = _str(source_raw)
        row_snapshot = _int(snapshot_raw)
        row_available = _int(available_raw)
        evidence_id = _str(evidence_raw)

        if (bucket_raw is None or exposure_id is None or weight is None
                or exposure_id in exposure_ids or weight > 1.0):
            return {**_base(29, "invalid_data", now),
                    "reason": "invalid_or_duplicate_exposure"}
        bucket = bucket_raw.casefold()
        if source_raw is not None and row_source is None:
            return {**_base(29, "invalid_data", now),
                    "reason": "invalid_exposure_row_source",
                    "exposure_id": exposure_id}
        if row_source is not None and row_source != source:
            return {**_base(29, "invalid_data", now),
                    "reason": "exposure_source_mismatch",
                    "exposure_id": exposure_id}
        if instrument_raw is not None and instrument is None:
            return {**_base(29, "invalid_data", now),
                    "reason": "invalid_exposure_instrument_id",
                    "exposure_id": exposure_id}
        if snapshot_raw is not None and row_snapshot is None:
            return {**_base(29, "invalid_data", now),
                    "reason": "invalid_exposure_row_snapshot",
                    "exposure_id": exposure_id}
        if row_snapshot is not None and row_snapshot != snapshot:
            return {**_base(29, "invalid_data", now),
                    "reason": "mixed_exposure_snapshots",
                    "exposure_id": exposure_id}
        if available_raw is not None and row_available is None:
            return {**_base(29, "partial", now),
                    "reason": "exposure_row_availability_unverified",
                    "exposure_id": exposure_id}
        if row_available is not None:
            if row_available < snapshot or row_available > now:
                return {**_base(29, "partial", now),
                        "reason": "exposure_row_availability_unverified",
                        "exposure_id": exposure_id}
            row_available_times.append(row_available)
        if evidence_raw is not None and evidence_id is None:
            return {**_base(29, "invalid_data", now),
                    "reason": "invalid_exposure_evidence_id",
                    "exposure_id": exposure_id}
        if instrument is not None:
            previous_bucket = instrument_buckets.get(instrument)
            if previous_bucket is not None and previous_bucket != bucket:
                return {**_base(29, "invalid_data", now),
                        "reason": "instrument_assigned_to_multiple_risk_buckets",
                        "instrument_id": instrument}
            instrument_buckets[instrument] = bucket

        if evidence_id is None:
            evidence_id = f"exposure:{source}:{snapshot}:{exposure_id}"
        if evidence_id in evidence_ids:
            return {**_base(29, "invalid_data", now),
                    "reason": "duplicate_exposure_evidence_id",
                    "exposure_id": exposure_id}

        exposure_ids.add(exposure_id)
        evidence_ids.add(evidence_id)
        bucket_weights.setdefault(bucket, []).append(weight)
        normalized_rows.append({
            "exposure_id": exposure_id,
            "instrument_id": instrument,
            "risk_bucket": bucket,
            "weight": weight,
            "evidence_id": evidence_id,
        })

    if available < max(row_available_times, default=snapshot):
        return {**_base(29, "partial", now),
                "reason": "policy_availability_precedes_exposure_rows",
                "source_id": source, "source_ids": [source],
                "snapshot_time_ms": snapshot, "available_at_ms": available}

    total = math.fsum(row["weight"] for row in normalized_rows)
    if not math.isfinite(total) or total > 1.0 + 1e-9:
        return {**_base(29, "invalid_data", now),
                "reason": "empty_or_overallocated_exposure",
                "total_allocated_weight": total if math.isfinite(total) else None}

    aggregated = {
        bucket: math.fsum(weights)
        for bucket, weights in sorted(bucket_weights.items())
    }
    if any(not math.isfinite(value) for value in aggregated.values()):
        return {**_base(29, "invalid_data", now),
                "reason": "risk_bucket_aggregation_overflow"}

    evidence_common = {
        "source_id": source,
        "source_ids": [source],
        "available_at_ms": available,
        "snapshot_time_ms": snapshot,
        "max_age_ms": max_age,
        "time_valid": True,
        "evidence_ids": sorted(evidence_ids),
        "exposure_count": len(normalized_rows),
        "instrument_count": len(instrument_buckets),
        "risk_bucket_count": len(aggregated),
        "risk_bucket_weights": aggregated,
        "total_allocated_weight": total,
        "unallocated_weight": max(0.0, 1.0 - total),
        "weight_semantics": "fraction_of_total_portfolio_weight",
        "threshold_basis": "share_of_allocated_exposure",
        "source_snapshot_cryptographically_authenticated": False,
        "risk_bucket_classification_independently_verified": False,
        "affects_radar_membership": False,
        "affects_radar_order": False,
        "affects_radar_rank": False,
        "limits": {
            "max_single_bucket_weight": max_weight,
            "max_concentration_hhi": max_hhi,
        },
        "stance": "neutral",
        "directional_vote": False,
        "risk_context_only": True,
        "directional_interpretation": False,
        "forecast_generated": False,
    }

    # A valid but fully unallocated portfolio has no concentration denominator.
    # Keep the snapshot available, but do not manufacture a zero concentration.
    if total <= 0.0:
        return {
            **_base(29, "available", now), **evidence_common,
            "concentration_measurable": False,
            "concentration_hhi": None,
            "largest_bucket_weight": None,
            "largest_bucket_portfolio_weight": None,
            "effective_bucket_count": None,
            "concentration_breaches": [],
            "concentration_state": "no_allocated_exposure",
            "high_concentration_risk_flag": False,
            "risk_level": "not_measurable",
        }

    bucket_shares = {
        bucket: weight / total for bucket, weight in aggregated.items()
    }
    hhi = math.fsum(share * share for share in bucket_shares.values())
    largest_share = max(bucket_shares.values())
    largest_bucket = min(
        bucket for bucket, share in bucket_shares.items()
        if share == largest_share
    )
    if (not math.isfinite(hhi) or not math.isfinite(largest_share)
            or hhi < 0.0 or hhi > 1.0 + 1e-12
            or largest_share < 0.0 or largest_share > 1.0 + 1e-12):
        return {**_base(29, "invalid_data", now),
                "reason": "non_finite_or_out_of_range_concentration"}

    breaches = []
    if largest_share > max_weight:
        breaches.append("MAX_SINGLE_BUCKET_WEIGHT_EXCEEDED")
    if hhi > max_hhi:
        breaches.append("MAX_CONCENTRATION_HHI_EXCEEDED")
    stressed = bool(breaches)

    return {
        **_base(29, "available", now), **evidence_common,
        "risk_bucket_shares": bucket_shares,
        "concentration_measurable": True,
        "concentration_hhi": hhi,
        "largest_bucket": largest_bucket,
        "largest_bucket_weight": largest_share,
        "largest_bucket_portfolio_weight": aggregated[largest_bucket],
        "effective_bucket_count": 1.0 / hhi if hhi > 0 else None,
        "concentration_breaches": breaches,
        "concentration_state": "concentrated" if stressed else "within_policy",
        "high_concentration_risk_flag": stressed,
        "risk_level": "elevated" if stressed else "within_policy",
        "directional_interpretation": False,
        "forecast_generated": False,
    }

def coordinate_lessons_1_to_29(
    lesson_results: Any, *, observed_at_ms: int,
    previous_day_candle_training: Any, previous_day_candle_observations: Any,
) -> dict:
    """Lesson 30: non-voting completeness, point-in-time provenance and overlap audit."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(lesson_results, dict):
        return {**_base(30, "invalid_request", now),
                "reason": "lesson_results_and_time_required"}

    statuses, missing, invalid, unavailable = {}, [], [], []
    provenance_unverified, event_owners, evidence_owners = [], {}, {}
    source_ids_by_lesson, timestamps_by_lesson = {}, {}

    def collect_ids(raw: Any, *, lesson_id: int, field: str) -> tuple[list[str], bool]:
        if raw is None:
            return [], True
        if not isinstance(raw, (list, tuple)):
            return [], False
        values, seen = [], set()
        for value in raw:
            if not isinstance(value, str) or not value.strip():
                return [], False
            normalized = value.strip()
            if normalized in seen:
                return [], False
            seen.add(normalized)
            values.append(normalized)
        return values, True

    for lesson_id in range(1, 30):
        item = lesson_results.get(str(lesson_id), lesson_results.get(lesson_id))
        if item is None:
            missing.append(lesson_id)
            statuses[str(lesson_id)] = "missing"
            provenance_unverified.append(lesson_id)
            continue
        if not isinstance(item, dict):
            invalid.append(lesson_id)
            statuses[str(lesson_id)] = "invalid_wrapper"
            provenance_unverified.append(lesson_id)
            continue

        result = item.get("result") if isinstance(item.get("result"), dict) else item
        wrapper_status = item.get("status")
        result_status = result.get("status", "not_evaluated")
        if wrapper_status is not None and wrapper_status != result_status:
            invalid.append(lesson_id)
            status = "status_conflict"
        elif result_status not in {
            "available", "ok", "partial", "insufficient_data",
            "insufficient_history", "unavailable", "invalid_data",
            "invalid_input", "invalid_request", "not_evaluated",
        }:
            invalid.append(lesson_id)
            status = "invalid_status"
        else:
            status = result_status
        statuses[str(lesson_id)] = status
        if status not in ("available", "ok"):
            if lesson_id != 20:
                unavailable.append(lesson_id)

        # Source and time metadata may be supplied by the wrapper or result,
        # but conflicting copies are never silently resolved.
        wrapper_source = item.get("source_id")
        result_source = result.get("source_id")
        wrapper_source_ids = item.get("source_ids")
        result_source_ids = result.get("source_ids")
        if (wrapper_source is not None and result_source is not None
                and wrapper_source != result_source):
            provenance_unverified.append(lesson_id)
        source_values = []
        for raw_source in (wrapper_source, result_source):
            if raw_source is not None:
                if not isinstance(raw_source, str) or not raw_source.strip():
                    provenance_unverified.append(lesson_id)
                else:
                    source_values.append(raw_source.strip())
        for raw_sources in (wrapper_source_ids, result_source_ids):
            if raw_sources is not None:
                if (not isinstance(raw_sources, (list, tuple))
                        or any(not isinstance(x, str) or not x.strip() for x in raw_sources)):
                    provenance_unverified.append(lesson_id)
                else:
                    normalized_sources = [x.strip() for x in raw_sources]
                    if len(set(normalized_sources)) != len(normalized_sources):
                        invalid.append(lesson_id)
                    source_values.extend(normalized_sources)
        source_values = sorted(set(source_values))
        source_ids_by_lesson[str(lesson_id)] = source_values

        wrapper_observed = item.get("observed_at_ms")
        result_observed = result.get("observed_at_ms")
        wrapper_available = item.get("available_at_ms")
        result_available = result.get("available_at_ms")
        timestamp_conflict = (
            wrapper_observed is not None and result_observed is not None
            and wrapper_observed != result_observed
        ) or (
            wrapper_available is not None and result_available is not None
            and wrapper_available != result_available
        )
        observed_raw = wrapper_observed if wrapper_observed is not None else result_observed
        available_raw = wrapper_available if wrapper_available is not None else result_available
        lesson_observed = _int(observed_raw)
        lesson_available = _int(available_raw)
        timestamps_by_lesson[str(lesson_id)] = {
            "observed_at_ms": lesson_observed,
            "available_at_ms": lesson_available,
        }
        if (timestamp_conflict or len(source_values) == 0
                or lesson_observed is None or lesson_available is None
                or lesson_observed > lesson_available
                or lesson_available > now):
            provenance_unverified.append(lesson_id)

        for field, owners in (("event_ids", event_owners),
                              ("evidence_ids", evidence_owners)):
            wrapper_values, wrapper_valid = collect_ids(
                item.get(field), lesson_id=lesson_id, field=field)
            result_values, result_valid = collect_ids(
                result.get(field), lesson_id=lesson_id, field=field)
            if not wrapper_valid or not result_valid:
                invalid.append(lesson_id)
                continue
            merged = sorted(set(wrapper_values) | set(result_values))
            for value in merged:
                owners.setdefault(value, []).append(lesson_id)

        # Lesson 20 is only a checkpoint; it must never masquerade as a vote.
        if lesson_id == 20:
            if (item.get("independent_vote", result.get("independent_vote")) is not False
                    or item.get("role", result.get("role"))
                    != "non_voting_coordination_checkpoint"):
                invalid.append(lesson_id)

    training = evaluate_previous_day_candle_learning(
        previous_day_candle_training, previous_day_candle_observations,
        observed_at_ms=now,
    )
    event_overlap = [
        {"event_id": key, "lesson_ids": sorted(set(value))}
        for key, value in sorted(event_owners.items()) if len(set(value)) > 1
    ]
    evidence_overlap = [
        {"evidence_id": key, "lesson_ids": sorted(set(value))}
        for key, value in sorted(evidence_owners.items()) if len(set(value)) > 1
    ]
    invalid = sorted(set(invalid))
    provenance_unverified = sorted(set(provenance_unverified))
    unavailable = sorted(set(unavailable))

    ready = (
        not missing and not invalid and not unavailable
        and not provenance_unverified and training["status"] == "available"
    )
    reasons = []
    if missing:
        reasons.append("LESSON_1_TO_29_COVERAGE_INCOMPLETE")
    if invalid:
        reasons.append("INVALID_LESSON_STATUS_OR_EVIDENCE_ID")
    if unavailable:
        reasons.append("LESSON_EVIDENCE_NOT_COMPLETE")
    if provenance_unverified:
        reasons.append("LESSON_SOURCE_OR_POINT_IN_TIME_PROVENANCE_UNVERIFIED")
    if training["status"] != "available":
        reasons.append("PREVIOUS_DAY_CANDLE_LEARNING_GATE_BLOCKED")
    if event_overlap or evidence_overlap:
        reasons.append("CROSS_LESSON_OVERLAP_REQUIRES_DEDUPLICATION")

    return {
        **_base(30, "available" if ready and not event_overlap and not evidence_overlap
                else "partial", now),
        "role": "non_voting_final_integration_audit",
        "independent_vote": False,
        "lesson_statuses": statuses,
        "missing_lessons": missing,
        "invalid_lessons": invalid,
        "unavailable_lessons": unavailable,
        "provenance_unverified_lessons": provenance_unverified,
        "source_ids_by_lesson": source_ids_by_lesson,
        "timestamps_by_lesson": timestamps_by_lesson,
        "previous_day_candle_learning": training,
        "cross_lesson_overlap": {
            "event_overlaps": event_overlap,
            "evidence_overlaps": evidence_overlap,
            "deduplication_required": bool(event_overlap or evidence_overlap),
        },
        "integration_gate": "pass" if (
            ready and not event_overlap and not evidence_overlap
        ) else "blocked",
        "reason_codes": reasons,
        "genesis_score": None,
        "verdict": "UNKNOWN",
        "badge": "neutral",
        "mode": "SHADOW_ONLY",
        "read_only": True,
        "affects_radar_membership": False,
        "affects_radar_order": False,
        "affects_radar_rank": False,
        "real_orders_enabled": False,
    }

def run_lessons_26_to_30(payload: dict, *, observed_at_ms: int) -> dict:
    """Execute lessons 26-29 and lesson 30 audit; absent evidence stays unevaluated."""
    now = _int(observed_at_ms)
    if now is None or not isinstance(payload, dict):
        return {"version": VERSION, "status": "invalid_request", "mode": "SHADOW_ONLY",
                "lessons": {}, "genesis_score": None, "verdict": "UNKNOWN"}
    resolution = resolve_previous_day_candle_inputs(payload, observed_at_ms=now)
    first_input, second_input = resolution["training"], resolution["daily_candles"]
    results = {}
    # Preserve the effective inputs after history splitting and optional training.
    # Re-reading payload["daily_candles"] here would silently discard the bridge output.
    if resolution["status"] != "available":
        results["26"] = {
            **_base(26, resolution["status"], now),
            "reason": resolution.get("reason"),
            "training_component_status": "available" if isinstance(first_input, dict) else "missing",
            "daily_candle_component_status": "available" if isinstance(second_input, dict) else "missing",
            "training_and_market_evidence_separate": True,
            "lesson26_input_mode": resolution["input_mode"],
            "score": None,
        }
    else:
        results["26"] = evaluate_previous_day_candle_learning(
            first_input, second_input, observed_at_ms=now
        )
    results["26"]["lesson26_input_mode"] = resolution["input_mode"]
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
        previous_day_candle_training=first_input,
        previous_day_candle_observations=second_input,
    )
    return {
        "version": VERSION, "status": "shadow_only", "mode": "SHADOW_ONLY",
        "read_only": True, "lessons": results,
        "lesson26_input_mode": resolution["input_mode"],
        "lesson26_history_adapter": resolution["history_adapter"],
        "integration_gate": results["30"]["integration_gate"],
        "genesis_score": None, "verdict": "UNKNOWN", "badge": "neutral",
        "affects_radar_membership": False, "affects_radar_order": False,
        "affects_radar_rank": False, "real_orders_enabled": False,
    }
