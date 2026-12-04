import math

from backend.learning.storm_genesis_market_dynamics import (
    evaluate_previous_day_candle_learning, train_previous_day_candle_rules,
    analyze_volatility_clustering,
    analyze_cross_sectional_strength, analyze_candidate_exposure_risk,
    coordinate_lessons_1_to_29, run_lessons_26_to_30,
)

NOW = 1_800_000_000_000


def _training():
    return {"status":"available","source_id":"training-v2","available_at_ms":NOW-500,
            "trained_rules":[{"rule_id":"doji"},{"rule_id":"engulfing"}]}


def _daily():
    return {"status":"available","source_id":"daily-feed","available_at_ms":NOW-100,
            "as_of_ms":NOW-100,"timezone":"UTC","fully_closed":True,
            "bars":[{"evidence_id":"daily:1","open_time_ms":NOW-86_400_000,
                     "close_time_ms":NOW-1_000,"available_at_ms":NOW-1_000,
                     "open":100,"high":103,"low":99,"close":102}]}


def test_lesson26_requires_training_and_closed_daily_bars():
    out=evaluate_previous_day_candle_learning(_training(),_daily(),observed_at_ms=NOW)
    assert out["status"]=="available" and out["trained_rule_count"]==2
    assert out["pattern_profitability_inferred"] is False
    bad=_daily(); bad["bars"][0]["close_time_ms"]=NOW+1
    assert evaluate_previous_day_candle_learning(_training(),bad,observed_at_ms=NOW)["status"]=="invalid_data"


def test_lesson27_measures_abs_return_persistence_without_forecast():
    rows=[{"close_time_ms":NOW-5_000+i*1_000,"available_at_ms":NOW-5_000+i*1_000,
           "return_pct":v} for i,v in enumerate([1,-1,2,-2,3,-3])]
    out=analyze_volatility_clustering(rows,observed_at_ms=NOW,policy={
        "source_id":"returns-feed","instrument_id":"BTC-USDT","interval_ms":1_000,
        "min_samples":5,"max_age_ms":10_000,"high_persistence_threshold":0.1})
    assert out["status"]=="available" and out["forecast_generated"] is False


def _cross_sectional_inputs():
    snapshot = NOW - 100
    window_start = snapshot - 86_400_000
    members = ["A", "B", "C"]
    rows = [
        {
            "instrument_id": instrument, "source_id": "returns-feed",
            "snapshot_time_ms": snapshot, "available_at_ms": NOW - 50,
            "return_pct": value, "evidence_id": f"return:{instrument}:{snapshot}",
            "return_window_start_ms": window_start,
            "return_window_end_ms": snapshot,
        }
        for instrument, value in (("A", 5.0), ("B", 1.0), ("C", 2.0))
    ]
    manifest = {
        "universe_id": "historical-usdt-universe-2026-11-23",
        "source_id": "binance-vision-index",
        "evidence_id": "universe-manifest:2026-11-23",
        "snapshot_time_ms": snapshot,
        "available_at_ms": NOW - 40,
        "member_instrument_ids": members,
        "member_count": len(members),
        "membership_rule": "all USDT pairs with checksum-verified daily bars on both endpoints",
        "completeness_attested": True,
        "attestation_type": "historical_archive_index_scan",
    }
    policy = {
        "min_assets": 3, "max_age_ms": 1_000,
        "relative_strength_threshold_pct": 1.0,
        "snapshot_time_ms": snapshot, "candidate_instrument_id": "A",
        "return_window_start_ms": window_start,
        "return_window_end_ms": snapshot,
        "return_window_ms": 86_400_000,
        "universe_manifest": manifest,
    }
    return rows, policy


def test_lesson28_requires_source_attested_universe_and_common_return_window():
    rows, policy = _cross_sectional_inputs()
    # A caller boolean alone must never establish survivorship control.
    policy["survivorship_controlled"] = True
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available" and out["stance"] == "supports"
    assert out["survivorship_bias_controlled"] is True
    assert out["source_completeness_attested"] is True
    assert out["source_attestation_cryptographically_authenticated"] is False
    assert out["independent_source_authentication"] is False
    assert out["survivorship_control_level"] == "source_attested_archive_cohort_consistency"
    assert out["full_historical_listing_universe_independently_proven"] is False
    assert out["return_window_verified"] is True
    assert out["candidate_return_pct"] == 5.0
    assert out["peer_median_return_pct"] == 1.5
    assert out["relative_strength_pct"] == 3.5
    assert out["manifest_membership_consistent"] is True
    assert len(out["manifest_membership_sha256"]) == 64

    legacy_only = dict(policy)
    legacy_only.pop("universe_manifest")
    assert analyze_cross_sectional_strength(
        rows, observed_at_ms=NOW, policy=legacy_only
    )["status"] == "partial"


def test_lesson28_missing_historical_member_abstains_without_false_vote():
    rows, policy = _cross_sectional_inputs()
    rows.pop()
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["stance"] == "unknown"
    assert out["missing_member_ids"] == ["C"]
    assert out["observed_member_count"] == 2


def test_lesson28_mixed_return_windows_are_not_compared():
    rows, policy = _cross_sectional_inputs()
    rows[-1]["return_window_start_ms"] += 60_000
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["stance"] == "unknown"
    assert out["reason"] == "mixed_return_windows_not_comparable"
    assert out["mixed_return_window_member_ids"] == ["C"]


def test_lesson28_rejects_manifest_and_observation_identity_tampering():
    rows, policy = _cross_sectional_inputs()
    policy["universe_manifest"]["member_count"] = 4
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "universe_manifest_member_count_mismatch"

    rows, policy = _cross_sectional_inputs()
    rows[0]["instrument_id"] = "NOT-IN-MANIFEST"
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "peer_observation_not_in_attested_universe"


def test_lesson28_rejects_duplicate_members_and_duplicate_observations():
    rows, policy = _cross_sectional_inputs()
    policy["universe_manifest"]["member_instrument_ids"].append("A")
    policy["universe_manifest"]["member_count"] = 4
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "universe_manifest_contains_duplicate_members"

    rows, policy = _cross_sectional_inputs()
    rows.append(dict(rows[0]))
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "duplicate_peer_instrument"


def test_lesson28_requires_source_completeness_attestation_and_row_evidence():
    rows, policy = _cross_sectional_inputs()
    policy["universe_manifest"]["completeness_attested"] = False
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "source_completeness_attestation_required"

    rows, policy = _cross_sectional_inputs()
    rows[0].pop("evidence_id")
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "peer_return_window_metadata_missing"


def test_lesson28_rejects_inconsistent_policy_horizon_and_future_availability():
    rows, policy = _cross_sectional_inputs()
    policy["return_window_ms"] += 1
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "policy_return_window_is_inconsistent"

    rows, policy = _cross_sectional_inputs()
    rows[0]["available_at_ms"] = NOW + 1
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "peer_snapshot_or_availability_unverified"

    rows, policy = _cross_sectional_inputs()
    policy["universe_manifest"]["available_at_ms"] = policy["snapshot_time_ms"] - 1
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "universe_manifest_snapshot_or_availability_invalid"


def _exposure_inputs():
    snapshot = NOW - 100
    rows = [
        {"exposure_id": "e1", "instrument_id": "BTC-USDT",
         "risk_bucket": "Crypto-Majors", "weight": 0.8,
         "source_id": "portfolio-snapshot", "snapshot_time_ms": snapshot,
         "available_at_ms": NOW - 10, "evidence_id": "exposure-e1"},
        {"exposure_id": "e2", "instrument_id": "ETH-USDT",
         "risk_bucket": "other", "weight": 0.2,
         "source_id": "portfolio-snapshot", "snapshot_time_ms": snapshot,
         "available_at_ms": NOW - 10, "evidence_id": "exposure-e2"},
    ]
    policy = {
        "source_id": "portfolio-snapshot",
        "snapshot_time_ms": snapshot,
        "available_at_ms": NOW - 5,
        "max_age_ms": 1_000,
        "max_single_bucket_weight": 0.6,
        "max_concentration_hhi": 0.5,
    }
    return rows, policy


def test_lesson29_detects_concentration_as_risk_context_not_bearish_vote():
    rows, policy = _exposure_inputs()
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)

    assert out["status"] == "available"
    assert out["stance"] == "neutral"
    assert out["directional_vote"] is False
    assert out["risk_context_only"] is True
    assert out["concentration_state"] == "concentrated"
    assert out["high_concentration_risk_flag"] is True
    assert out["risk_level"] == "elevated"
    assert out["largest_bucket"] == "crypto-majors"
    assert out["largest_bucket_weight"] == 0.8
    assert out["largest_bucket_portfolio_weight"] == 0.8
    assert math.isclose(out["concentration_hhi"], 0.68)
    assert out["effective_bucket_count"] > 1
    assert out["concentration_breaches"] == [
        "MAX_SINGLE_BUCKET_WEIGHT_EXCEEDED",
        "MAX_CONCENTRATION_HHI_EXCEEDED",
    ]
    assert out["snapshot_time_ms"] == NOW - 100
    assert out["time_valid"] is True
    assert out["source_snapshot_cryptographically_authenticated"] is False
    assert out["risk_bucket_classification_independently_verified"] is False
    assert out["affects_radar_membership"] is False
    assert out["affects_radar_order"] is False
    assert out["affects_radar_rank"] is False


def test_lesson29_allows_within_policy_snapshot_without_directional_vote():
    rows, policy = _exposure_inputs()
    policy["max_single_bucket_weight"] = 0.85
    policy["max_concentration_hhi"] = 0.70

    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)

    assert out["status"] == "available"
    assert out["concentration_state"] == "within_policy"
    assert out["high_concentration_risk_flag"] is False
    assert out["risk_level"] == "within_policy"
    assert out["stance"] == "neutral"
    assert out["directional_vote"] is False


def test_lesson29_rejects_overallocation_negative_boolean_and_non_finite_weights():
    rows, policy = _exposure_inputs()
    rows[0]["weight"] = 1.1
    assert analyze_candidate_exposure_risk(
        rows, observed_at_ms=NOW, policy=policy
    )["status"] == "invalid_data"

    rows, policy = _exposure_inputs()
    rows[0]["weight"] = -0.01
    assert analyze_candidate_exposure_risk(
        rows, observed_at_ms=NOW, policy=policy
    )["status"] == "invalid_data"

    rows, policy = _exposure_inputs()
    rows[0]["weight"] = True
    assert analyze_candidate_exposure_risk(
        rows, observed_at_ms=NOW, policy=policy
    )["status"] == "invalid_data"

    rows, policy = _exposure_inputs()
    rows[0]["weight"] = float("nan")
    assert analyze_candidate_exposure_risk(
        rows, observed_at_ms=NOW, policy=policy
    )["status"] == "invalid_data"

    rows, policy = _exposure_inputs()
    rows[0]["weight"] = 0.9
    assert analyze_candidate_exposure_risk(
        rows, observed_at_ms=NOW, policy=policy
    )["reason"] == "empty_or_overallocated_exposure"


def test_lesson29_rejects_stale_future_and_mixed_snapshot_metadata():
    rows, policy = _exposure_inputs()
    policy["snapshot_time_ms"] = NOW - 10_000
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "exposure_snapshot_stale_or_time_unverified"

    rows, policy = _exposure_inputs()
    policy["available_at_ms"] = NOW + 1
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "exposure_snapshot_stale_or_time_unverified"

    rows, policy = _exposure_inputs()
    rows[0]["snapshot_time_ms"] += 1
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "mixed_exposure_snapshots"

    rows, policy = _exposure_inputs()
    rows[0]["available_at_ms"] = NOW + 1
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "exposure_row_availability_unverified"


def test_lesson29_requires_policy_availability_to_cover_all_rows():
    rows, policy = _exposure_inputs()
    policy["available_at_ms"] = NOW - 20
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "policy_availability_precedes_exposure_rows"


def test_lesson29_rejects_source_instrument_bucket_and_identity_conflicts():
    rows, policy = _exposure_inputs()
    rows[0]["source_id"] = "other-provider"
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "exposure_source_mismatch"

    rows, policy = _exposure_inputs()
    rows[1]["instrument_id"] = "BTC-USDT"
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "instrument_assigned_to_multiple_risk_buckets"

    rows, policy = _exposure_inputs()
    rows[1]["exposure_id"] = rows[0]["exposure_id"]
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_or_duplicate_exposure"

    rows, policy = _exposure_inputs()
    rows[1]["evidence_id"] = rows[0]["evidence_id"]
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "duplicate_exposure_evidence_id"


def test_lesson29_does_not_fake_zero_concentration_for_unallocated_portfolio():
    rows, policy = _exposure_inputs()
    for row in rows:
        row["weight"] = 0.0

    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)

    assert out["status"] == "available"
    assert out["concentration_measurable"] is False
    assert out["concentration_hhi"] is None
    assert out["largest_bucket_weight"] is None
    assert out["concentration_state"] == "no_allocated_exposure"
    assert out["risk_level"] == "not_measurable"
    assert out["stance"] == "neutral"
    assert out["directional_vote"] is False


def test_lesson29_rejects_empty_payload_and_invalid_limits():
    rows, policy = _exposure_inputs()
    out = analyze_candidate_exposure_risk([], observed_at_ms=NOW, policy=policy)
    assert out["status"] == "insufficient_data"

    rows, policy = _exposure_inputs()
    policy["max_concentration_hhi"] = 1.1
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_request"

def _lesson30_complete_results():
    results = {}
    for i in range(1, 30):
        results[str(i)] = {
            "result": {
                "status": "available",
                "source_id": f"provider-{i}",
                "observed_at_ms": NOW - 2_000,
                "available_at_ms": NOW - 1_000,
                "evidence_ids": [f"e{i}"],
                "event_ids": [f"v{i}"],
            },
            "status": "available",
            "source_id": f"provider-{i}",
            "observed_at_ms": NOW - 2_000,
            "available_at_ms": NOW - 1_000,
            "evidence_ids": [f"e{i}"],
            "event_ids": [f"v{i}"],
        }
    results["20"]["independent_vote"] = False
    results["20"]["role"] = "non_voting_coordination_checkpoint"
    return results


def test_lesson30_is_non_voting_and_fails_closed_on_missing_lessons():
    results = _lesson30_complete_results()
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert out["status"] == "available"
    assert out["independent_vote"] is False
    assert out["integration_gate"] == "pass"
    assert out["provenance_unverified_lessons"] == []
    assert out["genesis_score"] is None

    del results["13"]
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert out["integration_gate"] == "blocked"
    assert out["verdict"] == "UNKNOWN"
    assert 13 in out["missing_lessons"]


def test_lesson30_detects_duplicate_evidence_and_never_scores():
    results = _lesson30_complete_results()
    results["4"]["evidence_ids"] = ["shared"]
    results["8"]["evidence_ids"] = ["shared"]
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert out["cross_lesson_overlap"]["deduplication_required"] is True
    assert out["integration_gate"] == "blocked"
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"


def test_lesson30_blocks_missing_or_conflicting_point_in_time_provenance():
    results = _lesson30_complete_results()
    results["7"]["available_at_ms"] = None
    results["7"]["result"]["available_at_ms"] = None
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert out["integration_gate"] == "blocked"
    assert 7 in out["provenance_unverified_lessons"]
    assert "LESSON_SOURCE_OR_POINT_IN_TIME_PROVENANCE_UNVERIFIED" in out["reason_codes"]

    results = _lesson30_complete_results()
    results["9"]["result"]["available_at_ms"] = NOW + 1
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert 9 in out["provenance_unverified_lessons"]


def test_lesson30_rejects_status_conflicts_and_malformed_evidence_ids():
    results = _lesson30_complete_results()
    results["5"]["status"] = "partial"
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert 5 in out["invalid_lessons"]
    assert out["integration_gate"] == "blocked"

    results = _lesson30_complete_results()
    results["6"]["evidence_ids"] = "not-a-list"
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert 6 in out["invalid_lessons"]
    assert out["integration_gate"] == "blocked"


def test_lesson30_rejects_duplicate_ids_within_one_lesson_and_voting_checkpoint():
    results = _lesson30_complete_results()
    results["3"]["evidence_ids"] = ["same", "same"]
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert 3 in out["invalid_lessons"]

    results = _lesson30_complete_results()
    results["20"]["independent_vote"] = True
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert 20 in out["invalid_lessons"]
    assert out["integration_gate"] == "blocked"

def test_runner_exposes_lessons_26_to_30_and_shadow_only():
    out=run_lessons_26_to_30({"previous_day_training":_training(),"daily_candles":_daily(),
        "lesson_results_1_to_25":{str(i):{"status":"available"} for i in range(1,26)}},
        observed_at_ms=NOW)
    assert set(out["lessons"])=={"26","27","28","29","30"}
    assert out["mode"]=="SHADOW_ONLY" and out["genesis_score"] is None



def _volatility_rows(values=(1, -1, 2, -2, 3, -3), *, source=None, instrument=None):
    rows = []
    for i, value in enumerate(values):
        row = {
            "close_time_ms": NOW - (len(values)-1-i)*1_000,
            "available_at_ms": NOW - (len(values)-1-i)*1_000,
            "return_pct": value,
        }
        if source is not None:
            row["source_id"] = source
        if instrument is not None:
            row["instrument_id"] = instrument
        rows.append(row)
    return rows


def _volatility_policy(**overrides):
    policy = {
        "source_id": "returns-feed", "instrument_id": "BTC-USDT",
        "interval_ms": 1_000, "min_samples": 5, "max_age_ms": 10_000,
        "high_persistence_threshold": 0.1,
    }
    policy.update(overrides)
    return policy


def test_lesson27_high_volatility_is_neutral_context_not_bearish_vote():
    out = analyze_volatility_clustering(
        _volatility_rows(), observed_at_ms=NOW, policy=_volatility_policy())
    assert out["status"] == "available"
    assert out["volatility_persistence_state"] == "high_volatility_clustering"
    assert out["high_volatility_risk_flag"] is True
    assert out["stance"] == "neutral"
    assert out["directional_interpretation"] is False
    assert out["risk_context_only"] is True
    assert out["forecast_generated"] is False


def test_lesson27_rejects_mismatched_row_source_and_instrument():
    rows = _volatility_rows(source="another-feed", instrument="BTC-USDT")
    out = analyze_volatility_clustering(
        rows, observed_at_ms=NOW, policy=_volatility_policy())
    assert out["status"] == "invalid_data"
    rows = _volatility_rows(source="returns-feed", instrument="ETH-USDT")
    out = analyze_volatility_clustering(
        rows, observed_at_ms=NOW, policy=_volatility_policy())
    assert out["status"] == "invalid_data"


def test_lesson27_constant_returns_are_available_but_not_measurable():
    rows = _volatility_rows(values=(1, 1, 1, 1, 1))
    out = analyze_volatility_clustering(
        rows, observed_at_ms=NOW, policy=_volatility_policy())
    assert out["status"] == "available"
    assert out["lag1_abs_return_correlation"] is None
    assert out["volatility_persistence_state"] == "not_measurable"
    assert out["stance"] == "neutral"
    assert out["high_volatility_risk_flag"] is False


def test_lesson27_rejects_duplicate_timestamps_and_future_availability():
    rows = _volatility_rows()
    rows[-1]["close_time_ms"] = rows[-2]["close_time_ms"]
    out = analyze_volatility_clustering(
        rows, observed_at_ms=NOW, policy=_volatility_policy())
    assert out["status"] == "invalid_data"
    rows = _volatility_rows()
    rows[-1]["available_at_ms"] = NOW + 1
    out = analyze_volatility_clustering(
        rows, observed_at_ms=NOW, policy=_volatility_policy())
    assert out["status"] == "invalid_data"


def test_lesson27_reports_gaps_as_partial_and_stale_or_short_history_as_insufficient():
    rows = _volatility_rows()
    rows[2]["close_time_ms"] += 500
    rows[2]["available_at_ms"] += 500
    out = analyze_volatility_clustering(
        rows, observed_at_ms=NOW, policy=_volatility_policy())
    assert out["status"] == "partial"
    rows = _volatility_rows()
    for row in rows:
        row["close_time_ms"] -= 100_000
        row["available_at_ms"] = row["close_time_ms"]
    out = analyze_volatility_clustering(
        rows, observed_at_ms=NOW, policy=_volatility_policy())
    assert out["status"] == "insufficient_data"
    out = analyze_volatility_clustering(
        rows[:3], observed_at_ms=NOW, policy=_volatility_policy())
    assert out["status"] == "insufficient_data"


def test_lesson27_requires_at_least_three_samples_for_lag1_correlation():
    out = analyze_volatility_clustering(
        _volatility_rows(), observed_at_ms=NOW,
        policy=_volatility_policy(min_samples=2))
    assert out["status"] == "invalid_request"

def test_lesson28_rejects_impossible_spot_return_and_extreme_calculation_overflow():
    rows, policy = _cross_sectional_inputs()
    rows[0]["return_pct"] = -100.0
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "spot_price_return_cannot_be_at_or_below_minus_100_pct"

    rows, policy = _cross_sectional_inputs()
    rows[0]["return_pct"] = 1.7e308
    rows[1]["return_pct"] = 1.6e308
    rows[2]["return_pct"] = 1.7e308
    out = analyze_cross_sectional_strength(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "available"
    assert math.isfinite(out["peer_median_return_pct"])
    assert math.isfinite(out["relative_strength_pct"])


def test_lesson29_does_not_silently_ignore_malformed_optional_row_metadata():
    rows, policy = _exposure_inputs()
    rows[0]["snapshot_time_ms"] = True
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_exposure_row_snapshot"

    rows, policy = _exposure_inputs()
    rows[0]["available_at_ms"] = True
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "partial"
    assert out["reason"] == "exposure_row_availability_unverified"

    rows, policy = _exposure_inputs()
    rows[0]["source_id"] = ""
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_exposure_row_source"

    rows, policy = _exposure_inputs()
    rows[0]["evidence_id"] = ""
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_exposure_evidence_id"

    rows, policy = _exposure_inputs()
    rows[0]["instrument_id"] = 123
    out = analyze_candidate_exposure_risk(rows, observed_at_ms=NOW, policy=policy)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "invalid_exposure_instrument_id"


def test_lesson30_rejects_malformed_wrappers_duplicate_sources_and_untyped_checkpoint():
    results = _lesson30_complete_results()
    results["11"] = ["not", "a", "lesson-wrapper"]
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert 11 in out["invalid_lessons"]
    assert 11 not in out["missing_lessons"]

    results = _lesson30_complete_results()
    results["12"]["source_ids"] = ["provider-12", "provider-12"]
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert 12 in out["invalid_lessons"]

    results = _lesson30_complete_results()
    del results["20"]["role"]
    out = coordinate_lessons_1_to_29(
        results, observed_at_ms=NOW,
        previous_day_candle_training=_training(),
        previous_day_candle_observations=_daily(),
    )
    assert 20 in out["invalid_lessons"]


def test_lesson26_missing_training_inputs_are_partial_not_invalid_request():
    out = run_lessons_26_to_30({}, observed_at_ms=NOW)
    lesson26 = out["lessons"]["26"]
    assert lesson26["status"] == "partial"
    assert lesson26["reason"] == "previous_day_training_and_daily_candles_not_supplied"
    assert lesson26["training_component_status"] == "missing"
    assert lesson26["daily_candle_component_status"] == "missing"
    assert lesson26["score"] is None
    assert out["mode"] == "SHADOW_ONLY"
    assert out["genesis_score"] is None


def test_lesson26_builds_descriptive_rules_from_past_closed_candles_only():
    from backend.learning.storm_genesis_market_dynamics import train_previous_day_candle_rules
    bars = []
    start = NOW - 40 * 86_400_000
    for i in range(30):
        opened = start + i * 86_400_000
        bars.append({
            "open_time_ms": opened, "close_time_ms": opened + 86_399_999,
            "available_at_ms": opened + 86_399_999,
            "open": 100.0, "high": 104.0, "low": 99.0,
            "close": 103.0 if i % 2 == 0 else 101.0,
            "evidence_id": f"daily-training:{i}",
        })
    history = {"source_id": "verified-daily-archive", "available_at_ms": NOW - 1,
               "training_cutoff_time_ms": NOW - 9 * 86_400_000, "bars": bars}
    out = train_previous_day_candle_rules(history, observed_at_ms=NOW,
            policy={"min_samples": 20, "min_rule_samples": 3})
    assert out["status"] == "available"
    assert out["training_sample_count"] == 30
    assert out["training_end_time_ms"] < out["training_cutoff_time_ms"]
    assert out["predictive_accuracy_claimed"] is False
    assert out["profitability_claimed"] is False
    assert out["trained_rules"]


def test_lesson26_training_rejects_future_or_overlapping_history():
    from backend.learning.storm_genesis_market_dynamics import train_previous_day_candle_rules
    opened = NOW - 4 * 86_400_000
    bars = [{"open_time_ms": opened + i * 43_200_000,
             "close_time_ms": opened + i * 43_200_000 + 86_399_999,
             "available_at_ms": opened + i * 43_200_000 + 86_399_999,
             "open": 10, "high": 12, "low": 9, "close": 11,
             "evidence_id": f"bar:{i}"} for i in range(4)]
    history = {"source_id": "archive", "available_at_ms": NOW - 1,
               "training_cutoff_time_ms": NOW - 86_400_000, "bars": bars}
    out = train_previous_day_candle_rules(history, observed_at_ms=NOW,
            policy={"min_samples": 3, "min_rule_samples": 1})
    assert out["status"] == "invalid_data"
    assert out["reason"] == "historical_training_bars_overlap_or_are_not_chronological"


def test_lesson26_excludes_candles_not_available_at_training_cutoff():
    from backend.learning.storm_genesis_market_dynamics import train_previous_day_candle_rules
    start = NOW - 40 * 86_400_000
    cutoff = NOW - 9 * 86_400_000
    bars = []
    for i in range(30):
        opened = start + i * 86_400_000
        closed = opened + 86_399_999
        bars.append({"open_time_ms": opened, "close_time_ms": closed,
                     "available_at_ms": closed if i != 29 else cutoff + 1,
                     "open": 100, "high": 104, "low": 99, "close": 103,
                     "evidence_id": f"availability-check:{i}"})
    out = train_previous_day_candle_rules(
        {"source_id": "archive", "available_at_ms": NOW - 1,
         "training_cutoff_time_ms": cutoff, "bars": bars},
        observed_at_ms=NOW, policy={"min_samples": 20, "min_rule_samples": 3})
    assert out["status"] == "available"
    assert out["training_sample_count"] == 29
    assert out["rejected_samples"] == 1
    assert out["training_end_time_ms"] <= cutoff


def test_lesson26_history_reader_bridge_splits_training_from_evaluation():
    from backend.learning.storm_genesis_market_dynamics import build_lesson26_inputs_from_history
    bars = []
    start = NOW - 40 * 86_400_000
    cutoff = NOW - 10 * 86_400_000
    for i in range(35):
        opened = start + i * 86_400_000
        bars.append({"open_time_ms": opened, "close_time_ms": opened + 86_399_999,
                     "available_at_ms": opened + 86_399_999, "open": 100,
                     "high": 104, "low": 99, "close": 103,
                     "evidence_id": f"history:{i}"})
    history = {"status": "available", "timeframe": "1d", "source_id": "binance-vision",
               "bars": bars, "live_network_used": False, "source_venue_mixing": False}
    out = build_lesson26_inputs_from_history(
        history, observed_at_ms=NOW, training_cutoff_time_ms=cutoff,
        evaluation_start_time_ms=cutoff + 1)
    assert out["status"] == "available"
    assert out["point_in_time_split_verified"] is True
    assert out["training"]["bars"][-1]["close_time_ms"] <= cutoff
    assert out["training"]["bars"][-1]["close_time_ms"] < out["daily_candles"]["bars"][0]["open_time_ms"]
    assert out["source_id"] == "binance-vision"


def test_lesson26_history_reader_bridge_rejects_mixed_or_live_streams():
    from backend.learning.storm_genesis_market_dynamics import build_lesson26_inputs_from_history
    history = {"status": "available", "timeframe": "1d", "source_id": "mixed",
               "bars": [], "live_network_used": True}
    out = build_lesson26_inputs_from_history(
        history, observed_at_ms=NOW, training_cutoff_time_ms=NOW - 10_000,
        evaluation_start_time_ms=NOW - 5_000)
    assert out["status"] == "partial"
    assert out["reason"] == "clean_historical_daily_reader_result_required"


def test_lesson26_runner_automatically_uses_history_bridge_and_trains_rules():
    from backend.learning.storm_genesis_market_dynamics import run_lessons_26_to_30

    day = 86_400_000
    now = NOW
    start = now - 30 * day
    training_days = 25
    cutoff = start + training_days * day - 1
    evaluation_start = cutoff + 1
    bars = []
    for index in range(training_days + 2):
        opened = start + index * day
        closed = opened + day - 1
        opening = 100.0 + index
        closing = opening + (2.0 if index % 2 == 0 else -2.0)
        bars.append({
            "open_time_ms": opened,
            "close_time_ms": closed,
            "available_at_ms": closed,
            "open": opening,
            "high": max(opening, closing) + 1.0,
            "low": min(opening, closing) - 1.0,
            "close": closing,
            "evidence_id": f"daily:{index}",
        })

    payload = {
        "lesson26_daily_history": {
            "status": "available",
            "source_id": "verified-binance-daily-archive",
            "timeframe": "1d",
            "available_at_ms": bars[-1]["available_at_ms"],
            "live_network_used": False,
            "source_venue_mixing": False,
            "bars": bars,
        },
        "lesson26_training_cutoff_time_ms": cutoff,
        "lesson26_evaluation_start_time_ms": evaluation_start,
        "previous_day_training_policy": {"min_samples": 20, "min_rule_samples": 3},
    }

    out = run_lessons_26_to_30(payload, observed_at_ms=now)
    lesson26 = out["lessons"]["26"]
    audit_training = out["lessons"]["30"]["previous_day_candle_learning"]

    assert lesson26["status"] == "available"
    assert lesson26["daily_bar_count"] == 2
    assert lesson26["trained_rule_count"] >= 1
    assert lesson26["source_ids"] == ["verified-binance-daily-archive"]
    assert audit_training["status"] == "available"
    assert audit_training["training_sample_count"] == training_days
    assert out["mode"] == "SHADOW_ONLY"
    assert out["genesis_score"] is None
    assert out["verdict"] == "UNKNOWN"
    assert out["real_orders_enabled"] is False

def test_lesson27_runner_forwards_historical_returns_and_policy():
    rows = _volatility_rows(source="returns-feed", instrument="BTC-USDT")
    out = run_lessons_26_to_30(
        {
            "returns": rows,
            "volatility_policy": _volatility_policy(),
        },
        observed_at_ms=NOW,
    )

    lesson27 = out["lessons"]["27"]
    assert lesson27["status"] == "available"
    assert lesson27["sample_count"] == len(rows)
    assert lesson27["source_id"] == "returns-feed"
    assert lesson27["instrument_id"] == "BTC-USDT"
    assert lesson27["row_identity_verified"] is True
    assert lesson27["stance"] == "neutral"
    assert lesson27["risk_context_only"] is True
    assert lesson27["directional_interpretation"] is False
    assert lesson27["forecast_generated"] is False
    assert out["mode"] == "SHADOW_ONLY"
    assert out["genesis_score"] is None
    assert out["real_orders_enabled"] is False


def test_lesson26_matches_trained_morphology_rules_against_closed_daily_bars():
    training = {
        "status": "available", "source_id": "training-v2",
        "available_at_ms": NOW - 500, "training_end_time_ms": NOW - 86_500_000,
        "trained_rules": [
            {"rule_id": "rule-bullish-large-balanced",
             "pattern_key": "bullish:large:balanced"},
            {"rule_id": "rule-bearish-small-upper",
             "pattern_key": "bearish:small:upper_dominant"},
        ],
    }
    daily = {
        "status": "available", "source_id": "daily-feed",
        "available_at_ms": NOW - 100, "as_of_ms": NOW - 100,
        "timezone": "UTC", "fully_closed": True,
        "bars": [
            {"evidence_id": "daily:bull", "open_time_ms": NOW - 86_400_000,
             "close_time_ms": NOW - 1_000, "available_at_ms": NOW - 1_000,
             "open": 100, "high": 104, "low": 99, "close": 103},
        ],
    }
    out = evaluate_previous_day_candle_learning(training, daily, observed_at_ms=NOW)
    assert out["status"] == "available"
    assert out["pattern_matching_status"] == "evaluated"
    assert out["matched_rule_ids"] == ["rule-bullish-large-balanced"]
    assert out["unmatched_rule_ids"] == ["rule-bearish-small-upper"]
    assert out["matched_observation_count"] == 1
    assert out["stance"] == "neutral"
    assert out["score"] is None
    assert out["pattern_profitability_inferred"] is False


def test_lesson26_legacy_rules_are_not_reported_as_pattern_matches():
    training = _training()
    out = evaluate_previous_day_candle_learning(training, _daily(), observed_at_ms=NOW)
    assert out["status"] == "available"
    assert out["pattern_matching_status"] == "not_comparable_legacy_rules"
    assert out["matched_rule_ids"] == []
    assert out["matched_observation_count"] is None
    assert out["legacy_rule_ids_without_pattern_key"] == ["doji", "engulfing"]


def test_lesson26_rejects_malformed_trained_pattern_vocabulary():
    training = {
        "status": "available", "source_id": "training-v2",
        "available_at_ms": NOW - 500,
        "trained_rules": [{"rule_id": "bad-rule", "pattern_key": "bullish:unknown:balanced"}],
    }
    out = evaluate_previous_day_candle_learning(training, _daily(), observed_at_ms=NOW)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "trained_rule_pattern_key_invalid"


def test_lesson26_rejects_duplicate_evidence_ids_across_distinct_daily_bars():
    daily = _daily()
    second = dict(daily["bars"][0])
    second["open_time_ms"] -= 86_400_000
    second["close_time_ms"] -= 86_400_000
    second["available_at_ms"] -= 86_400_000
    daily["bars"].append(second)
    out = evaluate_previous_day_candle_learning(_training(), daily, observed_at_ms=NOW)
    assert out["status"] == "invalid_data"
    assert out["reason"] == "daily_ohlc_time_or_identity_invalid"


def test_lesson26_training_rejects_duplicate_evidence_ids():
    bars = []
    for index, evidence_id in enumerate(("same", "same", "unique-2", "unique-3")):
        opened = NOW - 10_000 + index * 2_000
        bars.append({
            "open_time_ms": opened, "close_time_ms": opened + 1_000,
            "available_at_ms": opened + 1_000, "evidence_id": evidence_id,
            "open": 100, "high": 103, "low": 99, "close": 102,
        })
    history = {
        "status": "available", "source_id": "daily-history",
        "available_at_ms": NOW - 1_000,
        "training_cutoff_time_ms": NOW - 500, "bars": bars,
    }
    out = train_previous_day_candle_rules(
        history, observed_at_ms=NOW,
        policy={"min_samples": 3, "min_rule_samples": 1},
    )
    assert out["status"] == "available"
    assert out["training_sample_count"] == 3
    assert out["rejected_samples"] == 1


def test_lesson26_history_reader_requires_explicit_historical_only_provenance():
    from backend.learning.storm_genesis_market_dynamics import build_lesson26_inputs_from_history

    history = {
        "status": "available", "timeframe": "1d", "source_id": "archive",
        "bars": [], 
    }
    out = build_lesson26_inputs_from_history(
        history, observed_at_ms=NOW,
        training_cutoff_time_ms=NOW - 10_000,
        evaluation_start_time_ms=NOW - 5_000,
    )
    assert out["status"] == "partial"
    assert out["reason"] == "clean_historical_daily_reader_result_required"


def test_lesson26_resolver_does_not_mix_partial_explicit_input_with_history():
    from backend.learning.storm_genesis_market_dynamics import resolve_previous_day_candle_inputs

    caller_training = {
        "status": "available",
        "source_id": "caller-training-source",
        "available_at_ms": NOW - 500,
        "trained_rules": [{
            "rule_id": "caller-rule",
            "pattern_key": "bullish:large:balanced",
        }],
    }
    history = {
        "status": "available",
        "source_id": "archive-source",
        "timeframe": "1d",
        "live_network_used": False,
        "source_venue_mixing": False,
        "bars": [],
    }

    resolved = resolve_previous_day_candle_inputs({
        "previous_day_training": caller_training,
        "daily_candles": None,
        "lesson26_daily_history": history,
        "lesson26_training_cutoff_time_ms": NOW - 10_000,
        "lesson26_evaluation_start_time_ms": NOW - 5_000,
    }, observed_at_ms=NOW)

    assert resolved["status"] == "partial"
    assert resolved["input_mode"] == "explicit_inputs"
    assert resolved["history_adapter"]["status"] == "not_used"
    assert resolved["training"]["source_id"] == "caller-training-source"
    assert resolved["daily_candles"] is None


def test_lesson26_history_reader_rejects_evidence_identity_reuse_across_windows():
    from backend.learning.storm_genesis_market_dynamics import build_lesson26_inputs_from_history

    day = 86_400_000
    training_open = NOW - 3 * day
    evaluation_open = NOW - day
    history = {
        "status": "available",
        "source_id": "verified-daily-archive",
        "timeframe": "1d",
        "live_network_used": False,
        "source_venue_mixing": False,
        "bars": [
            {
                "evidence_id": "reused-provider-row",
                "open_time_ms": training_open,
                "close_time_ms": training_open + day - 1,
                "available_at_ms": training_open + day - 1,
                "open": 100, "high": 104, "low": 99, "close": 103,
            },
            {
                "evidence_id": "reused-provider-row",
                "open_time_ms": evaluation_open,
                "close_time_ms": NOW - 1,
                "available_at_ms": NOW - 1,
                "open": 100, "high": 104, "low": 99, "close": 103,
            },
        ],
    }

    out = build_lesson26_inputs_from_history(
        history, observed_at_ms=NOW,
        training_cutoff_time_ms=NOW - 2 * day,
        evaluation_start_time_ms=NOW - day,
    )
    assert out["status"] == "invalid_data"
    assert out["reason"] == "lesson26_train_evaluation_evidence_identity_overlap"


def test_lesson26_history_reader_accepts_adjacent_exclusive_close_windows():
    from backend.learning.storm_genesis_market_dynamics import build_lesson26_inputs_from_history

    day = 86_400_000
    bars = []
    for index in range(21):
        opened = NOW - (21 - index) * day
        closed = opened + day
        bars.append({
            "evidence_id": f"daily:{index}",
            "open_time_ms": opened,
            "close_time_ms": closed,
            "available_at_ms": closed,
            "open": 100, "high": 104, "low": 99, "close": 103,
        })
    split = build_lesson26_inputs_from_history(
        {
            "status": "available", "source_id": "verified-1d-archive",
            "timeframe": "1d", "live_network_used": False,
            "source_venue_mixing": False, "bars": bars,
        },
        observed_at_ms=NOW,
        training_cutoff_time_ms=NOW - day,
        evaluation_start_time_ms=NOW - day,
    )
    assert split["status"] == "available"
    assert split["point_in_time_split_verified"] is True
    assert split["training_bar_count"] == 20
    assert split["evaluation_bar_count"] == 1
    assert split["training"]["bars"][-1]["close_time_ms"] == (
        split["daily_candles"]["bars"][0]["open_time_ms"]
    )
